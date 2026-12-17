"""How replies are prepared for speech. Pure Python; num2words is needed only for numbers."""

import pytest

from resolveflow_asr.tts import runs, sentences

num2words = pytest.importorskip("num2words")


def test_an_arabic_reply_is_split_into_arabic_and_english_pieces() -> None:
    text = "فهمت أن الطلب رقم طلب أربعة: Electric kettle (pro) (العدد واحد) وصل تالفاً. هل هذا صحيح؟"
    assert runs(text, "ar") == [
        ("فهمت أن الطلب رقم طلب أربعة:", "ar"),
        ("Electric kettle (pro)", "en"),
        ("العدد واحد) وصل تالفاً. هل هذا صحيح؟", "ar"),
    ]


def test_english_replies_stay_whole() -> None:
    text = "We will refund EGP 50. Shall I go ahead?"
    assert runs(text, "en") == [(text, "en")]


def test_long_replies_are_cut_at_sentence_ends() -> None:
    text = "جملة أولى. " * 30
    assert all(len(chunk) < 200 for chunk in sentences(text))


def test_numbers_become_words() -> None:
    from resolveflow_asr.tts import clean

    assert clean("نرجّعلك 900 جنيه على Visa **** 4417", "ar") == (
        "نرجّعلك تسعمائة جنيه على Visa أربعة أربعة واحد سبعة"
    )
    assert clean("refund EGP 50 to Visa **** 4417", "en") == (
        "refund EGP fifty to Visa four four one seven"
    )


def test_case_references_are_not_read_out() -> None:
    from resolveflow_asr.tts import clean

    assert clean("سجّلنا شكوتك (رقم D82C7DAF). تقدر تختار", "ar") == "سجّلنا شكوتك. تقدر تختار"
    assert clean("Done. Complaint 1B56931C. Thank you.", "en") == "Done. Thank you."
