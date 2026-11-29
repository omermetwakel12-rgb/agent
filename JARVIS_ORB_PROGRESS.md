# JARVIS Orb — progress

Living record of the orb work. One section per task; nothing is marked complete here
until it has been built and tested.

## Task 1 — Cinematic orb (complete)

Layered, volumetric orb replacing the original disc + ring + dot:

- Eight layers on one canvas: atmosphere, chromatic fringe, sphere body, inner shadow,
  specular bloom, rim sweep, audio ripples, orbiting motes.
- Real signals only: microphone RMS while listening, a `Visualizer` on the playback
  session while speaking, the agent's own status otherwise. When the phone refuses a
  visualizer the frame stays silent and the orb falls back to its state animation.
- Full-screen orb route (opened from the chat bar), edge lighting that follows the voice,
  haptics, adaptive quality (7/12/18 motes by device RAM).
- Shipped in release `v0.12.13-jarvis.1` (versionCode 89), signed with the repository
  keystore, verified by CI and by re-downloading the published APK.

Files: `jarvis/EmotionalOrb.kt`, `ui/screens/Orb.kt`, `voice/AudioMeter.kt`,
`res/values/strings_orb.xml`, `test/OrbTest.kt`, plus hooks in `MainActivity.kt`,
`ui/screens/Chat.kt`, `voice/Dictation.kt`, `voice/Tts.kt`.

## Task 2 — Four animation states (complete)

### Implemented states

One new type, `OrbMood`, holds the four animation states as six numbers the renderer
already understood. Nothing in the rendering was rebuilt; the states change what drives it.

| State | energy | breath | circulation | rippleRate | shimmer | motes | Reads as |
|---|---|---|---|---|---|---|---|
| IDLE | 0.18 | 0.020 | 0.15 | 0.6 | 0.05 | 0.25 | slow breathing, barely-there movement, near-constant brightness |
| LISTENING | 0.45 | 0.045 | 0.45 | 2.4 | 0.14 | 0.55 | larger, brighter, ripples answer the voice |
| THINKING | 0.50 | 0.030 | 1.00 | 0.9 | 0.08 | 0.45 | fastest internal circulation, quiet outside, no spinner |
| SPEAKING | 0.62 | 0.060 | 0.60 | 3.2 | 0.30 | 0.75 | strongest brightness variation, breathes with the voice |

How each requirement is met:

- **IDLE** — breathing depth 0.02 at one cycle per 9 s loop, circulation 0.15 (the swirl
  is almost static), shimmer 0.05 so brightness varies by ~5 % at most.
- **LISTENING** — core sits 0.45 energy vs 0.18, so it is visibly larger; ripple rate 2.4
  and the microphone level still adds up to +0.05 of expansion, so it answers the voice.
- **THINKING** — circulation 1.00 rotates the internal swirl a full turn per 9 s loop
  (three times idle) while rippleRate drops to 0.9: motion inside, calm outside. No
  spinner, no progress ring, no added element.
- **SPEAKING** — shimmer 0.30 (six times thinking) drives the brightness multiplier, breath
  0.060 gives the rhythmic expansion/contraction, ripple rate 3.2 is the highest.

### Files modified

- Added `app/src/main/java/com/past9/phoneaos/jarvis/OrbMood.kt` — the four states, the
  fifteen-to-four mapping, and the signal rule.
- `jarvis/EmotionalOrb.kt` — mood drives animated parameters; removed the old string-keyed
  `Motion` table; added the internal-circulation layer (a cached sweep gradient inside the
  sphere, drawn only when circulation is above 0.02); brightness now modulates each layer
  through the `alpha` argument instead of rebuilding brushes.
- `ui/screens/Orb.kt` — accepts an optional `mood` (defaults to the one its state means)
  and passes it through.
- `app/src/test/java/com/past9/phoneaos/OrbTest.kt` — mood tests, four-mood render test,
  mid-flight state-change test, bounded breathing/brightness tests.
- Added this file.

Not touched: `AudioMeter.kt`, `Dictation.kt`, `Tts.kt`, `MainActivity.kt`, `Chat.kt`,
navigation, and every other screen. No new dependencies.

### State integration

`OrbMood.forSignals(dictating, speaking, working, helpers)` applies the same precedence
the orb already used — listening, then speaking, then the agent's work, then idle — and
returns the animation state. `OrbMood.of(state)` folds the backend's fifteen operational
states onto the four: `STANDBY` → IDLE; `WAKE_DETECTED`, `LISTENING`, `UNDERSTANDING`,
`INTERRUPTED` → LISTENING; `THINKING`, `PLANNING`, `RESEARCHING`, `EXECUTING`, `VERIFYING`,
`WAITING_FOR_USER`, `RECOVERING` → THINKING; `SPEAKING`, `COMPLETED`, `ERROR` → SPEAKING.

