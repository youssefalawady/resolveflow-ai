from resolveflow_asr.jais import readings


def test_arabic_with_english_words_is_arabic():
    heard = readings("عايز أرجّع الـ kettle  ORD-4417")
    assert (heard.language, heard.best) == ("ar", "عايز أرجع الـ kettle ORD-4417")
    assert heard.arabic == heard.best and heard.english == ""


def test_english_is_english():
    heard = readings("I want a refund")
    assert (heard.language, heard.english, heard.arabic) == ("en", "I want a refund", "")


def test_no_speech_is_empty():
    assert readings("").best == ""
