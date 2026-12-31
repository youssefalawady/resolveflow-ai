"""A whole call over a scripted line, against a scripted API. No phone, sound card or network."""

import io
import json
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import httpx2 as httpx
import numpy as np
import pytest
import soundfile as sf

from resolveflow_phone.api import Api
from resolveflow_phone.call import FILLERS, PhoneCall
from resolveflow_phone.mobile import IDLE, IN_CALL, RINGING, Adb, egyptian_mobile
from resolveflow_phone.utterance import Interruption, Utterances

RATE = 16000
FRAME = 1024


def tone(seconds: float, level: float = 0.2) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return (level * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def quiet(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * RATE), dtype=np.float32)


@pytest.fixture(autouse=True)
def no_fillers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PhoneCall, "make_fillers", lambda self: None)


class FakeLine:
    rate = RATE

    def __init__(self, *said: np.ndarray) -> None:
        self.said = list(said)
        self.played: list[tuple[int, int]] = []
        self.muttered = 0

    def active(self) -> bool:
        return True

    @contextmanager
    def listen(self) -> Iterator[Iterator[np.ndarray]]:
        audio = self.said.pop(0) if self.said else quiet(0)
        yield (audio[i : i + FRAME] for i in range(0, len(audio), FRAME))

    def mutter(self, audio: np.ndarray, rate: int) -> None:
        self.muttered += 1

    def play(
        self, pieces: Iterator[np.ndarray], rate: int, heard: Callable[[np.ndarray], bool]
    ) -> None:
        self.played.append((sum(map(len, pieces)), rate))


class FakeApi:
    def __init__(self, turns: list[httpx.Response], desk: dict | None = None) -> None:
        self.turns = turns
        self.desk = desk
        self.requests: list[httpx.Request] = []
        self.spoken: list[str] = []
        self.live = True

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/calls/start":
            return httpx.Response(200, json={"state": {"stage": "identify"}, "say": "أهلاً"})
        if path == "/complaints/speech":
            audio, rate = sf.read(io.BytesIO(request.read()))
            assert rate == RATE and len(audio) > RATE // 2
            heard = {"text": "أنا منى", "alternatives": ["ana mona"], "voice": "female"}
            return httpx.Response(200, json=heard)
        if path == "/complaints/speak/live":
            if not self.live:
                return httpx.Response(503)
            self.spoken.append(json.loads(request.read())["text"])
            sound = (tone(0.5)[:8000] * 32767).astype("<i2").tobytes()
            cut = [sound[:3001], sound[3001:]]  # in the middle of a sample
            return httpx.Response(200, content=iter(cut), headers={"X-Audio-Rate": "24000"})
        if path == "/complaints/speak":
            self.spoken.append(json.loads(request.read())["text"])
            wav = io.BytesIO()
            sf.write(wav, tone(0.5), 22050, format="WAV")
            return httpx.Response(200, content=wav.getvalue())
        if path == "/calls/turn":
            return self.turns.pop(0)
        if path.endswith("/messages"):
            return httpx.Response(201, json={})
        return httpx.Response(200, json=self.desk)

    def sent(self, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == path]


def reply(say: str, stage: str, **more: object) -> httpx.Response:
    return httpx.Response(200, json={"state": {"stage": stage, "caller": "T"}, "say": say, **more})


def run(line: FakeLine, fake: FakeApi) -> PhoneCall:
    call = PhoneCall(line, Api("http://test", httpx.MockTransport(fake)))
    call.run()
    return call


UTTERANCE = np.concatenate([quiet(0.5), tone(1.0), quiet(1.2)])


def test_speech_is_cut_at_the_pause_and_clicks_are_ignored() -> None:
    cutter = Utterances(RATE)
    audio = np.concatenate([UTTERANCE, tone(0.05), quiet(1.5), UTTERANCE])
    found = [cutter.feed(audio[i : i + FRAME]) for i in range(0, len(audio), FRAME)]
    lengths = [len(f) / RATE for f in found if f is not None]
    assert len(lengths) == 2 and all(1.5 < length < 2.6 for length in lengths)


def test_a_call_greets_answers_and_ends_when_the_conversation_is_done() -> None:
    fake = FakeApi([reply("إيه المشكلة؟", "identify"), reply("مع السلامة", "done")])
    line = FakeLine(UTTERANCE, UTTERANCE, UTTERANCE)
    run(line, fake)
    assert fake.spoken == ["أهلاً", "إيه المشكلة؟", "مع السلامة"]
    assert line.played == [(8000, 24000)] * 3 and len(line.said) == 1
    assert len(fake.sent("/complaints/speech")) == 2  # recognised once, during the pause
    first = fake.sent("/calls/turn")[0]
    body = json.loads(first.read())
    assert body["text"] == "أنا منى" and body["voice"] == "female"
    assert "x-demo-customer-ref" not in first.headers  # a phone caller has no account


