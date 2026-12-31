"""Cut a call's audio into the things the caller says (same rules as the web call, call.ts)."""

import numpy as np

SILENCE_TO_END_S = 0.9
# After this much silence the words so far are already sent for recognition (as call.ts does).
SILENCE_TO_RECOGNISE_S = 0.3
MIN_SPEECH_S = 0.4
MAX_SPEECH_S = 25.0
PRE_ROLL_FRAMES = 6
LOUD_FRAMES_TO_START = 3
MIN_THRESHOLD = 0.015
# To stop the assistant mid-sentence it takes more than a click or a breath.
INTERRUPT_S = 0.3
INTERRUPT_THRESHOLD = 0.03
KEEP_S = 1.0  # the start of what they said, kept for recognition


class Utterances:
    """Feed frames; get one utterance back each time the caller stops talking."""

    def __init__(self, rate: int) -> None:
        self.rate = rate
        self.floor = 0.005
        self.recent: list[np.ndarray] = []
        self.spoken: list[np.ndarray] = []
        self.loud = 0
        self.quiet_s = 0.0

    def pausing(self) -> bool:
        """They may have finished: enough was said, and it has been quiet for a moment."""
        length_s = sum(map(len, self.spoken)) / self.rate
        return self.quiet_s >= SILENCE_TO_RECOGNISE_S and length_s - self.quiet_s >= MIN_SPEECH_S

    def feed(self, frame: np.ndarray) -> np.ndarray | None:
        rms = float(np.sqrt(np.mean(np.square(frame)))) if len(frame) else 0.0
        threshold = max(MIN_THRESHOLD, self.floor * 3)
        if not self.spoken:
            self.floor = self.floor * 0.95 + min(rms, 0.05) * 0.05
            self.recent = [*self.recent[-(PRE_ROLL_FRAMES - 1) :], frame]
            self.loud = self.loud + 1 if rms > threshold else 0
            if self.loud >= LOUD_FRAMES_TO_START:
                self.spoken, self.recent, self.quiet_s = self.recent, [], 0.0
            return None
        self.spoken.append(frame)
        self.quiet_s = 0.0 if rms > threshold * 0.7 else self.quiet_s + len(frame) / self.rate
        length_s = sum(map(len, self.spoken)) / self.rate
        if self.quiet_s < SILENCE_TO_END_S and length_s < MAX_SPEECH_S:
            return None
        said = np.concatenate(self.spoken)
        self.spoken, self.loud = [], 0
        return said if length_s - self.quiet_s >= MIN_SPEECH_S else None


class Interruption:
    """Feed what the caller sends while the assistant talks; True once they are talking too."""

    def __init__(self, rate: int) -> None:
        self.rate = rate
        self.floor = 0.005
        self.start()

    def start(self) -> None:
        self.recent: list[np.ndarray] = []
        self.loud_s = 0.0
        self.found = False

    def feed(self, frame: np.ndarray) -> bool:
        seconds = len(frame) / self.rate
        rms = float(np.sqrt(np.mean(np.square(frame)))) if len(frame) else 0.0
        if rms > max(INTERRUPT_THRESHOLD, self.floor * 4):
            self.loud_s += seconds
        else:
            self.loud_s = max(0.0, self.loud_s - seconds)
            self.floor = self.floor * 0.95 + min(rms, 0.05) * 0.05
        self.recent = [*self.recent[-int(KEEP_S / seconds) :], frame] if seconds else self.recent
        self.found = self.found or self.loud_s >= INTERRUPT_S
        return self.found

    def heard(self) -> list[np.ndarray]:
        """What belongs to their next words: all of it, or a short start when nothing was found."""
        return self.recent if self.found else self.recent[-3:]
