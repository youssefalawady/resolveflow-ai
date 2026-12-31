"""Jais-ASR (IFM/Jais-ASR, Apache 2.0): one model for Egyptian Arabic, Standard Arabic and English.

Unlike Nemotron it hears the language itself, so the audio is read once. With code switching on, it
writes English words inside an Arabic sentence in English letters. It needs about 12 GB of GPU
memory and mains power: on battery the GPU slows down and a reading takes about 6 s, not 0.8 s.

The model comes with its own Python code (trust_remote_code), so the revision is pinned.
"""

import os
import re
from functools import lru_cache
from typing import Any

import numpy as np

from resolveflow_asr.choose import Readings

MODEL = os.environ.get("ASR_MODEL", "IFM/Jais-ASR")
REVISION = "1323995fa189c479369a3929be0e95039eba5cba"  # the code in this revision was read
RATE = 16000
MAX_NEW_TOKENS = 1024
ARABIC = re.compile(r"[\u0600-\u06ff]")
MARKS = re.compile(r"[\u064b-\u0652\u0670]")  # short vowels, which it adds only sometimes


def readings(text: str) -> Readings:
    """One transcript in the service's reply shape: the language it is not in stays empty."""
    text = " ".join(MARKS.sub("", text).split())
    if text and not ARABIC.search(text):
        return Readings(text, "en", "", text)
    return Readings(text, "ar", text, "")


@lru_cache
def engine() -> tuple[Any, Any]:
    import torch
    from transformers import AutoModelForCausalLM, AutoProcessor

    pinned = {"revision": REVISION, "trust_remote_code": True}
    processor = AutoProcessor.from_pretrained(MODEL, **pinned)
    processor.tokenizer.padding_side = "left"
    model = AutoModelForCausalLM.from_pretrained(
        MODEL, device_map={"": 0}, dtype=torch.bfloat16, **pinned
    )
    return processor, model.eval()


def hear(audio: np.ndarray) -> Readings:
    import torch

    processor, model = engine()
    prompt = processor.apply_chat_template(
        [{"role": "user", "content": [{"type": "audio"}]}],
        tokenize=False,
        add_generation_prompt=True,
        code_switch=True,
    )
    inputs = processor(text=[prompt], audio=[audio], sampling_rate=[RATE], return_tensors="pt").to(
        model.device
    )
    with torch.inference_mode():
        out = model.generate(**inputs, do_sample=False, max_new_tokens=MAX_NEW_TOKENS)
    heard = processor.post_process_transcription(out, input_lengths=inputs["input_ids"].shape[1])
    return readings(heard[0].text)  # empty when the model heard no speech
