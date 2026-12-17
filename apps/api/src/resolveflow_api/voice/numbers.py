"""Turn spoken digit sequences into digits: "أربعة خمسة سبعة اتنين" -> "4572".

Speech recognition writes numbers as words. Only a run of two or more digit words is joined, so
ordinary speech such as "جالي واحد بس" (I got one) is left alone. Arabic-Indic digits become ASCII.
English "for" and "to" are not read as digits: they are far more often the words themselves.
"""

import re

ARABIC_DIGITS = {
    "صفر": "0",
    "زيرو": "0",
    "واحد": "1",
    "اتنين": "2",
    "اثنين": "2",
    "إتنين": "2",
    "إثنين": "2",
    "اثنان": "2",
    "تلاتة": "3",
    "تلاته": "3",
    "ثلاثة": "3",
    "ثلاثه": "3",
    "أربعة": "4",
    "اربعة": "4",
    "أربعه": "4",
    "اربعه": "4",
    "خمسة": "5",
    "خمسه": "5",
    "ستة": "6",
    "سته": "6",
    "سبعة": "7",
    "سبعه": "7",
    "تمانية": "8",
    "تمانيه": "8",
    "ثمانية": "8",
    "ثمانيه": "8",
    "تسعة": "9",
    "تسعه": "9",
}
ENGLISH_DIGITS = {
    "zero": "0",
    "oh": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
}
INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
WORD = re.compile(r"\w+|[^\w\s]+|\s+")


def digit_of(word: str) -> str | None:
    bare = word.removeprefix("و") if word.startswith("و") and word[1:] in ARABIC_DIGITS else word
    return ARABIC_DIGITS.get(bare) or ENGLISH_DIGITS.get(word.lower())


def spoken_digits_to_numbers(text: str) -> str:
    tokens = WORD.findall(text.translate(INDIC))
    out: list[str] = []
    run: list[str] = []  # digits of the current run
    pending: list[str] = []  # the original tokens of the run, kept in case it is too short

    def flush() -> None:
        if len(run) >= 2:
            out.append("".join(run))
        else:
            out.extend(pending)
        run.clear()
        pending.clear()

    for token in tokens:
        digit = digit_of(token)
        if digit is not None:
            run.append(digit)
            pending.append(token)
        elif token.isspace() and run:
            pending.append(token)
        else:
            trailing = []
            while pending and pending[-1].isspace():
                trailing.append(pending.pop())
            flush()
            out.extend(reversed(trailing))
            out.append(token)
    flush()
    return "".join(out)
