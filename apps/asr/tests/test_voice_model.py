import numpy as np
import pytest

pytest.importorskip("torch")
pytest.importorskip("safetensors")

from resolveflow_asr import voice_model
from resolveflow_asr.voice_model import VoiceModel, mel_filters, speech

RATE = 16000


def tone(seconds: float) -> np.ndarray:
    return (0.2 * np.sin(np.arange(int(RATE * seconds)) * 0.08)).astype(np.float32)


def test_pauses_are_cut_and_too_little_speech_is_no_speech() -> None:
    quiet = np.zeros(RATE, dtype=np.float32)
    kept = speech(np.concatenate([quiet, tone(1.0), quiet]))
    assert 1.0 <= len(kept) / RATE < 1.2
    assert not len(speech(np.concatenate([quiet, tone(0.2), quiet])))
    assert not len(speech(quiet)) and not len(speech(quiet[:10]))


def test_each_band_covers_the_range_of_speech() -> None:
    filters = mel_filters()
    assert filters.shape == (80, 257) and filters.min() == 0 and filters.max() <= 1


def test_only_a_sure_answer_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    model = object.__new__(VoiceModel)
    for female, expected in ((0.95, "female"), (0.05, "male"), (0.5, None), (None, None)):
        monkeypatch.setattr(voice_model.VoiceModel, "female", lambda *_, value=female: value)
        assert model.voice(tone(1.0)) == expected
