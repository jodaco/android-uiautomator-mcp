"""MCP server providing LLM introspection and control over Android devices."""

from __future__ import annotations

import functools
import os
from contextlib import asynccontextmanager

from mcp.server.fastmcp import FastMCP, Context, Image

from .device import DevicePool, DeviceManager, DeviceError, _diagnose_device
from .ui_tree import UISnapshot
from .compression import compress_full, compress_summary, _format_element_line


@asynccontextmanager
async def app_lifespan(server: FastMCP):
    cache_ttl = float(os.environ.get("CACHE_TTL", "1.0"))
    pool = DevicePool(cache_ttl=cache_ttl)
    yield {"pool": pool}


mcp = FastMCP("android-uiautomator-mcp", lifespan=app_lifespan)


def _get_pool(ctx: Context) -> DevicePool:
    return ctx.request_context.lifespan_context["pool"]


def _resolve(ctx: Context, device: str | None) -> DeviceManager:
    """Resolve device serial to a DeviceManager."""
    return _get_pool(ctx).resolve(device)


def _get_element_or_error(dm: DeviceManager, element_id: str):
    """Look up an element by ID, returning (element, None) or (None, error_string)."""
    snapshot = dm.get_snapshot()
    el = snapshot.get(element_id)
    if el is None:
        return None, (
            f"Element {element_id} not found in current snapshot. "
            "Screen may have changed — call get_screen_summary to refresh."
        )
    return el, None


def _device_error_message(e: Exception, serial: str | None = None) -> str:
    """Convert any device-related exception to an LLM-friendly error message."""
    if isinstance(e, DeviceError):
        return str(e)

    # uiautomator2 or adb exceptions — diagnose via adb devices -l
    diagnosis = _diagnose_device(serial)
    error_type = type(e).__name__
    return f"Device communication failed ({error_type}: {e}). {diagnosis}"


def _extract_device_serial(kwargs: dict) -> str | None:
    """Extract the device serial from tool kwargs for error diagnostics."""
    return kwargs.get("device")


def catch_device_errors(fn):
    """Decorator that catches device exceptions and returns LLM-friendly errors.

    Wraps any tool function so that DeviceError, uiautomator2 exceptions,
    and connection failures are returned as diagnostic strings instead of
    propagating as raw tracebacks.
    """
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except DeviceError as e:
            return str(e)
        except Exception as e:
            serial = _extract_device_serial(kwargs)
            return _device_error_message(e, serial)
    return wrapper


# ── Device Discovery ─────────────────────────────────────────────────────────


@mcp.tool()
@catch_device_errors
async def list_devices(ctx: Context) -> str:
    """List all Android devices connected via ADB.
    Returns serial numbers that can be passed as the 'device' parameter
    to any other tool. If only one device is connected, it is used
    automatically and you don't need to specify 'device'."""
    pool = _get_pool(ctx)
    serials = pool.list_serials()
    if not serials:
        diagnosis = _diagnose_device(serial=None)
        return diagnosis
    lines = [f"Connected devices ({len(serials)}):"]
    for serial in serials:
        lines.append(f"  {serial}")
    return "\n".join(lines)


# ── UI Tree Tools ────────────────────────────────────────────────────────────


@mcp.tool()
@catch_device_errors
async def get_screen_summary(ctx: Context, device: str | None = None) -> str:
    """Get a compressed summary of the current screen showing interactive
    elements and visible text. Call this first to understand what's on screen.
    Returns element IDs [eN] usable with other tools (tap_element, etc.).
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    snapshot = dm.get_snapshot(force_refresh=True)
    dm.mark_presented()
    return compress_summary(snapshot)


@mcp.tool()
@catch_device_errors
async def get_element_details(
    ctx: Context, element_id: str, max_depth: int = 3, device: str | None = None
) -> str:
    """Get a detailed view of a specific element and its children.
    Use to explore a section of the UI tree in more detail.
    element_id: e.g. 'e5' from a previous get_screen_summary call.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    el, error = _get_element_or_error(dm, element_id)
    if error:
        return error
    subtree = dm.get_snapshot().subtree(element_id, max_depth=max_depth)
    dm.mark_presented()
    return compress_full(subtree)


