"""Pick Arabic or English for one utterance. Pure Python, so it is tested without a GPU.

The model is asked to transcribe the same audio twice, once as Arabic and once as English. Forced
to the wrong language it writes little or nothing, so the fuller transcript is the better guess.
Ties go to Arabic, the main language of the customers. Code-switched speech (Egyptian Arabic with
English words) comes out in one script, so both readings are always returned to the caller.
"""

import re
from dataclasses import dataclass
from typing import Literal

TAG = re.compile(r"<[a-z]{2}-[A-Z]{2}>")
SPECIAL = ("<pad>", "<s>", "</s>", "<unk>")
Language = Literal["ar", "en"]


def clean(text: str) -> str:
    for token in SPECIAL:
        text = text.replace(token, "")
    return " ".join(TAG.sub("", text).split())


@dataclass(frozen=True)
class Readings:
    best: str
    language: Language
    arabic: str
    english: str


def choose(arabic: str, english: str) -> Readings:
    arabic, english = clean(arabic), clean(english)
    if len(english.split()) > len(arabic.split()):
        return Readings(english, "en", arabic, english)
    return Readings(arabic, "ar", arabic, english)
