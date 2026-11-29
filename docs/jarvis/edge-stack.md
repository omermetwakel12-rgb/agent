# Edge stack: graph, Supabase memory, Cloudflare Worker

Three new pieces, one purpose: let JARVIS remember across devices and answer
cheap questions without waking the heavy host that runs the voice engines.

```
                 phone / CLI
                      |
        +-------------+--------------+
        |                            |
  jarvis serve (FastAPI)      jarvis-edge (Worker)
  full capability             reads only, ~10 ms CPU
        |                            |
        +----------> Supabase <------+
                    PostgREST + RLS
```

## 1. Graph engine (`backend/jarvis/core/graph.py`)

Pure standard library: `json`, `collections`, `math`, `hashlib`. No numpy, no
networkx, no compiled wheels. The optional code scanner imports `ast` and `os`
lazily, so the graph itself works in a runtime without a filesystem.

* Directed weighted edges, deterministic ordering everywhere.
* `topological_order()` and `layers()` for dependency resolution; cycles raise
  `CycleError` carrying the offending path instead of returning a wrong order.
* `relevance(origin)` scores neighbours with golden-ratio decay: a direct
  neighbour is worth `weight * 1/phi` (0.618), two hops 0.382, three 0.236. It is
  breadth-first with best-score-wins, so a closer path always beats a longer one.
* `index_codebase(root)` walks a Python tree and produces nodes for modules,
  classes, functions and methods, plus `contains`, `imports`, `imports_external`
  and `calls` edges. Relative imports (`from ..core.graph import Graph`) are
  resolved to real module nodes; standard-library and third-party imports become
  `ext:` nodes so a query still finds them.
* `to_dict` / `from_dict` / `fingerprint` make sync cheap: an unchanged graph has
  an unchanged SHA-256, so a device can skip the upload entirely.

Measured with `jarvis graph index --root backend` on this container
(43 modules, tests excluded). The exact counts move as the code grows; these are
what the command printed, not an estimate:

| Metric | Value |
|---|---|
| Nodes | 466 (43 modules, 88 classes, 64 functions, 234 methods, 37 external) |
| Edges | 674 (303 contains, 110 imports, 178 external imports, 83 calls) |
| Cycles | none |
| Wall time | 0.08 s for the full tree |

## 2. Persistent memory (`backend/jarvis/storage/`)

`supabase_client.py` speaks PostgREST with `urllib.request` only: `select`,
`insert`, `upsert`, `update`, `delete`, `rpc`. Credentials come from
`SUPABASE_URL` plus `SUPABASE_SERVICE_ROLE_KEY` (fallback `SUPABASE_KEY`). Nothing
raises on a missing key: `available()` returns the reason and callers degrade.

`persistent_memory.py` is local-first. Every write lands in an atomically
replaced JSON file (`<data-dir>/persistent-memory.json`) and is marked dirty;
`sync()` pushes dirty rows, pulls recent remote ones, and returns a report.
Text is compressed before storage (`zlib+base64` from Python, `gzip+base64` from
the Worker) with a short plain `preview` so listings stay readable.

Recall = lexical overlap (Arabic clitics stripped) + importance × φ-decay over
age, one φ step per week. An old but important preference still outranks recent
noise; a stale trivial note drops out of the result set.

## 3. Database (`supabase/migrations/001_jarvis_core_schema.sql`)

Five tables, all with row level security:

| Table | Purpose |
|---|---|
| `jarvis_memory` | compressed context, tags, optional embedding, `phi_weight`, `hits` |
| `jarvis_graph_nodes` | `node_id`, kind, label, weight, `meta jsonb` |
| `jarvis_graph_edges` | source/target/kind/weight, foreign keys to nodes |
| `jarvis_audit_logs` | append-only tool executions, `argv` already redacted |
| `provider_metrics` | per-provider per-day calls, failures, tokens, latency |

