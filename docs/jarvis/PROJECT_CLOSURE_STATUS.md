# Stage status: emotional voice, free providers, verified builds

What this stage added on top of the existing JARVIS layer, what was measured,
and what is still missing. Every number below was produced on this machine and
can be reproduced with the commands in the repository.

## Added in this stage

| Area | What changed |
|---|---|
| Expressive TTS | Chatterbox engine adapter (`jarvis/voice/engines/chatterbox.py`): warm worker in its own virtualenv, line protocol, real `exaggeration` control mapped from emotional intensity, capped at 0.75 after 0.9 degenerated |
| Engine selection | `JARVIS_VOICE_ENGINE` pins an engine; unknown names raise instead of silently falling back |
| Speech recognition hints | `LanguageHints` / `RecognitionPreference` on the phone: Arabic, British, American, Arabic+English, auto; `Dictation` passes the hint list to the recogniser; reply locale follows the spoken language |
| Free model/API registry | `jarvis/providers`: 7 model providers with cost and configuration state, 9 free public APIs with validation and usage counters; `/providers` on the HTTP API |
| Tool safety | Credential redaction in the CLI executor audit log (secret flags, inline `key=value`, provider-shaped tokens) |
| Docs | Rewritten benchmark and limitations documents with measured values |

## Verified here

| Item | Result |
|---|---|
| Backend tests | 101 passed |
| Android unit tests | 522 run, 4 failed, 4 skipped (see below) |
| Android APK | `app/build/outputs/apk/debug/app-debug.apk`, 102.7 MB, sha256 `3490b6e2a60b29439e96d66a366be031759c8e0d34c16a16c2dbb97756a19b09`; 18 dex files, JARVIS classes present in `classes3.dex` |
| Arabic speech synthesis | Piper `ar_JO-kareem-medium` and Chatterbox, 3 sentences each, transcribed back by Whisper small |
| British English synthesis | Piper `en_GB-alan-medium` and Chatterbox, transcribed back |
| American English synthesis | Piper `en_US-lessac-medium` and Chatterbox |
| Emotional intensity control | Chatterbox exaggeration 0.35 vs 0.75 audible; 0.9 degenerate, therefore capped |
| Free APIs called for real | open-meteo, frankfurter, wikipedia, hackernews, arxiv, github |
| Piper benchmark | 9/9 samples, median 0.845 s, RTF 0.18 |
| Chatterbox benchmark | 9/9 samples, median 48.7 s, RTF 11.3 on 4 vCPU |

## The four failing Android tests

None of them touch the code added here.

| Test | Failure | Reading |
|---|---|---|
| `CameraPhotoTest` | Robolectric refuses to start: "Android SDK 36 requires Java 21 (have Java 17)" | environment: install JDK 21 or run that test with `@Config(sdk = 35)` |
| `MachinesTest.jobsRunDetachedAndReport` | detached job output assertion | spawning a local sshd in the sandbox |
| `OpenUiButtonsAndPromptTest` (2 tests) | Compose click produces no send/uri event | OpenUI block rendering, unrelated area |

The files behind these tests are untouched by this stage, so treat them as open
issues to investigate rather than regressions of the voice work.

## Still missing

- Laughter, sighs, whispers and other nonverbal vocalisations as real audio: no
  installed engine renders them; adapters report them as unsupported.
- British vs American profile separation in Chatterbox: needs one reference clip
  per profile.
- Fast expressive speech: Chatterbox is ~50 s per sentence on 4 CPU cores.
- Human listening scores: not performed, and not invented.
- Device-level tests: no phone or emulator in this environment.

See [limitations](limitations.md) and [benchmark](benchmark.md).

## Delivery state

The work is committed locally on branch `jarvis-emotional-voice`
(`32537a6`, on top of `bf7bfc6`).

The push did not happen. The sandbox credential is read-only for this
repository: `git push` returns `403`, and the token reports no OAuth scopes
(`x-oauth-scopes:` is empty), so the Git Data API also refuses
(`Resource not accessible by integration`). To publish from a machine with
write access:

```bash
git push -u origin jarvis-emotional-voice
gh pr create --fill --base main --head jarvis-emotional-voice
```