No backend events were invented: the app's existing signals (`dictating`, `g.speaking`,
agent status) feed `orbStateFor`, which is unchanged.

### Transitions

Every mood value is wrapped in `animateFloatAsState` (600–700 ms), so a state change
interpolates. The animation clock is a single `rememberInfiniteTransition` that is never
recreated, the mote field is remembered independently of the state, and no brush depends
on the mood, so switching states mid-breath does not restart the loop or re-seed the
field. Tint and energy already animated before; breathing, circulation, ripple rate,
brightness variation and mote presence now animate too.

### Build results

- `compileDebugKotlin` — BUILD SUCCESSFUL.
- `testDebugUnitTest` (orb classes) — BUILD SUCCESSFUL, 19 tests, 0 failures.
- `testDebugUnitTest` (whole app) — BUILD SUCCESSFUL, 547 tests, 0 failures.

### Actual test results

Orb classes (local, `testDebugUnitTest`):

| Class | Tests | Failures |
|---|---|---|
| OrbTest | 6 | 0 |
| OrbMoodTest | 4 | 0 |
| OrbPhysicsTest | 4 | 0 |
| AudioMeterTest | 4 | 0 |

New in Task 2: all fifteen states fold onto exactly four moods; the four states are
ordered so they read differently (listening > idle energy, thinking > everyone on
circulation, speaking > thinking on shimmer, speaking > idle on breath); signals choose
the right state; every mood stays inside its physical limits; each of the four moods
draws; a state change mid-flight keeps drawing; breathing and brightness stay bounded.

Pixel measurement (`OrbStatesPixelTest`, Robolectric native graphics, 300dp frame, real
Skia rasterisation, two moments 690 ms apart in the loop):

| State | lit fraction of frame | mean luminance | brightness change over 690 ms |
|---|---|---|---|
| IDLE | 0.0025 | 0.0025 | 0.00013 |
| LISTENING | 0.0241 | 0.0033 | 0.00044 |
| THINKING | 0.0385 | 0.0041 | 0.00110 |
| SPEAKING | 0.0608 | 0.0112 | 0.00182 |

That is the intended ordering measured rather than assumed: idle lights ~1/10th of what
listening lights and varies least; speaking lights the most and varies ~14x more than idle;
thinking sits between them with motion inside rather than brightness outside. The test also
compares the four frames pairwise (12x12 luminance signatures) and fails if any two states
render within 0.004 of each other.

Full suite: `testDebugUnitTest` — BUILD SUCCESSFUL, **547 tests, 0 failures, 4 skipped**
(541 before Task 2, +6 new).

### Remaining work

- Visual confirmation on a physical device: the state differences are now measured on
  rendered pixels and the four states render in tests, but nobody has watched them move on
  real hardware. Frame timing on a low-RAM phone is also unmeasured — the pixel test proves
  the states differ, not that they hold 60 fps on a specific device.
- IDLE currently maps only from `STANDBY`; if the backend later distinguishes a "sleeping"
  state it should map to IDLE rather than being folded into another mood.
- Task 3 not started, by instruction.

## Task 3 — Real-time audio reactivity (complete)

### Audio integration architecture

```
microphone ─┐
            ├─> AudioEnvelope ──> OrbAudio ──> draw phase ──> EmotionalOrb
playback ───┘   (normalise,          (Compose      (reads state,    (existing
                 attack/release)      states)       no recompose)    layers)
```

Four stages, each doing one job:

1. **Source.** Microphone: the RMS of the same 100 ms PCM buffers `Dictation` already
   sends to the recogniser — one `AudioRecord`, no second session. Playback: the
   `Visualizer` on the `MediaPlayer`'s audio session, reduced to level and three bands.
2. **Shape.** `AudioEnvelope` normalises (square-root curve, 0.02 noise gate) and smooths
   with a fast attack and a slower release, so speech reads at once and silence fades.
3. **Transport.** `OrbAudio` holds four snapshot floats. It is not a flow: a flow emission
   would recompose every collector at 10 Hz for a value only a canvas reads.
4. **Draw.** `EmotionalOrb` reads the holder inside `onDrawBehind` and applies one more
   frame-rate smoothing pass. A sample invalidates a draw, never a composition.

Intensity drives expansion (core fraction already took `level`) and now brightness too
(`bright *= 1 + 0.22 * level`), so loud speech lights the orb and a pause settles it back to
the state's baseline. Bands keep their own jobs: low expands the core, mid speeds the rim
sweep, high lights the motes.

