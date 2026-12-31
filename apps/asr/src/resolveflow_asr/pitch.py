"""Does a voice sound male or female? Used only to pick Arabic word forms ("تحب" or "تحبي").

It measures pitch (how high the voice is) with numpy: no model, no GPU, nothing stored. Adult men
usually speak around 85-155 Hz and women around 165-255 Hz. The ranges meet in the middle, so a
voice there, or too little clear speech, gives None and the assistant stays neutral. Pitch is a
guess about a voice, not a fact about a person: it must never decide who somebody is.
"""

from typing import Literal

import numpy as np

Voice = Literal["male", "female"]

MALE_BELOW = 150.0
FEMALE_ABOVE = 180.0
LOWEST, HIGHEST = 65.0, 400.0  # Hz, the pitch of speech
FRAME_SECONDS, HOP_SECONDS = 0.048, 0.016
CLEAR = 0.6  # how strongly a frame must repeat itself to count as a voiced sound
MIN_VOICED_SECONDS = 0.4
AGREE_WITHIN = 0.25  # two ways of measuring one voice may differ by this much


def pitch(audio: np.ndarray, rate: int) -> float | None:
    """The median pitch in Hz, or None when there is too little clear speech or no sure answer.

    A phone line cuts the lowest sounds, and a man's voice can then seem an octave higher. Evening
    out the harmonics brings the true pitch back, so an answer needs both measurements to agree.
    """
    plain = _measure(audio, rate, 1.0)
    if plain is None:
        return None
    even = _measure(audio, rate, 0.5)
    if even is None:  # nothing to compare with: only a low pitch cannot be an octave too high
        return plain if plain < MALE_BELOW else None
    return plain if abs(plain - even) <= AGREE_WITHIN * min(plain, even) else None


def _measure(audio: np.ndarray, rate: int, evenness: float) -> float | None:
    """The median pitch, with each frame's power spectrum raised to ``evenness`` first."""
    size, hop = int(rate * FRAME_SECONDS), int(rate * HOP_SECONDS)
    if len(audio) < size:
        return None
    frames = np.lib.stride_tricks.sliding_window_view(audio, size)[::hop].astype(np.float64)
    frames = frames - frames.mean(axis=1, keepdims=True)
    level = np.sqrt((frames**2).mean(axis=1))
    loud = level > max(0.15 * float(np.percentile(level, 95)), 1e-3)
    frames = frames[loud]
    if not len(frames):
        return None

    # Autocorrelation through the FFT, corrected for the window, as a fraction of its peak at 0.
    window = np.hanning(size)
    length = 2 ** int(np.ceil(np.log2(2 * size)))
    power = np.abs(np.fft.rfft(frames * window, length)) ** 2
    # Speech pitch lives low: drop what is above 900 Hz, and mains hum below 60 Hz.
    hertz = np.fft.rfftfreq(length, 1 / rate)
    power[:, (hertz > 900) | (hertz < 60)] = 0
    power = power**evenness
    repeat = np.fft.irfft(power, length)[:, :size]
    shape = np.fft.irfft(np.abs(np.fft.rfft(window, length)) ** 2, length)[:size]
    first, last = int(rate / HIGHEST), int(rate / LOWEST)
    scores = (repeat / repeat[:, :1])[:, first : last + 1] / (shape / shape[0])[first : last + 1]

    found = []
    for score in scores:
        best = float(score.max())
        if best < CLEAR:
            continue
        # A sound also repeats at twice its period; take the first peak that is nearly as good.
        peaks = np.flatnonzero((score[1:-1] >= score[:-2]) & (score[1:-1] >= score[2:])) + 1
        good = peaks[score[peaks] >= 0.9 * best]
        if len(good):
            found.append(rate / (first + int(good[0])))
    if len(found) * HOP_SECONDS < MIN_VOICED_SECONDS:
        return None
    return float(np.median(found))


def voice_of(hertz: float | None) -> Voice | None:
    if hertz is None:
        return None
    if hertz < MALE_BELOW:
        return "male"
    return "female" if hertz > FEMALE_ABOVE else None
