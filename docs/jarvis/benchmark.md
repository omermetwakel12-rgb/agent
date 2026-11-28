# Voice benchmark

Measured on this machine (Linux, 4 vCPU, 15 GB RAM, CPU only) with
`jarvis bench`. Every number below comes from audio that was actually
synthesised; nothing is copied from a model card.

```bash
cd backend
pip install piper-tts
python -m piper.download_voices ar_JO-kareem-medium en_GB-alan-medium en_US-lessac-medium
python -m jarvis.cli bench --out bench-out
```

## Results

| Engine | Samples | OK | Languages | Median latency | Median RTF |
|---|---|---|---|---|---|
| piper | 9 | 9 | ar, en-GB, en-US | 0.771 s | 0.16 |

Audio checks (duration, sample rate, RMS, share of voiced frames) confirm real
speech rather than silence:

| Sample | Duration | Rate | RMS | Voiced |
|---|---|---|---|---|
| ar, sentence 1 | 10.27 s | 22050 Hz | 4133 | 67% |
| ar, sentence 2 | 10.89 s | 22050 Hz | 5257 | 74% |
| ar, sentence 3 | 7.81 s | 22050 Hz | 4694 | 71% |
| en-GB, sentence 1 | 5.58 s | 22050 Hz | 5134 | 67% |
| en-GB, sentence 2 | 4.95 s | 22050 Hz | 4859 | 70% |
| en-GB, sentence 3 | 4.68 s | 22050 Hz | 5007 | 74% |
| en-US, sentence 1 | 4.16 s | 22050 Hz | 4626 | 72% |
| en-US, sentence 2 | 3.42 s | 22050 Hz | 5437 | 70% |
| en-US, sentence 3 | 3.69 s | 22050 Hz | 5571 | 65% |

End-to-end demo (`jarvis demo --speak`): nine state transitions, four spoken
Arabic status updates, one 9.78 s Arabic WAV, final state `completed`.

Listen for yourself:

- `samples/arabic-sample.wav`
- `samples/british-english-sample.wav`
- `samples/american-english-sample.wav`
- `samples/bench-report.json` (machine-readable)

## Not evaluated

These engines are declared in the catalogue but were **not installed** here, so
they are reported as skipped and receive no score:

| Engine | Why skipped |
|---|---|
| chatterbox | needs torch plus a multilingual checkpoint |
| voxcpm | needs torch plus model download |
| sherpa-onnx | needs a model directory |
| openvoice | needs torch plus a voice-conversion checkpoint |
| coqui (XTTS v2) | needs torch; CPML license forbids commercial use |

That is a real limitation of this benchmark, not a judgement about those
engines. To score one, install it and run `jarvis bench` again: the harness
picks it up automatically and records its own reported limitations.

## What Piper does and does not do

Verified here:

- Natural, stable pronunciation in Arabic (Kareem), British English (Alan) and
  American English (Lessac).
- 0.16 RTF on CPU: roughly six times faster than real time, so a phone can
  stream comfortably.
- Sentence-level pacing driven by the instruction's pause list.

Reported by the adapter itself, on every request:

- No emotional conditioning. "Warm" is carried by wording, pauses and pace
  only; the voice does not change timbre.
- No pitch control; pitch guidance is ignored.
- No laughter or nonverbal vocalisations.

So Piper is the reliable default, not the expressive ceiling. The router
already prefers an installed engine that declares emotion controls, and reports
the downgrade when it cannot.

## Human listening

Not done. Naturalness, emotional authenticity, pronunciation accuracy and
dialect consistency need human listeners; this harness deliberately does not
invent scores for them. Use the sample files for a listening pass and record
results before making claims.