### Actual signal sources

| Source | Where | Rate | Shape |
|---|---|---|---|
| Microphone | `Dictation` `AudioRecord` (16 kHz mono, `VOICE_RECOGNITION`), RMS of each 100 ms buffer | 10 Hz | `AudioEnvelope.forMicrophone` — attack 0.55, release 0.18 |
| TTS playback | `AudioMeter` `Visualizer` on the playback `MediaPlayer` session, waveform energy + zero-crossing rate | 10 Hz | `AudioEnvelope.forPlayback` — attack 0.60, release 0.10 |

Both are real signals. Neither is synthesised: when a source is unavailable the holder is
simply never written, and the orb keeps its state animation.

### Performance and lifecycle

- No FFT anywhere: energy and zero-crossing rate on one buffer, one multiply-add per sample
  for the envelope.
- No per-sample recomposition: the level travels through `OrbAudio` (snapshot state) and is
  read in the draw phase. The screen-level `micLevel` Compose state and the
  `collectAsStateWithLifecycle` of the playback frame were removed, along with the
  `animateFloatAsState` for level and bands and the edge-light animation.
- The playback collector is a `LaunchedEffect` inside the orb route, so it starts when the
  screen appears and is cancelled when it leaves.
- `AudioMeter.detach()` (called from `Tts.stop()` and the completion listener) releases the
  visualizer and zeroes the frame; `Dictation.close()` now resets the envelope and emits a
  final zero, so a stream that dies mid-sentence cannot leave the orb lit.

### Files modified

- Added `voice/AudioEnvelope.kt` — normalisation, attack/release, per-source shapes.
- Added `jarvis/OrbAudio.kt` — the draw-phase holder.
- `voice/Dictation.kt` — envelope on the capture thread; reset on finish and on close.
- `voice/AudioMeter.kt` — envelope on the visualizer thread; bands scaled with the level.
- `jarvis/EmotionalOrb.kt` — `audio` parameter, draw-phase reads and smoothing, brightness
  follows voice intensity. Rendering layers unchanged.
- `ui/screens/Orb.kt` — `audio` parameter; edge light moved into the draw phase.
- `MainActivity.kt` — one `OrbAudio`, written by both sources, collected playback scoped to
  the orb screen.
- Added `AudioEnvelopeTest.kt`, `OrbAudioReactivityTest.kt`.

### Tests executed

New, 11 tests:

- `AudioEnvelopeTest` (6): normalisation lifts quiet speech and gates room noise; a rising
  signal is smoothed and never snapped; silence decays gradually and reaches rest; values
  stay in 0..1; reset forgets the previous utterance; playback releases more slowly than
  the microphone.
- `OrbAudioReactivityTest` (5, measured on rendered pixels): microphone level expands and
  brightens the listening orb; microphone silence returns it to the resting look; playback
  drives the speaking orb and its pauses ease it back; with no audio the orb keeps its state
  look; samples are clamped.

Measured pixel deltas (lit fraction of frame / mean luminance):

| Scenario | Before | After |
|---|---|---|
| Microphone, quiet → speech | 0.0683 / 0.0082 | 0.0729 / 0.0131 |
| Microphone, speech → silence | 0.0729 / 0.0131 | 0.0567 / 0.0093 |
| Playback baseline → loud → pause | 0.0701 / 0.0127 | 0.0774 / 0.0203 → 0.0625 / 0.0156 |

### Build result

- `compileDebugKotlin` — BUILD SUCCESSFUL.
- `testDebugUnitTest` (whole app) — BUILD SUCCESSFUL, **559 tests, 0 failures, 4 skipped**
  (547 before Task 3).

### Remaining limitations

- The device-recogniser dictation path (`legacyMic`) produces **no level**: `SpeechRecognizer`
  owns the microphone, and opening a second `AudioRecord` would be a second session, which
  this task forbids. On that path the orb listens with its state animation and no audio
  response. The Gemini live path — the default whenever a key is set and the device is
  online — is fully reactive.
- `Visualizer` can be refused by the platform (it needs the audio session and, on some
  devices, `RECORD_AUDIO`). When refused, playback has no signal and the orb falls back to
  its state animation; it does not fake one.
- The final smoothing pass runs per drawn frame, so on a heavily throttled device the fall
  is slower in wall-clock time than on a fast one. The envelope's own decay is rate-correct.
- Nobody has watched this on a physical device yet. The microphone and playback paths are
  verified at the unit and pixel level; real acoustic input is not.
