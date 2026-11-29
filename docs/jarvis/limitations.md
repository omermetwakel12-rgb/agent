# Status and limitations

What is implemented and verified in this repository, and what is not.

## Verified here

| Item | Evidence |
|---|---|
| 101 backend tests pass | `python -m pytest backend/tests` |
| Android JARVIS tests pass | `./gradlew testDebugUnitTest` (see the closure report for the current count) |
| Arabic synthesis (Piper) | 3 WAVs, 7.8-10.9 s each, 22050 Hz, 67-74% voiced |
| Arabic synthesis (Chatterbox) | 3 WAVs in the 9-sample run, 24 kHz, transcribed back to the input sentence by Whisper small |
| British English synthesis | Piper `en_GB-alan` plus Chatterbox samples, both transcribed back |
| American English synthesis | Piper `en_US-lessac` plus a Chatterbox sample |
| Real emotion control | Chatterbox exaggeration mapped from intensity, capped at 0.75 after 0.9 produced degenerate audio |
| Language detection | script-based, tested for Arabic and English |
| Code-switching | mixed Arabic/English text splits into per-language segments; `LanguageHints.isCodeSwitched` on the phone |
| Emotion taxonomy | 16 emotions, 10 delivery styles, 15 vocal behaviours |
| State engine | 15 states, illegal transitions rejected, SQLite persistence, replay |
| Spoken status | rate-limited, information-gated, failure never voiced as success |
| Tool registry | dedupe, semantic search, trust/cost/permission checks, analytics |
| CLI sandbox | allowlist, path jail, env scrub, timeout, truncation, audit, approval |
| Credential redaction in audit | tested: a secret argument never reaches the audit file |
| API-Anything adapter | MCP stdio client, tested against a fake server |
| Free public APIs | six providers called for real (weather, FX, Wikipedia, HN, arXiv, GitHub) |
| Provider registry | 7 model providers, paid ones off unless explicitly allowed, usage tracked |
| Orb | parameters driven by the operational state |
| CI | backend tests, Android tests, APK artifact, secret scan, tag release |

## Not verified, with the reason

| Item | Status |
|---|---|
| ElevenLabs-level naturalness | not claimed. Two engines are measured, four are only declared |
| Fast conversational Chatterbox | **no** on this hardware: 48.7 s median latency, RTF 11.3 on 4 vCPU |
| British vs American Chatterbox voices | **same base voice** without reference clips. Piper has distinct voices for both |
| Audible emotion in Piper | not possible; Piper has no emotion conditioning and the router says so |
| Emotion in Chatterbox at high intensity | unreliable above exaggeration 0.75; capped, evidence kept |
| Laughter, sighs, whispers as real audio | no installed engine renders them. Taxonomy and events exist; adapters report them as unsupported |
| Human listening evaluation | not performed. The harness refuses to invent naturalness scores |
| Dialect support beyond MSA | only MSA and Egyptian marked supported, matching the Piper voice |
| VoxCPM / OpenVoice / Coqui / sherpa-onnx scoring | not installed here (checkpoints, licences). Reported as skipped |
| Arabic ASR accuracy | the phone uses Android/Gemini recognition; Arabic recognition accuracy was not measured on a device |
| Phone-to-backend link on a device | the client compiles and its parser is tested; no device was available here |
| API-Anything against a real third-party site | the adapter is tested against a protocol-faithful fake; no third-party site was called, by design |
| CLI-Anything hub against the real registry | tested with a fake hub; the public registry was not contacted |

## Deliberate design limits

- The phone never runs Node or a TTS model. Everything heavy stays on the
  backend or a controlled host.
- The backend has no LLM of its own. It plans voice and state; the app's agent
  supplies the words.
- The state machine has no "success" shortcut: `completed` requires a verified
  verdict, and a failed verdict is spoken as a failure.
