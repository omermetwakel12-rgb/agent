"""Chatterbox synthesis worker.

Run inside an interpreter that has `chatterbox-tts` installed:

    python chatterbox_synth.py --server

The worker holds the model in memory and answers one JSON request per line on
stdin, one JSON response per line on stdout:

    {"id": 1, "text": "...", "language": "ar", "exaggeration": 0.5,
     "cfg_weight": 0.5, "temperature": 0.7, "out": "/tmp/out.wav"}
    {"id": 1, "ok": true, "sample_rate": 24000, "duration_s": 3.2, "gen_s": 41.0}

Keeping the model loaded matters: on CPU the checkpoint takes tens of seconds to
load and minutes to generate, so a per-call process would be unusable.

Audio is written with soundfile, not torchaudio: newer torchaudio needs
TorchCodec for saving, which this environment does not have.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
import wave
from pathlib import Path


# The model and its dependencies print progress bars and warnings. Keep the
# protocol channel clean: responses go to the original stdout, everything else
# is redirected to stderr.
_PROTOCOL = os.fdopen(os.dup(1), "w", buffering=1)
sys.stdout = sys.stderr


def load(device: str):
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    started = time.perf_counter()
    model = ChatterboxMultilingualTTS.from_pretrained(device=device)
    return model, time.perf_counter() - started


def synthesize(model, req: dict) -> dict:
    import soundfile as sf

    out = Path(req["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    wav = model.generate(
        req["text"],
        language_id=req.get("language", "en"),
        exaggeration=float(req.get("exaggeration", 0.5)),
        cfg_weight=float(req.get("cfg_weight", 0.5)),
        temperature=float(req.get("temperature", 0.7)),
    )
    gen_s = time.perf_counter() - started
    sf.write(str(out), wav.squeeze(0).cpu().numpy(), model.sr)
    with wave.open(str(out), "rb") as w:
        duration = w.getnframes() / float(w.getframerate() or 1)
    return {
        "ok": True,
        "sample_rate": model.sr,
        "duration_s": round(duration, 3),
        "gen_s": round(gen_s, 3),
    }


def serve(model, load_s: float) -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            print(json.dumps({"ok": False, "error": "bad json"}), file=_PROTOCOL, flush=True)
            continue
        if req.get("op") == "ping":
            print(json.dumps({"ok": True, "load_s": round(load_s, 3)}), file=_PROTOCOL, flush=True)
            continue
        try:
            result = synthesize(model, req)
        except Exception as exc:  # surfaced to the adapter, never swallowed
            traceback.print_exc(file=sys.stderr)
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
        result["id"] = req.get("id")
        print(json.dumps(result), file=_PROTOCOL, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", action="store_true")
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()

    model, load_s = load(args.device)
    if args.server:
        serve(model, load_s)
        return 0
    req = json.loads(sys.stdin.read() or "{}")
    print(json.dumps(synthesize(model, req)), file=_PROTOCOL)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
