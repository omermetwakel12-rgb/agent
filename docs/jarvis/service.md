# JARVIS Nexus service

A standalone FastAPI service around the Nexus engine: one HTTP request carries a
task, the engine plans it, a dynamic council adjudicates every step, approved
steps run inside a jailed workspace, artifacts are verified, and the response
says exactly what happened. Arabic and English are both first-class.

```
POST /api/v1/run   {"instruction": "أنشئ لي مشروعاً أولياً"}
                 -> 200 {"status": "completed", "verification": {"status": "passed"}, ...}
```

## What is actually wired

| Layer | Module | Notes |
|---|---|---|
| Core engine | `backend/jarvis/core/nexus.py` | plan → council → execute → verify → answer |
| Graph memory | `backend/jarvis/core/graph.py` | φ-ranked traversal over the indexed code graph |
| Councils | `backend/jarvis/core/council.py` | roster assembled per step, vetoes with reasons |
| Verification | `backend/jarvis/core/verification.py` | syntax, JSON, TOML, presence, non-empty |
| Memory | `backend/jarvis/storage/persistent_memory.py` | durable JSON, flushed after each run |
| State | `backend/jarvis/state/machine.py` | the run advances the real operational states |
| HTTP | `backend/jarvis/service/app.py` | auth, rate limit, timeout, envelopes |

There was no `nexus_core.py` in this repository when this service was written.
`nexus.py` is the engine module created to play exactly the role that file was
described as having, and it is built on the existing `graph.py`, state machine,
tool registry and memory store rather than a parallel implementation. If you
have a `nexus_core.py` elsewhere, it has not been imported or wrapped here.

Likewise there was no council subsystem to reuse, so `council.py` is new code
whose members reuse the repository's existing `ZeroCostPolicy` and
`PermissionPolicy`.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | service banner and endpoint list |
| `GET` | `/healthz` | liveness, version, whether auth is on |
| `GET` | `/readyz` | workspace writable, capabilities, tool count; 503 when not ready |
| `GET` | `/api/v1/meta` | engine capabilities, limits, locales |
| `POST` | `/api/v1/run` | run one instruction |
| `POST` | `/api/v1/agent` | alias of `/api/v1/run` |
| `GET` | `/api/v1/tasks/{id}` | fetch a finished run (bounded history) |
| `GET` | `/docs` | OpenAPI UI |

Request body (`extra` fields are rejected with 422):

```json
{
  "instruction": "text, 1..2000 chars",
  "locale": "ar | en | null (detected)",
  "max_steps": 1,
  "approve_dangerous": false
}
```

`instruction` also accepts `task`, `prompt` or `input` as the field name.

Response highlights: `status` (`completed | failed | blocked`), `verification`
(`passed | failed | inconclusive` plus every check with path and line), `steps`
with per-step status and reason, `councils` with each vote, `artifacts`, `answer`
in the request's language, `state` and `state_trail`, `timings`, `warnings`,
`limitations`.

Errors all share one envelope:

```json
{"error": {"code": "invalid_payload", "message": "instruction: String should have at least 1 character", "request_id": "..."}}
```

| Status | `code` | When |
|---|---|---|
| 401 | `http_error` | token configured and missing/wrong |
| 413 | `payload_too_large` | body over 64 KiB |
| 422 | `invalid_payload` | schema violation |
| 429 | `http_error` | rate limit, `Retry-After` set |
| 504 | `run_timeout` | run exceeded `JARVIS_RUN_TIMEOUT_S` |
| 500 | `internal_error` | unexpected engine failure, no internals leaked |

