"""One phone call from the greeting to the hang-up, over any line that carries audio."""

import itertools
import logging
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import AbstractContextManager
from typing import Any, Protocol

import httpx2 as httpx
import numpy as np

from resolveflow_phone.api import Api
from resolveflow_phone.utterance import Interruption, Utterances

logger = logging.getLogger(__name__)

SORRY = {
    "ar": "معلش، حصلت مشكلة عندي. ممكن تقول تاني؟",
    "en": "Sorry, something went wrong on my side. Could you say that again?",
}
# Said when a reply takes a moment, so that the line is never silent for long.
FILLERS = {"ar": ("طيب.", "ماشي.", "ثانية واحدة."), "en": ("Okay.", "Right.")}
FILL_AFTER_S = 0.4
filler_sounds: dict[str, tuple[np.ndarray, int]] = {}  # made once, used on every call

Heard = dict[str, Any] | None
DESK_POLL_S = 1.5
MAX_FAILURES = 3


class Line(Protocol):
    """A call's audio. ``listen`` hears the caller only: replies must never come back in it."""

    rate: int

    def listen(self) -> AbstractContextManager[Iterator[np.ndarray]]: ...
    def play(
        self, pieces: Iterator[np.ndarray], rate: int, heard: Callable[[np.ndarray], bool]
    ) -> None: ...
    def mutter(self, audio: np.ndarray, rate: int) -> None: ...
    def active(self) -> bool: ...


class PhoneCall:
    def __init__(
        self,
        line: Line,
        api: Api,
        language: str = "ar",
        max_silence_s: float = 90.0,
        show: Callable[[str], None] = lambda text: None,
    ) -> None:
        self.line = line
        self.api = api
        self.language = language
        self.max_silence_s = max_silence_s
        self.state: dict[str, Any] = {}
        self.person: tuple[str, str] | None = None  # (case, caller token) once staff have it
        self.told: set[int] = set()
        self.show = show
        self.closed = False
        self.stopped = 0.0  # when the caller last stopped talking
        self.early = ThreadPoolExecutor(4)
        self.interruption = Interruption(line.rate)
        self.fillers = itertools.count()

    def run(self) -> None:
        hello = self.api.start(self.language)
        self.state = hello["state"]
        self.early.submit(self.make_fillers)
        self.say(hello["say"])
        failures = 0
        while self.line.active() and not self.closed:
            found = self.next_utterance()
            if found is None:
                return
            try:
                done = self.answer(*found)
                failures = 0
            except httpx.HTTPError as error:
                # The kind only: a message can hold what the caller said.
                logger.warning("A turn failed: %s", type(error).__name__)
                failures += 1
                if failures >= MAX_FAILURES:
                    return
                self.say(SORRY[self.state.get("language") or self.language])
                continue
            if done:
                return

    def answer(self, said: np.ndarray, early: Future[Heard] | None = None) -> bool:
        """Handle one thing the caller said. True when the call is finished.

        early is its recognition, when that began during the pause at its end.
        """
        heard = early.result() if early else self.api.hear(said, self.line.rate)
        if heard is None or not heard["text"].strip():
            return False
        self.show(f"caller [{heard.get('voice') or 'unsure'}]: {heard['text']}")
        if self.person:
            self.api.tell_staff(*self.person, heard["text"])
            return False
        turn = self.early.submit(self.api.turn, self.state, heard)
        if not wait([turn], FILL_AFTER_S).done:
            self.fill()
        reply = turn.result()
        self.state = reply["state"]
        self.say(reply["say"])
        case = reply.get("case")
        if case and case["state"] == "ESCALATED":
            self.person = (case["case_id"], self.state["caller"])
            return False
        return self.state["stage"] == "done"

    def next_utterance(self) -> tuple[np.ndarray, Future[Heard] | None] | None:
        """The next thing the caller says; None when the call is over."""
        while self.line.active() and not self.closed:
            news: list[str] = []
            cutter = Utterances(self.line.rate)
            early: Future[Heard] | None = None
            quiet_since = polled = time.monotonic()
            with self.line.listen() as frames:
                for frame in itertools.chain(self.interruption.heard(), frames):
                    said = cutter.feed(frame)
                    if said is not None:
                        self.stopped = time.monotonic() - cutter.quiet_s
                        self.interruption.start()
                        return said, early
                    if not cutter.pausing():
                        early = None  # they went on talking: what was sent is not all of it
                    elif early is None:
                        so_far = np.concatenate(cutter.spoken)
                        early = self.early.submit(self.api.hear, so_far, self.line.rate)
                    if cutter.spoken:
                        quiet_since = time.monotonic()
                        continue
                    now = time.monotonic()
                    if self.person and now - polled >= DESK_POLL_S:
                        polled = now
                        news = self.staff_news()
                        if news or self.closed:
                            break
                    # Waiting for a person may take long; otherwise nobody is there any more.
                    if not self.person and now - quiet_since > self.max_silence_s:
                        return None
                else:
                    return None  # the line ended
            for text in news:
                self.say(text)
        return None

    def staff_news(self) -> list[str]:
        assert self.person
        try:
            status = self.api.desk(*self.person)
        except httpx.HTTPError:
            return []  # the next poll tries again
        new = [m for m in status["messages"] if m["sequence"] not in self.told]
        self.told.update(m["sequence"] for m in new)
        self.closed = status["closed"]
        return [m["text"] for m in new if m["sender"] == "staff"]

    def make_fillers(self) -> None:
        for text in itertools.chain(*FILLERS.values()):
            if text not in filler_sounds:
                try:
                    filler_sounds[text] = self.api.speak(text)
                except httpx.HTTPError as error:
                    logger.warning("A short word could not be made: %s", type(error).__name__)

    def fill(self) -> None:
        """Say a short word now: the reply itself is still being worked out."""
        texts = FILLERS[self.state.get("language") or self.language]
        sound = filler_sounds.get(texts[next(self.fillers) % len(texts)])
        if sound and self.line.active():
            self.line.mutter(*sound)
            self.show(f"  ({time.monotonic() - self.stopped:.1f} s: a short word)")

    def say(self, text: str) -> None:
        self.show(f"Mostafa: {text}")
        self.interruption.start()
        try:
            with self.api.speech(text, self.state.get("voice")) as (pieces, rate):
                if self.line.active():
                    self.line.play(self.timed(pieces), rate, self.interruption.feed)
                    if self.interruption.found:
                        self.show("  (the caller started talking: Mostafa stopped)")
        except httpx.HTTPError as error:
            logger.warning("A reply could not be spoken: %s", type(error).__name__)

    def timed(self, pieces: Iterator[np.ndarray]) -> Iterator[np.ndarray]:
        """The same pieces; shows how long the caller waited for the first one."""
        for piece in pieces:
            if self.stopped:
                self.show(f"  ({time.monotonic() - self.stopped:.1f} s after the caller stopped)")
                self.stopped = 0.0
            yield piece
