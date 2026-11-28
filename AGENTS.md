# Repository notes

Android Kotlin agent app (`com.past9.phoneaos`) plus the Python JARVIS core in
`backend/`. Docs for the JARVIS layer live in `docs/jarvis/`.

## Build and test

```bash
# Android (JDK 17 + Android SDK with platform 37 / build-tools 37.0.0)
./gradlew testDebugUnitTest --tests "com.past9.phoneaos.JarvisCoreTest"
./gradlew assembleDebug                     # app/build/outputs/apk/debug/app-debug.apk

# Backend
pip install -e "backend[dev,voice]"
python -m pytest backend/tests -q           # 193 tests
jarvis run "create a small project"         # nexus: plan -> council -> execute -> verify
uvicorn jarvis.service.app:app --port 7860  # deployable service (needs backend[server])
jarvis bench --out bench-out                # needs piper-tts + voices
jarvis demo --speak                         # Arabic end-to-end run
jarvis graph index --root backend           # code graph snapshot
jarvis memory sync                          # no-op and honest when Supabase is unset

# Service image (builds as uid 10001, listens on $PORT, default 7860)
docker build -t jarvis-nexus . && docker run -p 7860:7860 jarvis-nexus

# Edge gateway
cd cloudflare_worker && node --check src/index.js && npm test
npx wrangler@4 deploy --dry-run --outdir /tmp/dry   # proves it bundles
```

To validate the SQL without a Supabase project, run PostgreSQL locally, create
`auth.users` plus the `anon`/`authenticated`/`service_role` roles, then apply
`supabase/migrations/001_jarvis_core_schema.sql`. `pglast` parses it too, but only
a real server proves the policies behave.

If Maven Central returns 429, point Gradle at the Google mirror for the local
run only: `./gradlew -I .toolchain/mirror.init.gradle <task>`.

## Invariants

- Piper has no emotion control. Never describe its output as emotional; the
  router and `VoiceInstruction.limitations` must keep saying so.
- A failed task is never voiced with the success template.
- API-Anything operations are `declared`, never `trusted`.
- CLI execution goes through `jarvis/tools/executor.py` only.
- The nexus planner is deterministic. Never describe its plans as model
  reasoning, and keep `limitations[]` populated.
- A run reports `verification: inconclusive` when it wrote nothing; that is not
  a pass, and the answer text must not imply one.
- Councils veto with reasons attached. A blocked step never silently retries as
  another step.
- Paid tools are refused unless `allow_paid=True` is passed deliberately.
- Secrets never enter the repo; `.env.example` holds placeholders.

- Chatterbox runs in its own virtualenv (`JARVIS_CHATTERBOX_PYTHON`); the
  adapter speaks a line protocol to a warm worker and must ignore non-protocol
  output. Exaggeration above 0.75 degenerates, so it is capped.
- `JARVIS_VOICE_ENGINE` pins an engine on purpose; an unknown name raises
  instead of falling back.
- Free public APIs are called through `jarvis/providers/registry.py` only, and a
  failed call is recorded in usage rather than hidden.
- `jarvis/core/graph.py` imports only `json`, `collections`, `math`, `hashlib`
  at module scope; `ast`/`os` stay inside `index_codebase`. Keep it that way so
  the engine still loads on a stripped runtime.
- `jarvis/storage` never raises on an unreachable Supabase. Offline is a reported
  state, not an exception: a phone in a tunnel must still remember.
- The edge worker never synthesises speech. `/voice/*` answers 501 on purpose;
  Chatterbox and Piper need CPU and RAM the Workers free plan does not have.
- Worker secrets stay in `wrangler secret put` / GitHub secrets, never in
  `wrangler.toml` or the JS bundle.

## Environment quirks seen here

- `platforms;android-37.0` is the package name this SDK ships; the CI workflow
  falls back to it.
- The GitHub token available in the OpenHands sandbox is read-only for this
  repository, so pushes must come from a session with `contents: write`.
- Maven Central answers 429 on this network. A Gradle init script
  (`~/.gradle/init.d/central-mirror.gradle`) puts Google's read-only mirror
  first; the repository build files are untouched.
