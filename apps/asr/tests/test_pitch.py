import numpy as np
import pytest

from resolveflow_asr.pitch import pitch, voice_of

RATE = 16000


def voice(hertz: float, seconds: float = 1.0) -> np.ndarray:
    """A buzz with falling harmonics, a little like a vowel, with a little noise."""
    time = np.arange(int(RATE * seconds)) / RATE
    tone = sum(np.sin(2 * np.pi * hertz * n * time) / n for n in range(1, 8))
    noise = np.random.default_rng(0).normal(0, 0.02, len(time))
    return (0.1 * (tone + noise)).astype(np.float32)


@pytest.mark.parametrize("hertz", [90, 120, 165, 210, 260])
def test_pitch_is_found_and_not_an_octave_off(hertz: float) -> None:
    found = pitch(voice(hertz), RATE)
    assert found is not None and abs(found - hertz) < 5


def test_a_low_voice_on_a_phone_line_is_never_taken_for_a_high_one() -> None:
    time = np.arange(RATE) / RATE
    # 117 Hz with everything under 300 Hz cut off and the even harmonics strongest.
    strength = {3: 0.2, 4: 1.0, 5: 0.15, 6: 0.8, 7: 0.1}
    cut = sum(a * np.sin(2 * np.pi * 117 * n * time) for n, a in strength.items())
    assert voice_of(pitch((0.1 * cut).astype(np.float32), RATE)) != "female"


def test_low_and_high_voices_are_told_apart_and_the_middle_is_unsure() -> None:
    assert voice_of(110) == "male"
    assert voice_of(215) == "female"
    assert voice_of(165) is None and voice_of(None) is None


def test_silence_noise_and_very_short_sounds_give_no_answer() -> None:
    noise = np.random.default_rng(1).normal(0, 0.1, RATE).astype(np.float32)
    assert pitch(np.zeros(RATE, dtype=np.float32), RATE) is None
    assert pitch(noise, RATE) is None
    assert pitch(voice(120, 0.2), RATE) is None
    assert pitch(voice(120, 0.01), RATE) is None
