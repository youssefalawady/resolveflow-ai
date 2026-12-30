"""HTTP service: POST a WAV file, get both readings back.

Runs next to the GPU (in WSL on the team's laptop) and listens on 127.0.0.1 only. The API calls it;
browsers never do. Audio is not stored.
"""

import io
import os
import time
from functools import lru_cache
from typing import Any

import numpy as np
import soundfile as sf
import soxr
from fastapi import FastAPI, HTTPException, Request

from resolveflow_asr.choose import choose
from resolveflow_asr.pitch import pitch, voice_of

MODEL = os.environ.get("ASR_MODEL", "nvidia/nemotron-3.5-asr-streaming-0.6b")
MAX_SECONDS = 60
MAX_BYTES = 12 * 1024 * 1024
PAD_SECONDS = 0.4

app = FastAPI(title="ResolveFlow ASR")


@lru_cache
def engine() -> tuple[Any, Any, int]:
    import torch
    from transformers import AutoModelForRNNT, AutoProcessor

    processor = AutoProcessor.from_pretrained(MODEL)
    model = AutoModelForRNNT.from_pretrained(MODEL, dtype=torch.bfloat16).to("cuda").eval()
    return processor, model, int(processor.feature_extractor.sampling_rate)


def transcribe(audio: np.ndarray, language: str) -> str:
    import torch

    processor, model, rate = engine()
    inputs = processor(audio, sampling_rate=rate, language=language, return_tensors="pt")
    inputs = inputs.to("cuda", torch.bfloat16)
    with torch.inference_mode():
        out = model.generate(**inputs, max_new_tokens=1024)
    ids = getattr(out, "sequences", out)
    return str(processor.batch_decode(ids, skip_special_tokens=True)[0])


def decode_wav(body: bytes) -> np.ndarray:
    try:
        audio, source_rate = sf.read(io.BytesIO(body), dtype="float32", always_2d=True)
    except Exception as error:
        raise HTTPException(status_code=415, detail="Send a WAV file.") from error
    mono = audio.mean(axis=1)
    if len(mono) / source_rate > MAX_SECONDS:
        raise HTTPException(status_code=413, detail=f"Audio longer than {MAX_SECONDS} s.")
    rate = engine()[2]
    audio = soxr.resample(mono, source_rate, rate) if source_rate != rate else mono
    # Short answers ("yes", "صح") clipped at the edges are often not heard; add a little silence.
    pad = np.zeros(int(rate * PAD_SECONDS), dtype=np.float32)
    return np.concatenate([pad, audio.astype(np.float32), pad])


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
    readings = choose(transcribe(audio, "ar-AR"), transcribe(audio, "en-US"))
    return {
        "best": readings.best,
        "language": readings.language,
        "arabic": readings.arabic,
        "english": readings.english,
        "voice": voice_of(pitch(audio, engine()[2])),  # "male", "female" or None (unsure)
        "seconds": round(len(audio) / engine()[2], 2),
        "ms": round((time.perf_counter() - started) * 1000),
        "model": MODEL,
    }


def main() -> None:
    import uvicorn

    engine()  # load and warm up before taking requests
    transcribe(np.zeros(engine()[2], dtype=np.float32), "ar-AR")
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("ASR_PORT", "8766")))


if __name__ == "__main__":
    main()