Policies scope every table to `owner = auth.uid()`. `service_role` bypasses RLS and
is the only role the Worker and backend use; `anon` gets no grants at all.
`jarvis_audit_logs` has no update or delete grant, so the trail cannot be edited
from a client.

Two SQL helpers do the concurrent work safely: `jarvis_record_provider_call()`
increments counters atomically (no read-modify-write race between two devices on
the same day), and `jarvis_prune_memory()` drops memories that decayed below a
usable weight.

## 4. Edge worker (`cloudflare_worker/`)

Plain ES module, no npm dependencies, 16.4 KiB before gzip.

| Route | Behaviour |
|---|---|
| `GET /health` | public, no auth, reports whether Supabase is configured |
| `GET /graph/nodes`, `GET /graph/edges` | bounded reads (≤500 / ≤2000 rows) |
| `POST /graph/query` | BFS with the same φ decay, depth capped at 3 |
| `GET /memory?q=` | recent memories ranked by `phi_weight`, payload decoded |
| `POST /memory` | compress to `gzip+base64`, checksum, upsert on `(namespace, checksum)` |
| `POST /audit` | redacts `argv` before insert |
| `GET`/`POST /providers/metrics` | read metrics, or bump via the SQL RPC |
| `/voice/*` | **501** with the reason: the Worker cannot host Chatterbox |

Auth is a shared bearer token from `JARVIS_EDGE_TOKEN`, compared by hashing both
sides so the comparison does not leak length or prefix. A Worker with no token
refuses to serve (503) rather than running open.

Speech is excluded deliberately. The free plan gives 10 ms CPU per request
(50 ms on paid) and 128 MB; Chatterbox needs seconds of CPU and hundreds of
megabytes of weights, and Piper still needs its ONNX voices resident. Pretending
otherwise would produce a gateway that times out on the one request that matters.

## What was verified, and how

| Check | Result |
|---|---|
| `pytest backend/tests` | 148 passed (47 new: graph 26, storage 19, server 2) |
| `node --test cloudflare_worker/test/*.test.mjs` | 22 passed (13 route tests with a stubbed Supabase) |
| `node --check src/index.js` | clean |
| `wrangler@4 deploy --dry-run` | bundles, 16.40 KiB / 5.19 KiB gzip |
| Migration parsed by `pglast` (real PostgreSQL grammar) | 70 statements, 5 tables, 17 policies |
| Migration applied to PostgreSQL 17 with Supabase-style roles | applied, 5 tables created |
| 17 behaviour assertions on the live database | RLS on all tables, tenant isolation, append-only audit, FK rejection, upsert, trigger, RPC counters, pruning |
| Real graph rows inserted through the Python row builders | the whole 43-module graph plus one Arabic memory, no shape mismatch |
| Worker gzip payload decoded by the backend | round-trip proven in both directions |

Not verified, and not claimed: a live Supabase project (no credentials here), an
actual `wrangler deploy` (no Cloudflare token), and PostgREST behaviour under
concurrent load.

## Running it

```bash
# local graph + memory, no cloud at all
jarvis graph index --root backend
jarvis graph query mod:jarvis.storage.persistent_memory --limit 5
jarvis memory add "المستخدم يفضل الإجابات القصيرة" --kind preference --importance 0.9
jarvis memory search "الإجابات"

# with Supabase
export SUPABASE_URL=https://<project>.supabase.co
export SUPABASE_SERVICE_ROLE_KEY=<service key>
psql "$DATABASE_URL" -f supabase/migrations/001_jarvis_core_schema.sql
jarvis memory sync

# edge gateway
cd cloudflare_worker
wrangler secret put JARVIS_EDGE_TOKEN
wrangler secret put SUPABASE_URL
wrangler secret put SUPABASE_SERVICE_ROLE_KEY
wrangler deploy
```

`deploy_stack.yml` runs backend tests, checks the migration structure, runs the
worker tests and a wrangler dry-run on every push, and deploys on `main` only
when `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` are present.
