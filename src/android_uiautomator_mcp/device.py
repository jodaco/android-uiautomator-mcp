"""Device connection manager wrapping uiautomator2 with snapshot caching."""

from __future__ import annotations

import io
import subprocess
import time

import uiautomator2 as u2
from PIL import Image

from .ui_tree import UISnapshot


class DeviceError(Exception):
    """Raised when device resolution or communication fails."""
    pass


def _adb_device_status() -> dict[str, str]:
    """Run 'adb devices -l' and return {serial: status_line} for all entries.

    Status is one of: 'device', 'offline', 'unauthorized', 'no permissions', etc.
    The value includes the full detail string (model, transport_id, etc.).
    """
    try:
        result = subprocess.run(
            ["adb", "devices", "-l"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        devices = {}
        for line in result.stdout.strip().splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2:
                devices[parts[0]] = " ".join(parts[1:])
        return devices
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return {}


def _diagnose_device(serial: str | None) -> str:
    """Produce an LLM-friendly diagnostic when a device operation fails.

    Checks 'adb devices -l' to determine whether the device exists but is
    in a bad state (offline, unauthorized) or simply not visible.
    """
    statuses = _adb_device_status()

    if not statuses:
        return (
            "No devices visible to ADB. This is a server-side infrastructure issue — "
            "the ADB daemon cannot see any Android devices or emulators."
        )

    if serial and serial in statuses:
        status = statuses[serial]
        if "offline" in status:
            return (
                f"Device {serial} is visible to ADB but offline ({status}). "
                "It may be rebooting or have a broken ADB connection."
            )
        if "unauthorized" in status:
            return (
                f"Device {serial} is visible to ADB but unauthorized ({status}). "
                "USB debugging authorization needs to be approved on the device."
            )
        if "no permissions" in status.lower():
            return (
                f"Device {serial} is visible to ADB but has no permissions ({status}). "
                "The ADB server may need to run with different privileges."
            )
        return (
            f"Device {serial} is visible to ADB with status: {status}. "
            "The connection may be unstable — try the operation again."
        )

    if serial:
        available = ", ".join(statuses.keys()) if statuses else "none"
        return (
            f"Device {serial} is not visible to ADB. "
            f"Available devices: {available}. "
            "The device may have been disconnected."
        )

    # No serial specified, general failure
    ready = [s for s, st in statuses.items() if st.startswith("device")]
    not_ready = {s: st for s, st in statuses.items() if not st.startswith("device")}

    if not ready and not_ready:
        details = ", ".join(f"{s} ({st})" for s, st in not_ready.items())
        return (
            f"ADB sees devices but none are ready: {details}. "
            "Devices may be offline, unauthorized, or rebooting."
        )

    return (
        "No devices visible to ADB. This is a server-side infrastructure issue — "
        "the ADB daemon cannot see any Android devices or emulators."
    )


class DeviceManager:
    """Manages connection to a single Android device and caches UI snapshots."""

    def __init__(self, serial: str, cache_ttl: float = 1.0):
        self._serial = serial
        self._device: u2.Device | None = None
        self._snapshot: UISnapshot | None = None
        self._snapshot_time: float = 0
        self._cache_ttl = cache_ttl
        self._presented_snapshot: UISnapshot | None = None

    @property
    def serial(self) -> str:
        return self._serial

    def connect(self) -> None:
        """Connect to the device. Called lazily on first use."""
        if self._device is not None:
            return
        try:
            self._device = u2.connect(self._serial)
        except Exception:
            raise DeviceError(_diagnose_device(self._serial))

    @property
    def device(self) -> u2.Device:
        if self._device is None:
            self.connect()
        assert self._device is not None
        return self._device

    def get_snapshot(self, force_refresh: bool = False) -> UISnapshot:
        """Get the current UI snapshot, using cache if fresh enough."""
        now = time.time()
        if (
            not force_refresh
            and self._snapshot is not None
            and (now - self._snapshot_time) < self._cache_ttl
        ):
            return self._snapshot

        xml = self.device.dump_hierarchy()
        self._snapshot = UISnapshot.from_xml(xml, timestamp=now)
        self._snapshot_time = now
        return self._snapshot

    def mark_presented(self) -> None:
        """Mark the current snapshot as the one shown to the LLM.

        Called by read tools (get_screen_summary, get_full_tree, etc.)
        so that action tools can later validate element IDs against it.
        """
        self._presented_snapshot = self._snapshot

    def validate_element(self, element_id: str) -> tuple[object | None, str | None]:
        """Look up an element, validating it hasn't drifted since last presented.

        Returns (element, None) on success or (None, error_message) on failure.
        If the current snapshot differs from what the LLM last saw, re-fetches
        and checks whether the element still matches (same class and text).
        """
        snapshot = self.get_snapshot()
        el = snapshot.get(element_id)
        if el is None:
            return None, (
                f"Element {element_id} not found in current snapshot. "
                "Screen may have changed — call get_screen_summary to refresh."
            )

        # If the current snapshot is the same object the LLM saw, no drift possible
        if self._presented_snapshot is None or snapshot is self._presented_snapshot:
            return el, None

        # Snapshot was re-fetched since last presented — check if element drifted
        presented_el = self._presented_snapshot.get(element_id)
        if presented_el is None:
            # Element didn't exist in presented snapshot — LLM shouldn't have this ID
            return el, None

        # Compare key properties
        if (el.short_class == presented_el.short_class
                and el.text == presented_el.text):
            return el, None

        # Element has drifted — report mismatch
        old_desc = f"{presented_el.short_class}"
        if presented_el.text:
            old_desc += f" '{presented_el.text}'"
        new_desc = f"{el.short_class}"
        if el.text:
            new_desc += f" '{el.text}'"
        return None, (
            f"Screen has changed — [{element_id}] was {old_desc} "
            f"but is now {new_desc}. Call get_screen_summary to refresh."
        )

    def invalidate_cache(self) -> None:
        """Invalidate the snapshot cache so the next read gets fresh data."""
        self._snapshot = None

    # ── Actions ──────────────────────────────────────────────────────

    def click(self, x: int, y: int) -> None:
        self.device.click(x, y)
        self.invalidate_cache()

    @staticmethod
    def _normalize_duration(duration: float, max_seconds: float = 3.0) -> float:
        """Normalize duration to seconds, clamped to max_seconds.

        Values > 10 are assumed to be milliseconds and converted to seconds.
        """
        if duration > 10:
            duration = duration / 1000.0
        return min(duration, max_seconds)

    def long_click(self, x: int, y: int, duration: float = 1.0) -> None:
        duration = self._normalize_duration(duration)
        self.device.long_click(x, y, duration=duration)
        self.invalidate_cache()

    def swipe(
        self, sx: int, sy: int, ex: int, ey: int, duration: float = 0.5
    ) -> None:
        duration = self._normalize_duration(duration)
        self.device.swipe(sx, sy, ex, ey, duration=duration)
        self.invalidate_cache()

    def send_keys(self, text: str) -> None:
        self.device.send_keys(text)
        self.invalidate_cache()

    def clear_text(self) -> None:
        self.device.clear_text()
        self.invalidate_cache()

    def press_key(self, key: str) -> None:
        self.device.press(key)
        self.invalidate_cache()

    # ── Screenshots ──────────────────────────────────────────────────

    def screenshot(self) -> Image.Image:
        img = self.device.screenshot()
        assert isinstance(img, Image.Image)
        return img

    def screenshot_png_bytes(self) -> bytes:
        img = self.screenshot()
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    # ── App management ───────────────────────────────────────────────

    def current_app(self) -> dict[str, str]:
        info = self.device.app_current()
        return {"package": info.get("package", ""), "activity": info.get("activity", "")}

    def launch_app(self, package: str, stop_first: bool = False) -> None:
        if stop_first:
            self.device.app_stop(package)
        self.device.app_start(package)
        self.invalidate_cache()

    def stop_app(self, package: str) -> None:
        self.device.app_stop(package)
        self.invalidate_cache()

    def list_packages(self, filter_str: str | None = None) -> list[str]:
        packages = self.device.app_list()
        if filter_str:
            packages = [p for p in packages if filter_str.lower() in p.lower()]
        return sorted(packages)

    # ── Device info ──────────────────────────────────────────────────

    def get_device_info(self) -> dict[str, str]:
        info = self.device.info
        d = self.device
        return {
            "serial": self._serial,
            "model": d.shell("getprop ro.product.model").output.strip(),
            "android_version": d.shell("getprop ro.build.version.release").output.strip(),
            "sdk_version": d.shell("getprop ro.build.version.sdk").output.strip(),
            "screen_width": str(info.get("displayWidth", "")),
            "screen_height": str(info.get("displayHeight", "")),
            "battery": d.shell("dumpsys battery | grep level").output.strip(),
        }

    # ── Unlock ───────────────────────────────────────────────────────

    def unlock(self, pin: str | None = None) -> str:
        """Wake screen, swipe up, and optionally enter PIN to unlock."""
        d = self.device
        # Wake the screen
        d.shell("input keyevent 224")
        # Swipe up to dismiss lock screen / reveal PIN entry
        d.shell("input swipe 300 1000 300 300")
        if pin:
            d.shell(f"input text {pin}")
            # Press ENTER to confirm
            d.shell("input keyevent 66")
        self.invalidate_cache()
        return "with PIN" if pin else "without PIN"

    # ── Shell ────────────────────────────────────────────────────────

    def shell(self, command: str, timeout: float = 10.0) -> str:
        result = self.device.shell(command, timeout=int(timeout))
        return result.output if hasattr(result, "output") else str(result)


class DevicePool:
    """Manages connections to multiple Android devices.

    Devices are connected lazily on first use. If only one device is
    connected via ADB, it can be resolved automatically without specifying
    a serial.
    """

    def __init__(self, cache_ttl: float = 1.0):
        self._cache_ttl = cache_ttl
        self._managers: dict[str, DeviceManager] = {}

    def list_serials(self) -> list[str]:
        """List serial numbers of all ADB-connected and ready devices."""
        try:
            result = subprocess.run(
                ["adb", "devices"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            serials = []
            for line in result.stdout.strip().splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2 and parts[1] == "device":
                    serials.append(parts[0])
            return serials
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return []

    def _get_manager(self, serial: str) -> DeviceManager:
        if serial not in self._managers:
            self._managers[serial] = DeviceManager(
                serial=serial, cache_ttl=self._cache_ttl
            )
        return self._managers[serial]

    def resolve(self, device: str | None = None) -> DeviceManager:
        """Resolve a device serial to a DeviceManager.

        If device is None and exactly one device is connected, use it.
        If device is None and multiple are connected, raise an error.
        """
        if device:
            return self._get_manager(device)

        # Auto-resolve: check connected devices
        serials = self.list_serials()
        if len(serials) == 0:
            raise DeviceError(_diagnose_device(serial=None))
        if len(serials) == 1:
            return self._get_manager(serials[0])

        # Multiple devices — must specify
        serial_list = ", ".join(serials)
        raise DeviceError(
            f"Multiple devices connected: {serial_list}. "
            "Specify which device using the 'device' parameter."
        )
