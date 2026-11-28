# JARVIS core (Python)

The voice, emotion, state and tool half of the assistant. Pure standard library
plus FastAPI for the server; no cloud dependency and no paid service by default.

```bash
pip install -e "backend[dev]"        # from the repository root
pip install -e "backend[server,voice]"

jarvis states                        # the 15 operational states and their policies
jarvis engines                       # voice engine capability matrix
jarvis plan "تمام، سأبدأ الآن" --language ar --operational-state executing
jarvis speak "مساء الخير يا سيدي." --language ar --out out
jarvis bench                         # synthesise and measure installed engines
jarvis tools --query "research the web"
jarvis demo --speak                  # the Arabic end-to-end run
jarvis serve                         # HTTP + SSE on 127.0.0.1:8765
```

## HTTP API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness, current state, tool count |
| GET | `/state` | current state, definition, orb profile |
| GET | `/states` | all states and policies |
| POST | `/state/transition` | `{"state": "...", "payload": {...}}`; 409 if illegal |
| GET | `/events?last_event_id=N` | SSE stream; replays what a client missed (`once=true` for a snapshot) |
| POST | `/voice/plan` | emotion decision + voice instruction + the three profiles |
| GET | `/voice/engines` | engine capabilities and honesty flags |
| GET | `/orb` | current orb parameters only |
| GET | `/tools/search?q=` | semantic tool search |
| GET | `/tools` | compact index (free tools only by default) |
| GET | `/tools/{provider}/{name}` | full descriptor |
| GET | `/tools/analytics` | calls, failures, reliability |
| POST/GET | `/memory` | remember / recall |

## Layout

```
jarvis/emotions   taxonomy, context signals, expression engine
jarvis/voice      profiles, instruction contract, engines, router, benchmark
jarvis/state      state machine, event log, spoken status policy
jarvis/tools      registry, policy, sandbox, CLI-Anything, API-Anything, MCP
jarvis/memory     durable SQLite memory
jarvis/api        FastAPI app
tests             82 tests, no network, no mocks of the code under test
```

## Adding a voice engine

Subclass `TTSEngine`, declare `EngineInfo` honestly (including
`emotion_control=NONE` when that is the truth), implement `available()` and
`synthesize()`, and add it to `engines/catalog.py`. `jarvis bench` will pick it
up; the router will only prefer it once it is installed and verified.

## Tests

```bash
python -m pytest backend/tests -q
```

The suite covers the sandbox with real subprocesses, the MCP client against a
protocol-faithful fake server, the CLI hub against a fake hub binary, state
persistence across restarts, and the API including the SSE replay path.
