"""The paired mobile: its audio through Windows, its buttons through adb (or by hand)."""

import re
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, Protocol

import numpy as np

EGYPT_MOBILE = re.compile(r"(?:\+20|0020|0)(1[0125]\d{8})")
IDLE, RINGING, IN_CALL = 0, 1, 2
RATE = 16000
FRAME = 1024


def egyptian_mobile(raw: str) -> str:
    """+20 form of an Egyptian mobile number. Anything else is refused: no other calls are made."""
    found = EGYPT_MOBILE.fullmatch(re.sub(r"[\s()-]", "", raw))
    if not found:
        raise ValueError("Give an Egyptian mobile number, for example 010 1234 5678.")
    return f"+20{found.group(1)}"


class Buttons(Protocol):
    def state(self) -> int: ...
    def answer(self) -> None: ...
    def dial(self, number: str) -> None: ...
    def hang_up(self) -> None: ...


class Adb:
    """An Android phone with USB debugging on: calls are answered and dialled for you."""

    def __init__(self, path: str = "adb") -> None:
        self.path = path

    @staticmethod
    def found() -> str | None:
        return shutil.which("adb")

    def shell(self, *command: str) -> str:
        done = subprocess.run(
            [self.path, "shell", *command], capture_output=True, text=True, timeout=10, check=True
        )
        return done.stdout

    def state(self) -> int:
        # One line per SIM: whichever is busy counts.
        states = re.findall(r"mCallState=(\d)", self.shell("dumpsys", "telephony.registry"))
        return IN_CALL if "2" in states else RINGING if "1" in states else IDLE

    def answer(self) -> None:
        self.shell("input", "keyevent", "KEYCODE_CALL")

    def dial(self, number: str) -> None:
        number = egyptian_mobile(number)  # also keeps anything else out of the phone's shell
        self.shell("am", "start", "-a", "android.intent.action.CALL", "-d", f"tel:{number}")

    def hang_up(self) -> None:
        self.shell("input", "keyevent", "KEYCODE_ENDCALL")


class ByHand:
    """Any phone, iPhone included: a person presses the buttons in Phone Link."""

    def __init__(self) -> None:
        self.talking = False

    def state(self) -> int:
        return IN_CALL if self.talking else IDLE

    def answer(self) -> None:
        input("When the phone rings, answer it in Phone Link, then press Enter here... ")
        self.talking = True

    def dial(self, number: str) -> None:
        input(f"Dial {number} in Phone Link; when they answer, press Enter here... ")
        self.talking = True

    def hang_up(self) -> None:
        if self.talking:
            print("The call is finished: hang up in Phone Link.")
        self.talking = False


class MobileLine:
    """Phone Link plays the caller on the default speaker and takes its microphone from the
    virtual cable. Replies go only into the cable, so the assistant does not hear itself."""

    rate = RATE

    def __init__(self, buttons: Buttons, cable: str = "CABLE Input") -> None:
        import soundcard

        self.buttons = buttons
        speaker = soundcard.default_speaker()
        cables = [s for s in soundcard.all_speakers() if cable.lower() in s.name.lower()]
        if not cables:
            raise RuntimeError(
                f'No audio device named "{cable}". Install VB-CABLE (see README.md).'
            )
        self.cable: Any = cables[0]
        if speaker.id == self.cable.id:
            raise RuntimeError("Make your normal speakers the default output, not the cable.")
        self.caller: Any = soundcard.get_microphone(speaker.id, include_loopback=True)

    @contextmanager
    def listen(self) -> Iterator[Iterator[np.ndarray]]:
        with self.caller.recorder(samplerate=RATE, channels=1) as recorder:

            def frames() -> Iterator[np.ndarray]:
                checked = time.monotonic()
                while True:
                    yield recorder.record(numframes=FRAME)[:, 0].astype(np.float32)
                    if time.monotonic() - checked > 1.0:
                        if not self.active():
                            return
                        checked = time.monotonic()

            yield frames()

    def mutter(self, audio: np.ndarray, rate: int) -> None:
        """Not on this line: the cable plays one sound at a time."""

    def play(
        self, pieces: Iterator[np.ndarray], rate: int, heard: Callable[[np.ndarray], bool]
    ) -> None:
        """The whole reply. This line cannot be interrupted: it does not listen while playing."""
        self.cable.play(np.concatenate(list(pieces)), samplerate=rate)
        time.sleep(0.3)  # what is still in the phone's own buffer

    def active(self) -> bool:
        return self.buttons.state() == IN_CALL
