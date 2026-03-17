# android-uiautomator-mcp

MCP server providing LLM introspection and control over Android devices via UIAutomator.

## Architecture

```
LLM ←─MCP (stdio or SSE)─→ android-uiautomator-mcp ←─uiautomator2─→ Android Device(s)
```

- Python MCP server using FastMCP from the `mcp` SDK
- `uiautomator2` library for device communication (not raw adb)
- Snapshot cache ensures element ID consistency between related tool calls
- Two transports: **stdio** (local subprocess) and **SSE** (HTTP, for Docker/network access)

## Multi-Device Support

The server supports multiple Android devices simultaneously via a `DevicePool`.

- Every tool accepts an optional `device` parameter (the ADB serial number)
- If only one device is connected, `device` can be omitted — it auto-resolves
- If multiple devices are connected and `device` is omitted, the tool returns an error listing available serials
- `list_devices` tool discovers connected devices
- Each device gets its own `DeviceManager` with independent snapshot cache
- Connections are lazy — only established on first use per device
- **Stateless**: no "selected device" concept. Each tool call is self-contained.

## Key Design: XML Compression

UIAutomator XML dumps are 10k-100k+ chars. We compress them:

- **Summary mode** (`get_screen_summary`): Interactive elements only, ~14x reduction. Primary tool for LLM.
- **Compact tree** (`get_full_tree`): Full hierarchy in terse text format, ~10x reduction.
- **Drill-down** (`get_element_details`): Inspect subtrees on demand.

Element IDs (`[e1]`, `[e2]`, ...) are assigned by BFS order within a snapshot. Action tools invalidate the cache, forcing a read→act→read loop.

## Project Structure

```
src/android_uiautomator_mcp/
  server.py       — FastMCP server, all tool registrations, CLI entry point
  device.py       — DeviceManager (single device), DevicePool (multi-device)
  ui_tree.py      — UIElement, UISnapshot, XML parsing, BFS ID assignment
  compression.py  — Compact text format, summary generation
tests/
  fixtures/       — Sample XML dumps for testing
```

## Running

```bash
# Install and sync (creates .venv automatically)
uv sync

# Run server (SSE transport on port 8080, default)
uv run android-uiautomator-mcp

# Run server on a different port
uv run android-uiautomator-mcp --port 9000

# Run server with stdio transport (for local subprocess use)
uv run android-uiautomator-mcp --transport stdio

# Run tests
uv run pytest
```

### Transport: stdio (local, default)

For when the MCP client launches the server as a subprocess (Claude Desktop, Claude Code):

```json
{
  "mcpServers": {
    "android": {
      "command": "uv",
      "args": ["run", "--project", "/path/to/android-uiautomator-mcp", "android-uiautomator-mcp"]
    }
  }
}
```

### Transport: SSE (network/Docker)

For when the server runs in a different container or host. The server listens on HTTP and streams MCP messages via Server-Sent Events.

```bash
# Start server in Docker or remote host
android-uiautomator-mcp --transport sse --host 0.0.0.0 --port 8080
```

Claude Desktop config pointing to a remote SSE server:

```json
{
  "mcpServers": {
    "android": {
      "url": "http://host-or-container:8080/sse"
    }
  }
}
```

No `--serial` needed — the LLM discovers devices via `list_devices` and passes serials per-tool-call.

## MCP Tools (23 total)

**Device Discovery**: list_devices
**UI Tree**: get_screen_summary, get_element_details, find_elements, get_full_tree
**Actions**: tap_element, tap_coordinates, long_press_element, swipe, type_text, press_key
**Navigation**: go_back, go_home, open_recents, open_notifications
**App Management**: launch_app, stop_app, list_packages, current_app
**Device**: screenshot, get_device_info, shell_command, unlock_device

All tools (except list_devices) accept an optional `device` parameter for multi-device targeting.

## Dependencies

- `mcp>=1.26.0` — MCP Python SDK (FastMCP)
- `uiautomator2>=3.0.0` — Android automation
- `Pillow>=10.0.0` — Screenshot handling
