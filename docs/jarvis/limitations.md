# Status and limitations

What is implemented and verified in this repository, and what is not.

## Verified here

| Item | Evidence |
|---|---|
| 82 backend tests pass | `python -m pytest backend/tests` |
| 11 Android JARVIS tests pass | `./gradlew testDebugUnitTest --tests "com.past9.phoneaos.JarvisCoreTest"` |
| Arabic speech synthesis | 3 WAVs, 7.8-10.9 s each, 22050 Hz, 67-74% voiced |
| British English synthesis | 3 WAVs, 4.7-5.6 s, distinct voice (`en_GB-alan`) |
| American English synthesis | 3 WAVs, 3.4-4.2 s, distinct voice (`en_US-lessac`) |
| Language detection | script-based, tested for Arabic and English |
| Code-switching | mixed Arabic/English text splits into per-language segments |
| Emotion taxonomy | 16 emotions, 10 delivery styles, 15 vocal behaviours |
| State engine | 15 states, illegal transitions rejected, SQLite persistence, replay |
| Spoken status | rate-limited, information-gated, failure never voiced as success |
| Tool registry | dedupe, semantic search, trust/cost/permission checks, analytics |
| CLI sandbox | allowlist, path jail, env scrub, timeout, truncation, audit, approval |
| API-Anything adapter | MCP stdio client, tested against a fake server |
| Orb | parameters driven by the operational state |
| CI | backend tests, Android tests, APK artifact, secret scan, tag release |

## Not verified, with the reason

| Item | Status |
|---|---|
| ElevenLabs-level naturalness | not claimed. Piper is verified; expressive engines are declared, not installed or scored |
| Audible emotion in Piper | **not possible**. Piper has no emotion conditioning; the router reports this on every request |
| Laughter, sighs, whispers as real audio | no installed engine renders them. The taxonomy and events exist; the adapter reports them as unsupported |
| Human listening evaluation | not performed. The harness refuses to invent naturalness scores |
| Dialect support beyond MSA | only MSA and Egyptian are marked genuinely supported, matching the Piper voice; Gulf, Levantine and Moroccan are marked unsupported |
| Chatterbox / VoxCPM / OpenVoice / Coqui scoring | not installed here (torch + checkpoints). They appear as skipped in `benchmark.md` |
| Arabic ASR | the app uses the Android recogniser; the backend does not ship one, and Arabic accuracy was not measured |
| API-Anything against a real site | the adapter is tested against a protocol-faithful fake. No third-party site was called, by design |
| CLI-Anything hub against the real registry | tested with a fake hub; install/execute paths are exercised, the public registry was not contacted |
| Phone-to-backend link on a device | the client compiles and its parser is tested; no device was available in this environment |
| APK built here | local Kotlin compilation succeeded; the APK is built by CI, not in this environment |

## Deliberate design limits

- The phone never runs Node or a TTS model. Everything heavy stays on the
  backend or a controlled host.
- The backend has no LLM of its own. It plans voice and state; the app's agent
  supplies the words.
- The state machine has no "success" shortcut: `completed` requires a verified
  verdict, and a failed verdict is spoken as a failure.
