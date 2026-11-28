# Voice benchmark

Measured on this machine (Linux, 4 vCPU, 15 GB RAM, CPU only) with
`jarvis bench`. Every number comes from audio that was actually synthesised here;
nothing is copied from a model card or a leaderboard.

Two engines are installed and measured. Four more are registered with their
declared capabilities and are reported as skipped, because their checkpoints are
not installed on this machine.

## How to reproduce

```bash
cd backend
pip install piper-tts
python -m piper.download_voices ar_JO-kareem-medium en_GB-alan-medium en_US-lessac-medium
python -m jarvis.cli bench --engines piper --out bench-out
```

Chatterbox needs its own virtualenv because it pins a different torch build:

```bash
python -m venv /path/to/tts-venv
/path/to/tts-venv/bin/pip install chatterbox-tts==0.1.7 torch --index-url https://download.pytorch.org/whl/cpu
JARVIS_CHATTERBOX_PYTHON=/path/to/tts-venv/bin/python \
  python -m jarvis.cli bench --engines chatterbox --out bench-out-chatterbox
```

The nine sentences are the same for every engine: three Arabic, three British
English, three American English, chosen to stress what TTS usually breaks
(names, numbers, punctuation, a question, a long clause).

## Results

| Engine | Samples | OK | Languages | Median latency | Median RTF |
|---|---|---|---|---|---|
| piper | 9 | 9 | ar, en-GB, en-US | 0.845 s | 0.18 |
| chatterbox | 9 | 9 | ar, en-GB, en-US | 48.706 s | 11.28 |

RTF is synthesis time divided by audio length. Below 1 is faster than real time;
chatterbox's 11.28 means about eleven seconds of CPU work per second of speech,
so on this machine it is an offline engine, not a conversational one.

Per-sample audio checks confirm real speech, not silence:

| Engine | Sample | Duration | Rate | RMS | Voiced |
|---|---|---|---|---|---|
| piper | ar, sentence 1 | 10.27 s | 22050 Hz | 4133 | 67% |
| piper | ar, sentence 2 | 10.89 s | 22050 Hz | 5257 | 74% |
| piper | ar, sentence 3 | 7.81 s | 22050 Hz | 4694 | 71% |
| piper | en-GB, sentence 1 | 5.58 s | 22050 Hz | 5134 | 67% |
| piper | en-US, sentence 1 | 3.40 s | 22050 Hz | 5100 | 68% |
| chatterbox | ar, sentence 1 | 6.00 s | 24000 Hz | 4164 | 81% |
| chatterbox | ar, sentence 2 | 6.20 s | 24000 Hz | 4891 | 78% |
| chatterbox | en-GB, sentence 1 | 3.64 s | 24000 Hz | 3863 | 69% |

Full per-sample JSON: `docs/jarvis/samples/bench-chatterbox-9samples.json` and
`bench-piper-9samples.json`.

## What each engine can actually do

### Piper

Verified working for Arabic, British and American English, fast enough for
streaming.

Reported by the adapter on every request:

- No emotional conditioning. "Warm" is carried by wording, pauses and pace
  only; the timbre does not change.
- No pitch control; pitch guidance is ignored.
- No laughter or nonverbal vocalisations.

### Chatterbox

Verified working for the same nine sentences. It exposes real controls, and they
are wired to the emotion taxonomy:

| Instruction field | Chatterbox parameter | Verified behaviour |
|---|---|---|
| emotional intensity | `exaggeration` (0.35-0.75) | audible difference between 0.35 and 0.75 |
| prosody guidance | `cfg_weight` | subtle pacing change |
| — | `temperature` | variation between takes |
| language | `language_id` | `ar` selects Arabic |

Measured limits:

- **Speed.** 48.7 s median, RTF 11.3 on 4 vCPU. Unusable for live conversation
  on this hardware; fine for pre-rendered replies.
- **Accent.** Chatterbox takes its accent from a reference clip. Without one,
  en-GB and en-US share the same base voice, so the two English profiles are not
  yet audibly British vs American. A reference clip per profile is the fix and
  is not done.
- **Degeneration at high intensity.** The excited British sample at
  exaggeration 0.9 was transcribed back as gibberish by Whisper
  (`chatterbox-en-GB-excited-e09-degenerate.wav` is kept as evidence). The
  adapter caps exaggeration at 0.75 as a result.
- **No speed or pitch knobs.** Those instruction fields are ignored, and the
  adapter reports them as ignored.
- **No laughter or nonverbal vocalisations.** The adapter reports
  "chatterbox does not render laughter or nonverbal vocalisations" on any request
  that carries them.

## Round-trip check with a speech recogniser

Synthesised audio was transcribed with `faster-whisper` (small, int8) and
compared with the input sentence. This is a cheap intelligibility smoke test,
not a naturalness score.

| Sample | Transcribed? |
|---|---|
| chatterbox ar warm | yes, the Arabic matches the input |
| chatterbox ar reassuring | yes |
| chatterbox en-GB warm | yes |
| chatterbox en-GB excited @ 0.9 | **no**, degenerate output |

## Free public APIs

`jarvis providers --validate <name>` was run from this machine:

| API | Status | Latency | Notes |
|---|---|---|---|
| open-meteo | 200 | 0.29 s | weather, no key |
| frankfurter | 200 | 0.21 s | ECB exchange rates |
| wikipedia | 200 | 0.11 s | REST summary |
| hackernews | 200 | 0.20 s | Algolia search |
| arxiv | 200 | 0.08 s | first attempt timed out at 15 s, succeeded on retry; XML body |
| github | 200 | 0.67 s | anonymous rate limit applies without a token |

## Engines registered but not installed

VoxCPM, sherpa-onnx, OpenVoice and Coqui are listed with their declared
capabilities and cost. None is installed here, so none is scored. Coqui XTTS is
non-commercial, which makes it unusable for a shipped product without a licence.

## Not measured here

Naturalness, emotional authenticity, pronunciation across dialects and speaker
consistency need human listeners. This harness deliberately does not invent
scores for them. Use the WAV files in `docs/jarvis/samples/` for a listening pass
and record the results before making any claim.

## Human listening

Not performed. The repository has real audio, real latency numbers and
recogniser round-trips, but no human preference scores. Say so when asked.
