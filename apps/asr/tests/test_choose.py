from resolveflow_asr.choose import choose, clean


def test_english_speech_forced_to_arabic_is_shorter_so_english_wins() -> None:
    readings = choose(
        "موي بتوث سريف بروكن انتزن.",
        "Moi Bluetooth Spiker arrived broken and it does not turn on.",
    )
    assert readings.language == "en" and readings.best.startswith("Moi Bluetooth")


def test_arabic_speech_forced_to_english_is_empty_so_arabic_wins() -> None:
    readings = choose("عايز أرجع الفلوس لو سمحت.", "")
    assert readings.language == "ar" and readings.best == "عايز أرجع الفلوس لو سمحت."


def test_a_tie_goes_to_arabic_and_both_readings_are_kept() -> None:
    readings = choose("ديلفري تأخر تو ويكس", "Delivery tacker two weeks")
    assert readings.language == "ar"
    assert readings.english == "Delivery tacker two weeks"


def test_language_tags_and_special_tokens_are_removed() -> None:
    assert clean("<s> hello   world. <en-US></s>") == "hello world."
