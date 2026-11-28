# JARVIS architecture

This repository is the Android agent app plus a backend core that gives it a
multilingual, emotionally expressive voice, a real operational state, and one
tool ecosystem. The modules below have tests, and the voice results in
`benchmark.md` come from audio that was actually generated.

```
┌──────────────────────────── Android (Kotlin) ────────────────────────────┐
│  Chat / tools ──► AgentRuntime ──► JarvisSpeakTool ──► JarvisVoice ──► Tts│
│                        │                                   ▲              │
│                        │            VoiceInstruction (JSON)│              │
│  EmotionalOrb ◄── JarvisController ◄── JarvisStateClient (SSE)            │
└───────────────────────────────────┬──────────────────────────────────────┘
                                    │  /events (SSE), /voice/plan, /tools, /memory
┌───────────────────────────────────▼──────────────────────────────────────┐
│                            backend/ (Python)                             │
│  emotions/   taxonomy, context signals, expression engine (16 emotions)   │
│  state/      15-state machine, SQLite event log, spoken status policy     │
│  voice/      profiles (ar, en-GB, en-US), instruction, engine adapters,   │
│              hybrid router, benchmark harness                             │
│  tools/      unified registry, zero-cost + permission policy, sandboxed   │
│              executor, CLI-Anything, API-Anything, MCP client             │
│  memory/     durable SQLite memory                                        │
│  api/        FastAPI: state, SSE, voice planning, tools, memory           │
└──────────────────────────────────────────────────────────────────────────┘
```

## Why the split

The phone must not run Node, model servers or TTS checkpoints. It speaks to one
backend. The backend holds the state machine, the emotion policy and the tool
registry; the phone renders what arrives. When the backend is unreachable the
phone still speaks through an on-device plan and says so in its limitations.

## Emotional voice pipeline

1. `ConversationContext.from_text` extracts multilingual cues (Arabic and
   English keywords, punctuation, emoji) plus seriousness.
2. `EmotionalExpressionEngine.decide` picks an emotion, intensity, delivery
   style and nonverbal behaviours. Operational state has veto power: `error`
   and `recovering` forbid levity; `urgent` forces urgency.
3. `build_instruction` turns that into segments, pauses, emphasis and events,
   using the profile's pause rules and the style's multipliers.
4. `VoiceRouter` selects the best allowed, installed engine per language and
   maps the instruction onto the controls that engine actually supports.
   Unsupported controls become `limitations`, never silent assumptions.
5. The Android client plays the text and shows the same limitations.

## Honesty rules encoded in the code

- An engine that is not installed is reported as skipped, not scored.
- An unverified, uninstalled expressive engine cannot outrank a verified one.
- Piper has no emotion control; the router says so on every emotional request.
- A task with `verdict: failed` is never voiced with the success template.
- API-Anything operations register as `declared`, not `trusted`.
- CLI tools run through one sandboxed executor: allowlisted binary, validated
  subcommand, jailed cwd, scrubbed env, rlimits, timeout, output cap, audit log.

## Files worth reading first

| Concern | Backend | Android |
|---|---|---|
| Emotion taxonomy | `backend/jarvis/emotions/taxonomy.py` | `jarvis/Emotion.kt` |
| Expression decisions | `backend/jarvis/emotions/engine.py` | `jarvis/JarvisSpeakTool.kt` |
| Voice profiles | `backend/jarvis/voice/languages.py` | `jarvis/VoiceProfile.kt` |
| Instruction contract | `backend/jarvis/voice/instruction.py` | `jarvis/VoiceInstruction.kt` |
| Engine capabilities | `backend/jarvis/voice/engines/catalog.py` | `jarvis/VoiceProfile.kt` |
| State machine | `backend/jarvis/state/machine.py` | `jarvis/JarvisState.kt` |
| Spoken status | `backend/jarvis/state/updates.py` | `jarvis/JarvisController.kt` |
| Tool registry | `backend/jarvis/tools/registry.py` | tools in `AgentRuntime` |
| Sandbox | `backend/jarvis/tools/executor.py` | — (backend only) |
| CLI-Anything | `backend/jarvis/tools/cli_anything.py` | — |
| API-Anything | `backend/jarvis/tools/api_anything.py` | — |
| Orb | orb profile per state | `jarvis/EmotionalOrb.kt` |