@mcp.tool()
@catch_device_errors
async def find_elements(
    ctx: Context,
    text: str | None = None,
    class_name: str | None = None,
    resource_id: str | None = None,
    clickable: bool | None = None,
    scrollable: bool | None = None,
    device: str | None = None,
) -> str:
    """Search for UI elements matching criteria (AND logic).
    text: partial match against text and content-desc (case-insensitive).
    class_name: partial match, e.g. 'Button' matches 'android.widget.Button'.
    resource_id: partial match against stripped resource ID.
    clickable/scrollable: filter by boolean flag.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    snapshot = dm.get_snapshot(force_refresh=True)
    dm.mark_presented()
    results = snapshot.query(
        text=text,
        class_name=class_name,
        resource_id=resource_id,
        clickable=clickable,
        scrollable=scrollable,
    )
    if not results:
        return "No elements found matching the given criteria."
    results.sort(key=lambda e: (e.bounds[1], e.bounds[0]))
    lines = [f"Found {len(results)} element(s):"]
    for el in results:
        lines.append(_format_element_line(el))
    return "\n".join(lines)


@mcp.tool()
@catch_device_errors
async def get_full_tree(
    ctx: Context, max_depth: int = 15, device: str | None = None
) -> str:
    """Get the full UI hierarchy in compact format.
    WARNING: Can be large for complex screens. Prefer get_screen_summary
    + get_element_details for most use cases.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    snapshot = dm.get_snapshot(force_refresh=True)
    dm.mark_presented()
    all_elements = list(snapshot.elements.values())
    all_elements.sort(key=lambda e: int(e.eid[1:]))
    return compress_full(all_elements)


# ── Action Tools ─────────────────────────────────────────────────────────────


@mcp.tool()
@catch_device_errors
async def tap_element(
    ctx: Context, element_id: str, device: str | None = None
) -> str:
    """Tap the center of the element with the given ID.
    element_id: e.g. 'e5' from a previous get_screen_summary call.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    el, error = dm.validate_element(element_id)
    if error:
        return error
    cx = (el.bounds[0] + el.bounds[2]) // 2
    cy = (el.bounds[1] + el.bounds[3]) // 2
    dm.click(cx, cy)
    return f"Tapped [{el.eid}] {el.short_class} at ({cx}, {cy})"


@mcp.tool()
@catch_device_errors
async def tap_coordinates(
    ctx: Context, x: int, y: int, device: str | None = None
) -> str:
    """Tap at specific screen coordinates. Use tap_element when possible.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    dm.click(x, y)
    return f"Tapped at ({x}, {y})"


@mcp.tool()
@catch_device_errors
async def long_press_element(
    ctx: Context,
    element_id: str,
    duration: float = 1.0,
    device: str | None = None,
) -> str:
    """Long press the center of the element for the given duration.
    duration: seconds (default 1.0, max 3.0). Values over 10 are treated as milliseconds.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    el, error = dm.validate_element(element_id)
    if error:
        return error
    cx = (el.bounds[0] + el.bounds[2]) // 2
    cy = (el.bounds[1] + el.bounds[3]) // 2
    dm.long_click(cx, cy, duration=duration)
    return f"Long pressed [{el.eid}] {el.short_class} at ({cx}, {cy}) for {duration}s"


@mcp.tool()
@catch_device_errors
async def swipe(
    ctx: Context,
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
    duration: float = 0.5,
    device: str | None = None,
) -> str:
    """Swipe from (start_x, start_y) to (end_x, end_y).
    duration: seconds (default 0.5, max 3.0). Values over 10 are treated as milliseconds.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    dm.swipe(start_x, start_y, end_x, end_y, duration=duration)
    return f"Swiped from ({start_x}, {start_y}) to ({end_x}, {end_y})"


@mcp.tool()
@catch_device_errors
async def type_text(
    ctx: Context,
    text: str,
    element_id: str | None = None,
    clear_first: bool = True,
    device: str | None = None,
) -> str:
    """Type text into the focused field or a specific element.
    element_id: if given, taps the element first to focus it.
    clear_first: if True, clears the field before typing.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    if element_id:
        el, error = dm.validate_element(element_id)
        if error:
            return error
        cx = (el.bounds[0] + el.bounds[2]) // 2
        cy = (el.bounds[1] + el.bounds[3]) // 2
        dm.device.click(cx, cy)
    if clear_first:
        try:
            dm.clear_text()
        except Exception:
            pass  # Field may be empty — clear fails with NPE on AdbKeyboard
    dm.send_keys(text)
    target = f" into [{element_id}]" if element_id else ""
    return f"Typed \"{text}\"{target}"


@mcp.tool()
@catch_device_errors
async def press_key(ctx: Context, key: str, device: str | None = None) -> str:
    """Press a device key.
    Common keys: home, back, enter, volume_up, volume_down,
    power, tab, delete, recent, search, menu.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    dm.press_key(key)
    return f"Pressed key: {key}"


