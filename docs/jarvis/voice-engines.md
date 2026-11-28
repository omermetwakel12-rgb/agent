# Voice engines and cost policy

`backend/jarvis/voice/engines/catalog.py` declares the engines. A declaration is
not a capability claim: each entry records what the model actually exposes, and
`verified` says whether this repository has produced audio with it.

| Engine | Arabic | Emotion control | Nonverbal | Cost | License | Verified here |
|---|---|---|---|---|---|---|
| piper | yes (`ar_JO`) | none | no | free, local | MIT | **yes** |
| chatterbox | declared | exaggeration | no | free, local | MIT | no |
| voxcpm | declared | style prompt | no | free, local | Apache-2.0 | no |
| sherpa-onnx | via models | none | no | free, local | Apache-2.0 | no |
| openvoice | tone conversion | reference tone | no | free, local | MIT | no |
| coqui XTTS v2 | yes | none | no | free, local | **CPML: non-commercial** | no |

`premium-tts` is a tool descriptor for a hosted ElevenLabs-class API, not a
local engine. It is tier `PAID`, so `ZeroCostPolicy` refuses it unless
`allow_paid=True` is passed deliberately.

## Selection rules

1. Block paid engines unless `allow_paid=True` is passed explicitly.
2. Block non-commercial engines when `commercial_only=True`.
3. Require language support for the profile key (`ar`, `en-GB`, `en-US`).
4. With `require_available=True` (the default) only installed engines qualify.
5. Among the survivors, prefer installed, then verified, then expressive.
   An unverified engine that is neither installed nor verified never outranks a
   verified one, so the router cannot advertise controls it cannot deliver.

## Mapping emotion onto real controls

| Engine control | Used for |
|---|---|
| `length_scale` (Piper) | pace from emotion + style |
| `noise_scale` / `noise_w` (Piper) | subtle variation; not emotion |
| pause insertion | punctuation, style multipliers, Arabic clause rules |
| `exaggeration` (Chatterbox) | arousal-driven emphasis |
| style prompt (VoxCPM) | free-text style description |
| reference tone (OpenVoice) | timbre transfer from a reference clip |

Anything not in that table is reported in `VoiceInstruction.limitations`.

## Zero-cost classification

| Item | Class | Notes |
|---|---|---|
| Piper voices | free, local | MIT model and code; CPU inference |
| Chatterbox, VoxCPM, XTTS | free, local | licence and hardware apply |
| API-Anything | free software | the sites it calls may rate-limit or require your own session |
| CLI-Anything | free software | runs local CLIs |
| Hosted TTS APIs | paid | blocked unless explicitly enabled |
| Cloud LLM inference | paid | not used by this backend |

A free licence is not free compute: local inference costs CPU time, and hosted
free tiers cost quota. The benchmark records latency and RTF so the trade-off is
visible.
