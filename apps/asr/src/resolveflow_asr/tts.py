"""HTTP service: POST text, get a WAV of it spoken (NVIDIA Magpie TTS Multilingual 357M).

Runs next to the GPU in its own environment (NeMo; see README.md), listens on 127.0.0.1 only and
stores nothing. The API calls it with the reply the customer should hear.

Replies mix scripts: an Arabic sentence can name an English product ("Electric kettle") and carry
numbers. Each run of Arabic or Latin text is spoken in its own language, and numbers become words
first (long ones such as card or order digits are read one digit at a time).
"""

import io
import os
import re
import threading
import time
from functools import lru_cache
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

MODEL = os.environ.get("TTS_MODEL", "nvidia/magpie_tts_multilingual_357m")
SPEAKERS = {"Aria": 0, "Jason": 1, "John": 2, "Leo": 3, "Sofia": 4}
RATE = 22050
MAX_CHARS = 600
Language = Literal["ar", "en"]

app = FastAPI(title="ResolveFlow TTS")
GPU = threading.Lock()  # one model on the GPU: one synthesis at a time


class Speak(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_CHARS)
    language: Language
    speaker: Literal["Aria", "Jason", "John", "Leo", "Sofia"] = "Sofia"


@lru_cache
def engine() -> Any:
    from nemo.collections.tts.models import MagpieTTSModel
    from nemo.collections.tts.parts.utils.tts_dataset_utils import LANGUAGE_TOKENIZER_MAP
    from omegaconf import open_dict

    model = MagpieTTSModel.from_pretrained(MODEL).to("cuda").eval()
    # The checkpoint has Arabic tokenizers but NeMo's language table has no "ar" entry yet.
    mapping = {key: list(value) for key, value in LANGUAGE_TOKENIZER_MAP.items()}
    with open_dict(model.cfg):
        model.cfg.language_to_tokenizer_mapping = {**mapping, "ar": ["arabic_MSA_chartokenizer"]}
    return model


ARABIC = re.compile(r"[؀-ۿ]")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
RUNS = re.compile(r"[A-Za-z][A-Za-z0-9'&()\- ]*[A-Za-z0-9)]|[A-Za-z]")


def number_words(match: re.Match[str], language: Language) -> str:
    from num2words import num2words

    raw = match.group(0)
    digits = raw.replace(",", "")
    if len(digits) >= 4 and "." not in digits and not raw.count(","):
        return " ".join(num2words(int(d), lang=language) for d in digits)  # 4417 -> four four ...
    return str(num2words(float(digits) if "." in digits else int(digits), lang=language))


REFERENCE = re.compile(
    r"\s*\((?:رقم|number) [0-9A-F]{8}\)|(?:رقم الشكوى|Complaint|Number|number) [0-9A-F]{8}\.?"
)


def clean(text: str, language: Language) -> str:
    text = REFERENCE.sub("", text)  # case references are shown on screen, not read out
    text = text.replace("*", " ").replace("ORD-", "order " if language == "en" else "طلب ")
    text = re.sub(r"\b(\d)\)", r"\1،" if language == "ar" else r"\1,", text)  # "1) refund"
    text = NUMBER.sub(lambda m: number_words(m, language), text)
    return " ".join(text.split())


def runs(text: str, language: Language) -> list[tuple[str, Language]]:
    """Split an Arabic reply into Arabic and English pieces; English replies stay whole."""
    if language == "en" or not ARABIC.search(text):
        return [(text, "en" if not ARABIC.search(text) else language)]
    pieces: list[tuple[str, Language]] = []
    last = 0
    for match in RUNS.finditer(text):
        before = text[last : match.start()].strip(" ()")
        if ARABIC.search(before):
            pieces.append((before, "ar"))
        pieces.append((match.group(0).strip(), "en"))
        last = match.end()
    rest = text[last:].strip(" ()")
    if ARABIC.search(rest):
        pieces.append((rest, "ar"))
    return [p for p in pieces if p[0]]


def sentences(text: str) -> list[str]:
    """Keep each call well under the model's ~20 s limit."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?؟])\s+", text) if p.strip()]
    chunks: list[str] = []
    for part in parts:
        if chunks and len(chunks[-1]) + len(part) < 160:
            chunks[-1] += " " + part
        else:
            chunks.append(part)
    return chunks or [text]


def synthesize(text: str, language: Language, speaker: str) -> bytes:
    import numpy as np
    import soundfile as sf
    import torch

    model = engine()
    pieces = []
    short_gap = np.zeros(int(RATE * 0.08), dtype=np.float32)
    gap = np.zeros(int(RATE * 0.2), dtype=np.float32)
    with GPU, torch.inference_mode():
        for sentence in sentences(clean(text, language)):
            for piece, lang in runs(sentence, language):
                audio, length = model.do_tts(
                    piece, language=lang, apply_TN=False, speaker_index=SPEAKERS[speaker]
                )
                pieces += [audio[0, : int(length[0])].float().cpu().numpy(), short_gap]
            pieces.append(gap)
    out = io.BytesIO()
    sf.write(out, np.concatenate(pieces), RATE, format="WAV", subtype="PCM_16")
    return out.getvalue()


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "model": MODEL}


@app.post("/speak")
def speak(body: Speak) -> Response:
    started = time.perf_counter()
    try:
        wav = synthesize(body.text, body.language, body.speaker)
    except Exception as error:  # noqa: BLE001 - report a failed synthesis without the text
        raise HTTPException(status_code=500, detail=type(error).__name__) from error
    ms = round((time.perf_counter() - started) * 1000)
    return Response(wav, media_type="audio/wav", headers={"X-Synthesis-Ms": str(ms)})


def main() -> None:
    import uvicorn

    synthesize("جاهز.", "ar", "Sofia")  # load and warm up before taking requests
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("TTS_PORT", "8767")))


if __name__ == "__main__":
    main()