# ── Navigation Tools ─────────────────────────────────────────────────────────


@mcp.tool()
@catch_device_errors
async def go_back(ctx: Context, device: str | None = None) -> str:
    """Press the Back button.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    dm.press_key("back")
    return "Pressed Back"


@mcp.tool()
@catch_device_errors
async def go_home(ctx: Context, device: str | None = None) -> str:
    """Press the Home button.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    dm.press_key("home")
    return "Pressed Home"


@mcp.tool()
@catch_device_errors
async def open_recents(ctx: Context, device: str | None = None) -> str:
    """Open the Recent Apps view.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    dm.press_key("recent")
    return "Opened Recent Apps"


@mcp.tool()
@catch_device_errors
async def open_notifications(ctx: Context, device: str | None = None) -> str:
    """Open the notification shade.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    dm.device.open_notification()
    dm.invalidate_cache()
    return "Opened notification shade"


# ── App Management Tools ─────────────────────────────────────────────────────


@mcp.tool()
@catch_device_errors
async def launch_app(
    ctx: Context,
    package_name: str,
    stop_first: bool = False,
    device: str | None = None,
) -> str:
    """Launch an app by package name.
    Example: com.android.settings
    stop_first: force-stop the app before launching (clean start).
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    dm.launch_app(package_name, stop_first=stop_first)
    return f"Launched {package_name}"


@mcp.tool()
@catch_device_errors
async def stop_app(
    ctx: Context, package_name: str, device: str | None = None
) -> str:
    """Force-stop an app by package name.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    dm.stop_app(package_name)
    return f"Stopped {package_name}"


@mcp.tool()
@catch_device_errors
async def list_packages(
    ctx: Context, filter: str | None = None, device: str | None = None
) -> str:
    """List installed packages. Optional filter for partial name match.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    packages = dm.list_packages(filter)
    if not packages:
        return "No packages found matching the filter."
    return f"Found {len(packages)} package(s):\n" + "\n".join(packages)


@mcp.tool()
@catch_device_errors
async def current_app(ctx: Context, device: str | None = None) -> str:
    """Get the current foreground app's package name and activity.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    info = dm.current_app()
    return f"Package: {info['package']}\nActivity: {info['activity']}"


# ── Device Tools ─────────────────────────────────────────────────────────────


@mcp.tool()
@catch_device_errors
async def screenshot(ctx: Context, device: str | None = None) -> Image:
    """Take a screenshot of the current screen. Returns the image.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    png_bytes = dm.screenshot_png_bytes()
    return Image(data=png_bytes, format="png")


@mcp.tool()
@catch_device_errors
async def unlock_device(
    ctx: Context, pin: str | None = None, device: str | None = None
) -> str:
    """Wake the screen and unlock the device.
    pin: lock screen PIN/password (omit if device has no lock screen security).
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    detail = dm.unlock(pin)
    return f"Unlock sequence sent ({detail})"


@mcp.tool()
@catch_device_errors
async def get_device_info(ctx: Context, device: str | None = None) -> str:
    """Get device information: model, Android version, screen resolution, battery level.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    info = dm.get_device_info()
    lines = [f"{k}: {v}" for k, v in info.items()]
    return "\n".join(lines)


@mcp.tool()
@catch_device_errors
async def shell_command(
    ctx: Context, command: str, device: str | None = None
) -> str:
    """Run an adb shell command on the device. Returns stdout.
    Timeout: 10 seconds. Use with caution.
    device: serial number (optional if only one device connected)."""
    dm = _resolve(ctx, device)
    return dm.shell(command, timeout=10.0)


# ── Entry point ──────────────────────────────────────────────────────────────


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Android UIAutomator MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse"],
        default="stdio",
        help="MCP transport: stdio (default, local subprocess) or sse (HTTP for network/Docker access)",
    )
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="Host to bind SSE server to (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="Port for SSE server (default: 8080)",
    )
    parser.add_argument(
        "--cache-ttl",
        type=float,
        default=1.0,
        help="Snapshot cache TTL in seconds",
    )
    args = parser.parse_args()

    if args.cache_ttl != 1.0:
        os.environ["CACHE_TTL"] = str(args.cache_ttl)

    if args.transport == "sse":
        mcp.run(transport="sse", host=args.host, port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