## Environment

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `7860` | listen port (Render/Railway inject it) |
| `JARVIS_API_TOKEN` | unset | when set, every `/api/v1/*` call needs `Authorization: Bearer <token>` |
| `JARVIS_DATA_DIR` | `.jarvis` | memory and state files |
| `JARVIS_WORKSPACE` | `workspace` | the only directory the engine may write to |
| `JARVIS_INDEX_ROOT` | unset | tree to index for `inspect` requests |
| `JARVIS_RATE_LIMIT` | `30` | requests per minute per client IP |
| `JARVIS_RUN_TIMEOUT_S` | `20` | wall clock budget per run |
| `JARVIS_MAX_STEPS` | `8` | plan budget |
| `JARVIS_GRANTED_PERMISSIONS` | `fs.read,fs.write` | permission grants |
| `JARVIS_ALLOW_PAID` | `false` | paid tool tiers stay blocked by default |
| `JARVIS_ALLOWED_ORIGINS` | unset | comma list for CORS; unset means no CORS |
| `JARVIS_TRUST_PROXY` | `false` | read the client IP from `X-Forwarded-For`; enable only behind a proxy you control |
| `JARVIS_TASK_HISTORY` | `50` | finished runs kept in memory |

## Run it locally

```bash
pip install -e "backend[server]"
uvicorn jarvis.service.app:app --host 127.0.0.1 --port 7860
curl -sS -X POST localhost:7860/api/v1/run \
  -H 'content-type: application/json' \
  -d '{"instruction":"create a small project"}'
```

CLI equivalent: `jarvis run "create a small project"`.

## Deploy

### Docker (works on any host, including Hugging Face Spaces)

```bash
docker build -t jarvis-nexus .
docker run -p 7860:7860 -v jarvis-data:/data -e JARVIS_API_TOKEN=... jarvis-nexus
```

The image runs as uid 10001, keeps state in `/data` and `/workspace`, and has a
`HEALTHCHECK` on `/healthz`.

### Render

- Blueprint-free path: new Web Service → Docker → repository root → the
  `Dockerfile` is detected, or use the native Python runtime, which reads
  `requirements.txt` and the `Procfile`.
- Set `JARVIS_API_TOKEN` in the dashboard; attach a persistent disk at `/data`
  so memory survives deploys.
- Set `JARVIS_TRUST_PROXY=true` so the per-IP rate limit sees the real client
  address instead of the proxy's.
- Free instances sleep when idle and cold-start on the next request; the first
  call after a sleep is slow. Mount the disk or accept memory reset on sleep.

### Railway

- Deploy from the repository; Nixpacks uses `requirements.txt` + `Procfile`, or
  point it at the `Dockerfile`.
- Add a volume at `/data`, set `JARVIS_API_TOKEN` and `JARVIS_TRUST_PROXY=true`.

### Hugging Face Spaces (Docker SDK)

- Create a Space with the Docker SDK and push this repository (or copy
  `Dockerfile`, `backend/`, `.dockerignore`).
- Spaces expect port 7860, which is the image default; `app_port: 7860`.
- Spaces are public by default: set `JARVIS_API_TOKEN` as a Space secret.
- Space storage is ephemeral unless you enable persistent storage.

## Limits of this deployment, stated plainly

- **No language model plans anything.** The planner is a deterministic intent
  classifier over a fixed step library. Quality of the plan depends on that
  library, not on a model.
- **The task history is per process.** `GET /api/v1/tasks/{id}` only sees runs
  handled by the instance that served them; scale-out requires the Supabase
  store.
- **A timed-out run keeps going.** The engine call runs in a worker thread;
  `504` tells the client the truth, but the thread finishes its work. Limits are
  small, so the overrun is bounded by `JARVIS_MAX_STEPS`.
- **Rate limiting is in-process**, so with several instances the effective limit
  is per instance. `X-Forwarded-For` is ignored unless `JARVIS_TRUST_PROXY=true`,
  because that header is client-controlled when no trusted proxy rewrites it.
- **`research` intent does not browse.** It searches the local tool registry and
  returns catalogue metadata; live retrieval needs a configured provider.
- **`inspect` only understands Python** (`ast`-based indexing).

Nothing in this service claims a capability it does not have; every result
carries `limitations[]` saying what was not done.
