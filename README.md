# android-uiautomator-mcp

MCP server providing LLM introspection and control over Android devices via UIAutomator.

```
LLM <--MCP (stdio or SSE)--> android-uiautomator-mcp <--uiautomator2--> Android Device(s)
```

- Python MCP server using [FastMCP](https://github.com/modelcontextprotocol/python-sdk) from the `mcp` SDK
- [uiautomator2](https://github.com/openatx/uiautomator2) for device communication (not raw adb)
- Snapshot cache ensures element ID consistency between related tool calls
- Two transports: **stdio** (local subprocess) and **SSE** (HTTP, for Docker/network access)

## Prerequisites

- Python 3.10+
- [uv](https://docs.astral.sh/uv/) package manager
- Android device or emulator connected via ADB

## Quick Start

```bash
# Install dependencies
uv sync

# Run server with stdio transport (default, for Claude Desktop / Claude Code)
uv run android-uiautomator-mcp --transport stdio

# Run server with SSE transport on port 8080
uv run android-uiautomator-mcp

# Run server on a custom port
uv run android-uiautomator-mcp --port 9000

# Run tests
uv run pytest
```

## MCP Client Configuration

### stdio (local subprocess)

For Claude Desktop or Claude Code — the client launches the server as a subprocess:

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

### SSE (network / Docker)

For when the server runs in a different container or host:

```bash
android-uiautomator-mcp --transport sse --host 0.0.0.0 --port 8080
```

```json
{
  "mcpServers": {
    "android": {
      "url": "http://host-or-container:8080/sse"
    }
  }
}
```

## Multi-Device Support

The server supports multiple Android devices simultaneously.

- Every tool accepts an optional `device` parameter (the ADB serial number)
- If only one device is connected, `device` can be omitted — it auto-resolves
- If multiple devices are connected and `device` is omitted, the tool returns an error listing available serials
- Each device gets its own connection and snapshot cache
- Connections are lazy — only established on first use

## XML Compression

UIAutomator XML dumps are 10k-100k+ chars. The server compresses them for efficient LLM consumption:

| Mode | Tool | Description | Reduction |
|------|------|-------------|-----------|
| Summary | `get_screen_summary` | Interactive elements only | ~14x |
| Compact tree | `get_full_tree` | Full hierarchy in terse text | ~10x |
| Drill-down | `get_element_details` | Inspect subtrees on demand | — |

Element IDs (`[e1]`, `[e2]`, ...) are assigned by BFS order within a snapshot. Action tools invalidate the cache, forcing a read-act-read loop.

## Tools (23 total)

| Category | Tools |
|----------|-------|
| **Device Discovery** | `list_devices` |
| **UI Tree** | `get_screen_summary`, `get_element_details`, `find_elements`, `get_full_tree` |
| **Actions** | `tap_element`, `tap_coordinates`, `long_press_element`, `swipe`, `type_text`, `press_key` |
| **Navigation** | `go_back`, `go_home`, `open_recents`, `open_notifications` |
| **App Management** | `launch_app`, `stop_app`, `list_packages`, `current_app` |
| **Device** | `screenshot`, `get_device_info`, `shell_command`, `unlock_device` |

All tools (except `list_devices`) accept an optional `device` parameter for multi-device targeting.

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

## Dependencies

- `mcp>=1.26.0` — MCP Python SDK (FastMCP)
- `uiautomator2>=3.0.0` — Android automation
- `Pillow>=10.0.0` — Screenshot handling

## License

MIT
