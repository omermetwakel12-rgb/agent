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
jarvis bench --engines chatterbox     # measure one engine only
jarvis providers --free-only          # model providers and free public APIs
jarvis tools --query "research the web"
jarvis demo --speak                  # the Arabic end-to-end run
jarvis graph index --root .          # map modules, classes, functions, imports
jarvis graph query mod:jarvis.core.graph --limit 5
jarvis memory add "المستخدم يفضل العربية" --kind preference --importance 0.9
jarvis memory search "العربية"
jarvis memory sync                   # push/pull with Supabase when configured
jarvis serve                         # HTTP + SSE on 127.0.0.1:8765
jarvis run "create a small project"   # one instruction: plan, council, execute, verify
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
| GET | `/providers` | model providers (cost, configured), free APIs, usage |
| GET | `/providers/{name}` | one provider or API, with what it needs |
| GET | `/graph` | graph stats, fingerprint, phi, storage path |
| POST | `/graph/index` | `{"root": "backend", "include_tests": false}` |
| POST | `/graph/query` | `{"origin": "mod:jarvis.core.graph", "depth": 3, "limit": 10}` |
| GET | `/storage` | local memory count, dirty rows, Supabase reachability |
| POST | `/storage/sync` | `{"push": true, "pull": true}`; reports, never raises |

## Nexus service (deployable)

`jarvis/service/app.py` is a standalone FastAPI service for hosts that only want
the task API: `POST /api/v1/run` (alias `/api/v1/agent`) takes
`{"instruction": "..."}`, and returns the plan, each council verdict, every step
result, the verification checks and an answer in the request's language.

```bash
pip install -e "backend[server]"
uvicorn jarvis.service.app:app --host 0.0.0.0 --port 7860
```

| Method | Path | Purpose |
|---|---|---|
| GET | `/healthz` | liveness, version, whether a token is required |
| GET | `/readyz` | workspace writable, capabilities, tool count; 503 when not ready |
| GET | `/api/v1/meta` | engine capabilities, limits, locales |
| POST | `/api/v1/run` | run one instruction (Arabic or English) |
| POST | `/api/v1/agent` | alias of `/api/v1/run` |
| GET | `/api/v1/tasks/{id}` | fetch a finished run from the bounded history |

Bearer auth via `JARVIS_API_TOKEN`, a per-IP rate limit, a run timeout, a 64 KiB
body cap and one error envelope are built in. `Dockerfile`, `Procfile` and
`requirements.txt` at the repository root deploy it on Render, Railway or
Hugging Face Spaces; see `docs/jarvis/service.md`.

## Layout

```
jarvis/emotions   taxonomy, context signals, expression engine
jarvis/voice      profiles, instruction contract, engines, router, benchmark
jarvis/state      state machine, event log, spoken status policy
jarvis/tools      registry, policy, sandbox, CLI-Anything, API-Anything, MCP
jarvis/providers  model providers, free public APIs, usage tracking
jarvis/memory     durable SQLite memory
jarvis/core       topological graph engine (phi-decay relevance, AST indexer)
jarvis/storage    Supabase REST client and the durable memory layer
jarvis/api        FastAPI app (voice, state, tools, graph, storage, SSE)
jarvis/service    standalone Nexus service: run endpoint, auth, limits
tests             193 tests, no network, no mocks of the code under test
```

## Chatterbox

Chatterbox lives in its own virtualenv because it pins a different torch build:

```bash
python -m venv /path/to/tts-venv
/path/to/tts-venv/bin/pip install chatterbox-tts==0.1.7 torch --index-url https://download.pytorch.org/whl/cpu
export JARVIS_CHATTERBOX_PYTHON=/path/to/tts-venv/bin/python
```

The adapter starts that interpreter once, keeps it warm, talks a line-delimited
JSON protocol with it, and ignores anything the model prints outside the
protocol. Generation on 4 CPU cores takes about 50 seconds per sentence: use
`JARVIS_VOICE_ENGINE=piper` when you need a fast reply, and Chatterbox when you
need emphasis.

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
