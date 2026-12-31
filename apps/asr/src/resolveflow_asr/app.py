"""HTTP service: POST a WAV file, get the text back.

ASR_ENGINE picks the model: "nemotron" (default, small) or "jais" (about half the errors on
Egyptian speech, 12 GB of GPU memory). Both give the same reply.

Runs next to the GPU (in WSL on the team's laptop) and listens on 127.0.0.1 only. The API calls it;
browsers never do. Audio is not stored.
"""

import io
import os
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import soxr
from fastapi import FastAPI, HTTPException, Request

from resolveflow_asr import jais
from resolveflow_asr.choose import Readings, choose
from resolveflow_asr.pitch import Voice, pitch, voice_of

ENGINE = os.environ.get("ASR_ENGINE", "nemotron")
if ENGINE not in {"nemotron", "jais"}:
    raise SystemExit(f"ASR_ENGINE must be nemotron or jais, not {ENGINE!r}")
NEMOTRON = os.environ.get("ASR_MODEL", "nvidia/nemotron-3.5-asr-streaming-0.6b")
MODEL = jais.MODEL if ENGINE == "jais" else NEMOTRON
RATE = 16000  # both models listen at 16 kHz
MAX_SECONDS = 60
MAX_BYTES = 12 * 1024 * 1024
PAD_SECONDS = 0.4
# A folder with the voice model (see voice_model.py). Unset: the voice is judged by pitch alone.
VOICE_MODEL = os.environ.get("VOICE_MODEL")

app = FastAPI(title="ResolveFlow ASR")


@lru_cache
def nemotron() -> tuple[Any, Any]:
    import torch
    from transformers import AutoModelForRNNT, AutoProcessor

    processor = AutoProcessor.from_pretrained(MODEL)
    model = AutoModelForRNNT.from_pretrained(MODEL, dtype=torch.bfloat16).to("cuda").eval()
    return processor, model


def transcribe(audio: np.ndarray, language: str) -> str:
    import torch

    processor, model = nemotron()
    inputs = processor(audio, sampling_rate=RATE, language=language, return_tensors="pt")
    inputs = inputs.to("cuda", torch.bfloat16)
    with torch.inference_mode():
        out = model.generate(**inputs, max_new_tokens=1024)
    ids = getattr(out, "sequences", out)
    return str(processor.batch_decode(ids, skip_special_tokens=True)[0])


def hear(audio: np.ndarray) -> Readings:
    if ENGINE == "jais":
        return jais.hear(audio)
    # Short answers ("yes", "صح") clipped at the edges are often not heard; add a little silence.
    pad = np.zeros(int(RATE * PAD_SECONDS), dtype=np.float32)
    audio = np.concatenate([pad, audio, pad])
    return choose(transcribe(audio, "ar-AR"), transcribe(audio, "en-US"))


@lru_cache
def voice_model() -> Any:
    from resolveflow_asr.voice_model import VoiceModel

    return VoiceModel(Path(VOICE_MODEL or ""))


def voice(audio: np.ndarray) -> Voice | None:
    """ "male", "female" or None (unsure)."""
    return voice_model().voice(audio) if VOICE_MODEL else voice_of(pitch(audio, RATE))


def decode_wav(body: bytes) -> np.ndarray:
    try:
        audio, source_rate = sf.read(io.BytesIO(body), dtype="float32", always_2d=True)
    except Exception as error:
        raise HTTPException(status_code=415, detail="Send a WAV file.") from error
    mono = audio.mean(axis=1)
    if len(mono) / source_rate > MAX_SECONDS:
        raise HTTPException(status_code=413, detail=f"Audio longer than {MAX_SECONDS} s.")
    audio = soxr.resample(mono, source_rate, RATE) if source_rate != RATE else mono
    return audio.astype(np.float32)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "model": MODEL}


@app.post("/transcribe")
async def transcribe_route(request: Request) -> dict[str, Any]:
    body = await request.body()
    if not body or len(body) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="Audio missing or too large.")
    audio = decode_wav(body)
    started = time.perf_counter()
    readings = hear(audio)
    return {
        "best": readings.best,
        "language": readings.language,
        "arabic": readings.arabic,
        "english": readings.english,
        "voice": voice(audio),
        "seconds": round(len(audio) / RATE, 2),
        "ms": round((time.perf_counter() - started) * 1000),
        "model": MODEL,
    }


def main() -> None:
    import uvicorn

    hear(np.zeros(RATE, dtype=np.float32))  # load and warm up before taking requests
    voice(np.zeros(RATE, dtype=np.float32))
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("ASR_PORT", "8766")))


if __name__ == "__main__":
    main()
