# MCP Tools

## `dreame_tool(operation=...)` — portmanteau

Unified control + telemetry. All operations return Markdown for LLM context.

| operation | Description |
|---|---|
| `status` | Full telemetry: battery, state, cleaned area, cleaning time, charging, fan speed |
| `battery` | Battery percentage only |
| `map` | LIDAR map summary: rooms, robot position, movement trail, restricted zones |
| `start_clean` | Start cleaning |
| `stop` | Stop cleaning |
| `pause` | Pause cleaning |
| `go_home` | Return to dock |
| `find_robot` | Play the locator sound |
| `rooms` | Rooms of the saved map (id, name, type) |
| `clean_rooms` | Clean only the rooms in `param1` (names/ids, comma-separated); `param2` = passes 1-3 |

## `dreame_rooms(refresh=False)`

Rooms of the saved map as a Markdown table (id, name, type). Cached 10 minutes.

## `dreame_clean_rooms(rooms, repeats=1, suction=None, water=None, mode=None)`

Start segment cleaning of the given rooms (ids or names/aliases, in order).
`suction`: quiet/standard/strong/turbo; `water`: low/medium/high; defaults are
the robot's current settings. `mode`: vacuum/mop/vacuum_and_mop/mop_after_vacuum
(dry/wet/both) switches the robot's cleaning mode first (mop-lifting self-wash
bases). Unknown names return the room list instead.

## `dreame_help(category=...)`

Multi-level help. Categories: `status`, `map`, `control`, `connection`, `agentic`.

## `dreame_agentic_workflow(goal=...)`

LLM plans and executes multi-step goals via MCP sampling
(e.g. "check battery and start cleaning if above 20%"). The planner calls back
into `dreame_tool` as needed.

## `dreame_shutdown()`

Gracefully disconnects the Dreame client and stops the server.

## `show_dreame_status_app()`

Live robot status as a rich Prefab card (state, battery, charging, cleaning,
fan speed) with a plain-text fallback.

## Resources

- `dreame://status` — live status as Markdown (read via `resources/read`).

## Prompts

- `dreame_quick_start` — setup and connect instructions
- `dreame_diagnostics` — diagnostic checklist

## REST endpoints

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/health` | Liveness probe |
| `GET /api/v1/status` | Robot status JSON |
| `GET /api/v1/map` | Map JSON (rooms, path, zones, image) |
| `GET /api/v1/rooms` | Room list `{rooms: [{id, name, type, aliases}]}` |
| `POST /api/v1/rooms/clean` | `{rooms, repeats?, suction?, water?}` segment cleaning |
| `GET /api/v1/map/png` | Rendered floor plan PNG |
| `GET /api/v1/map/pgm` / `yaml` | ROS2 nav2_map_server pair |
| `POST /api/v1/control/{cmd}` | start_clean/stop/pause/go_home/find_robot |
| `GET /api/v1/diagnostics` | Tool list, system info (CUA smoke testing) |
| `POST /api/v1/shutdown` | Graceful shutdown |
| `GET /api/skills` | Skill list (`skill://` resources) |
| `GET /api/logs` (+ export) | Activity log ring buffer |
| `GET /api/llm/providers` | Ollama model discovery |
| `POST /api/llm/chat` | Ollama chat completion |
