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
python -m pytest backend/tests -q           # 82 tests
jarvis bench --out bench-out                # needs piper-tts + voices
jarvis demo --speak                         # Arabic end-to-end run
```

If Maven Central returns 429, point Gradle at the Google mirror for the local
run only: `./gradlew -I .toolchain/mirror.init.gradle <task>`.

## Invariants

- Piper has no emotion control. Never describe its output as emotional; the
  router and `VoiceInstruction.limitations` must keep saying so.
- A failed task is never voiced with the success template.
- API-Anything operations are `declared`, never `trusted`.
- CLI execution goes through `jarvis/tools/executor.py` only.
- Paid tools are refused unless `allow_paid=True` is passed deliberately.
- Secrets never enter the repo; `.env.example` holds placeholders.

## Environment quirks seen here

- `platforms;android-37.0` is the package name this SDK ships; the CI workflow
  falls back to it.
- The GitHub token available in the OpenHands sandbox is read-only for this
  repository, so pushes must come from a session with `contents: write`.
