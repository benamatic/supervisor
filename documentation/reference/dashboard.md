# Dashboard and HTTP API

Start `python -B supervisor/agency.py --config PROFILE dashboard`. The server prints its loopback URL, normally `http://127.0.0.1:8765/`. Use `--port 0` for an available port. Stop it with Ctrl+C. It can run beside the coordinator.

## Views

The overview summarizes current requirement delivery and recorded activity. Roadmap maps approved text and explicit IDs to tasks when available. Sprints show attempt outcomes and durations. Agency activity shows observed role phases. Engineering quality separates command results, protected checks and independent QA. Analytics uses recorded history and reports missing measurements as unavailable. Checklist expands requirements, criteria and task links.

`dashboard_data.SnapshotReader` reads state, requirements, lifecycle events and retained evidence. It caches unchanged records and marks inconsistent or stale observations. Detailed history and several metrics use a recent-cycle window; aggregate usage uses available lifecycle records. The projection does not execute product code or authorize release.

## API

| Method and path | Result |
| --- | --- |
| GET or HEAD `/` | Bundled dashboard HTML |
| GET or HEAD `/dashboard.css`, `/dashboard.js` | Bundled static assets |
| GET or HEAD `/api/snapshot` | Sanitized current projection, excluding raw evidence |
| GET or HEAD `/api/history?offset=0&limit=50` | Paginated recorded cycles, limit 1–200 |
| GET or HEAD `/api/evidence/<cycle-id>` | Known retained cycle summary with validated evidence |
| GET or HEAD `/api/agent-settings` | Current settings, revision, suggestions and role areas |
| PUT `/api/agent-settings` | Validate and save settings if revision still matches |

The PUT body is JSON with `settings` and `revision` from the GET response. A settings object contains `default` with `model` and `reasoning_effort`, and `areas` mapping area IDs to overrides of the same shape. A stale revision returns 409. Invalid bodies return 400, an unsupported content type 415, and unsupported mutations 405. Unknown routes return 404. Local Host and Origin checks reject nonlocal requests with 403.

The Settings view edits defaults and per-area overrides. `agent_settings.py` validates model IDs and effort values and stores settings beside the profile as `project.json.agent-settings.json`. Selection is read for the next invocation. Running phases retain their launch settings. Available models depend on the installed Codex CLI and account.

The server binds to loopback. It exposes allowlisted summaries and assets, with no raw file endpoint. Keep private information out of operator-authored descriptions and requirements. Local users and processes can access the listener.

## Frontend implementation

`dashboard_static/index.html` defines the navigation, filters and settings controls. `dashboard.css` styles the responsive layout. In `dashboard.js`, `refresh` fetches the snapshot every five seconds and `showState` updates connection and checkpoint indicators. `navigate` and `renderSection` choose the visible view. The overview, roadmap, sprints, activity, quality, checklist and analytics functions render their respective projections. `chart` and `drawChart` render recorded series on canvas.

`loadAgentSettings`, `renderAgentSettings` and `saveAgentSettings` manage the settings editor and revision-checked PUT. Reset changes the editor until saved. Text is placed into DOM nodes with `textContent`. A failed refresh retains the last view with a stale notice.