def test_a_call_from_an_account_says_so_and_can_be_shown_on_screen() -> None:
    fake = FakeApi([reply("مع السلامة", "done")])
    api = Api("http://test", httpx.MockTransport(fake), account="WEB-1")
    shown: list[str] = []
    PhoneCall(FakeLine(UTTERANCE), api, show=shown.append).run()
    assert fake.sent("/calls/turn")[0].headers["x-demo-customer-ref"] == "WEB-1"
    assert "after the caller stopped" in shown.pop()
    assert shown == ["Mostafa: أهلاً", "caller [female]: أنا منى", "Mostafa: مع السلامة"]


def test_words_after_a_short_pause_are_recognised_again() -> None:
    fake = FakeApi([reply("مع السلامة", "done")])
    line = FakeLine(np.concatenate([quiet(0.5), tone(0.6), quiet(0.6), tone(0.8), quiet(1.2)]))
    run(line, fake)
    lengths = [len(sf.read(io.BytesIO(r.read()))[0]) for r in fake.sent("/complaints/speech")]
    assert len(lengths) == 2 and max(lengths) > 2 * RATE and len(fake.sent("/calls/turn")) == 1


def test_without_live_speech_the_whole_reply_is_played() -> None:
    fake = FakeApi([reply("مع السلامة", "done")])
    fake.live = False
    line = FakeLine(UTTERANCE)
    run(line, fake)
    assert line.played == [(8000, 22050)] * 2 and fake.spoken == ["أهلاً", "مع السلامة"]


def test_only_real_speech_interrupts_and_its_start_is_kept() -> None:
    def feed(audio: np.ndarray) -> Interruption:
        ears = Interruption(RATE)
        for i in range(0, len(audio), FRAME):
            if ears.feed(audio[i : i + FRAME]):
                break
        return ears

    assert not feed(np.concatenate([quiet(0.5), tone(0.1), quiet(1), tone(0.1)])).found
    assert not feed(tone(3, level=0.02)).found  # a weak echo of the assistant
    ears = feed(np.concatenate([quiet(2), tone(2)]))
    assert ears.found and 0.3 < sum(map(len, ears.heard())) / RATE < 1.3


def test_a_slow_reply_is_filled_with_a_short_word(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("resolveflow_phone.call.FILL_AFTER_S", 0.01)
    sounds = dict.fromkeys(FILLERS["ar"], (tone(0.3), RATE))
    monkeypatch.setattr("resolveflow_phone.call.filler_sounds", sounds)
    fake = FakeApi([reply("مع السلامة", "done")])
    slow = fake.__call__

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/calls/turn":
            time.sleep(0.2)
        return slow(request)

    line = FakeLine(UTTERANCE)
    PhoneCall(line, Api("http://test", httpx.MockTransport(handle))).run()
    assert line.muttered == 1 and fake.spoken == ["أهلاً", "مع السلامة"]


def test_a_failed_turn_is_said_and_the_call_goes_on() -> None:
    fake = FakeApi([httpx.Response(502), reply("تمام", "done")])
    run(FakeLine(UTTERANCE, UTTERANCE), fake)
    assert "ممكن تقول تاني" in fake.spoken[1] and fake.spoken[-1] == "تمام"


def test_an_escalated_call_carries_words_both_ways(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("resolveflow_phone.call.DESK_POLL_S", 0)
    messages = [
        {"sequence": 5, "sender": "customer", "text": "أنا منى"},
        {"sequence": 6, "sender": "staff", "text": "هنبعتلك واحدة جديدة"},
    ]
    case = {"case_id": "C1", "state": "ESCALATED"}
    fake = FakeApi([reply("خليك معايا", "done", case=case)], {"messages": messages, "closed": True})
    call = run(FakeLine(UTTERANCE, quiet(2)), fake)
    assert fake.spoken[-1] == "هنبعتلك واحدة جديدة" and call.closed
    assert fake.sent("/desk/cases/C1")[0].headers["x-caller-token"] == "T"
    call.answer(UTTERANCE)  # what the caller says now goes to the person
    assert json.loads(fake.sent("/desk/cases/C1/messages")[0].read()) == {"text": "أنا منى"}


def test_only_egyptian_mobiles_are_dialled(monkeypatch: pytest.MonkeyPatch) -> None:
    assert egyptian_mobile("010 1234 5678") == "+201012345678"
    assert egyptian_mobile("+20 12 1234 5678") == "+201212345678"
    for bad in ("0900123456", "+15551234567", "01012345678; reboot", "0101234567"):
        with pytest.raises(ValueError):
            egyptian_mobile(bad)


@pytest.mark.parametrize(
    ("dump", "state"),
    [("mCallState=0\nmCallState=2", IN_CALL), ("mCallState=1", RINGING), ("mCallState=0", IDLE)],
)
def test_the_phone_state_covers_both_sims(
    monkeypatch: pytest.MonkeyPatch, dump: str, state: int
) -> None:
    monkeypatch.setattr(Adb, "shell", lambda self, *command: dump)
    assert Adb().state() == state
