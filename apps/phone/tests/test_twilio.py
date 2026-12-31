"""Twilio's side of a call, scripted: signature, audio stream both ways, hang-up."""

import base64
import json
import threading
import time
from typing import Any

import httpx2 as httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from resolveflow_phone import twilio
from resolveflow_phone.api import Api
from resolveflow_phone.utterance import Interruption
from tests.test_phone import FakeApi, no_fillers, reply  # noqa: F401

URL = "https://test.trycloudflare.com"


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeApi:
    monkeypatch.setattr("tests.test_phone.RATE", twilio.RATE)
    return FakeApi([reply("إيه المشكلة؟", "identify"), reply("مع السلامة", "done")])


@pytest.fixture
def client(fake: FakeApi) -> TestClient:
    def api(call: str) -> Api:
        return Api("http://api", httpx.MockTransport(fake))

    return TestClient(twilio.build_app("secret", lambda: URL, api))


def ring(client: TestClient, sid: str = "CA1", token: str = "secret") -> Any:
    form = {"CallSid": sid, "From": "+201012345678"}
    signed = twilio.signature(token, f"{URL}/voice", form)
    return client.post("/voice", data=form, headers={"X-Twilio-Signature": signed})


def start(sid: str = "CA1") -> dict[str, Any]:
    return {"event": "start", "start": {"callSid": sid, "streamSid": "MZ1"}}


def test_mulaw_keeps_the_sound() -> None:
    assert twilio.to_mulaw(np.zeros(1)) == b"\xff"
    sound = np.linspace(-0.95, 0.95, 4001, dtype=np.float32)
    assert np.abs(twilio.from_mulaw(twilio.to_mulaw(sound)) - sound).max() < 0.02
    everything = bytes(set(range(256)) - {0x7F})  # 0x7F is a second zero
    assert twilio.to_mulaw(twilio.from_mulaw(everything)) == everything


def test_the_signature_matches_twilios_published_example() -> None:
    form = {
        "CallSid": "CA1234567890ABCDE",
        "Caller": "+14158675309",
        "Digits": "1234",
        "From": "+14158675309",
        "To": "+18005551212",
    }
    url = "https://mycompany.com/myapp.php?foo=1&bar=2"
    assert twilio.signature("12345", url, form) == "RSOYDt4T1cUTdK1PDd93/VVr8B8="


def test_a_whole_call(client: TestClient, fake: FakeApi) -> None:
    answer = ring(client)
    assert answer.status_code == 200
    assert '<Stream url="wss://test.trycloudflare.com/media"/>' in answer.text
    t = np.arange(twilio.RATE) / twilio.RATE
    voice = (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    said = np.concatenate([np.zeros(4000), voice, np.zeros(10000)]).astype(np.float32)
    heard = 0
    with client.websocket_connect("/media") as socket:
        socket.send_json({"event": "connected"})
        socket.send_json(start())
        with pytest.raises(WebSocketDisconnect):  # the conversation ends, so we hang up
            while True:
                message = json.loads(socket.receive_text())
                assert message["streamSid"] == "MZ1"
                if message["event"] == "media":
                    heard += len(base64.b64decode(message["media"]["payload"]))
                    continue
                socket.send_json(message)  # Twilio returns the mark once it was played
                time.sleep(0.3)
                for i in range(0, len(said), 160):
                    payload = base64.b64encode(twilio.to_mulaw(said[i : i + 160])).decode()
                    socket.send_json({"event": "media", "media": {"payload": payload}})
    assert fake.spoken == ["أهلاً", "إيه المشكلة؟", "مع السلامة"]
    assert heard > 3 * 0.15 * twilio.RATE


def test_the_caller_can_interrupt() -> None:
    sent: list[dict[str, Any]] = []
    line = twilio.TwilioLine("MZ1", sent.append)
    ears = Interruption(twilio.RATE)
    t = np.arange(twilio.RATE) / twilio.RATE
    voice = twilio.to_mulaw(0.2 * np.sin(2 * np.pi * 220 * t))

    def talk() -> None:  # they start once the reply is playing
        time.sleep(0.2)
        for i in range(0, len(voice), 160):
            line.media(base64.b64encode(voice[i : i + 160]).decode())

    threading.Thread(target=talk).start()
    began = time.monotonic()
    line.play(iter([np.zeros(24000 * 5, np.float32)]), 24000, ears.feed)  # five seconds
    assert ears.found and time.monotonic() - began < 2
    assert [m["event"] for m in sent][-2:] == ["mark", "clear"]
    with line.listen() as frames:  # the rest of their words is still there
        assert len(next(frames)) == twilio.FRAME


def test_strangers_are_refused(client: TestClient, fake: FakeApi) -> None:
    assert ring(client, token="wrong").status_code == 403
    assert client.post("/voice", data={"CallSid": "CA1"}).status_code == 403
    for sid in ("CA1", "CA-unknown"):
        with client.websocket_connect("/media") as socket:
            socket.send_json(start(sid))
            with pytest.raises(WebSocketDisconnect):
                socket.receive_text()
    assert fake.requests == []


def test_the_number_is_pointed_here_and_only_egyptian_mobiles_are_called() -> None:
    seen: list[tuple[str, str]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.read().decode()))
        found = [{"sid": "PN1", "phone_number": "+15550100"}]
        return httpx.Response(200, json={"incoming_phone_numbers": found, "sid": "CA9"})

    account = twilio.Account("AC1", "t", httpx.MockTransport(answer))
    account.answer_at(account.number(None)["sid"], f"{URL}/voice")
    assert seen[1][0].endswith("/IncomingPhoneNumbers/PN1.json") and "VoiceUrl=" in seen[1][1]
    with pytest.raises(ValueError):
        account.dial("+15550100", "+15551234567", URL)
    assert account.dial("+15550100", "01012345678", URL) == "CA9"
    assert "To=%2B201012345678" in seen[2][1]


def test_the_line_is_open_only_when_this_server_answers() -> None:
    statuses = iter([530, 404, 405])

    def edge(request: httpx.Request) -> httpx.Response:
        assert request.headers["host"] == "test.trycloudflare.com"
        return httpx.Response(next(statuses))

    http = httpx.Client(transport=httpx.MockTransport(edge))
    assert [twilio.reachable(URL, http) for _ in range(3)] == [False, False, True]


def test_the_store_can_ask_for_a_call_but_not_for_many() -> None:
    dialled: list[tuple[str, str | None]] = []
    desk = TestClient(twilio.build_desk(lambda to, account: dialled.append((to, account))))
    assert desk.get("/status").json() == {"ready": True}
    assert desk.post("/dial", json={"number": "+15551234567"}).status_code == 422
    plain = {"content-type": "text/plain"}  # what another site could send
    sneaky = desk.post("/dial", content='{"number": "01012345678"}', headers=plain)
    assert sneaky.status_code in (415, 422) and dialled == []
    odd = desk.post("/dial", json={"number": "01012345678", "account": "a b"})
    assert odd.status_code == 422
    asked = {"number": "010 1234 5678", "account": "WEB-1"}
    assert desk.post("/dial", json=asked).status_code == 202
    assert desk.post("/dial", json={"number": "01112345678"}).status_code == 429
    assert dialled == [("+201012345678", "WEB-1")]


def test_a_refused_call_can_be_tried_again_and_the_public_server_never_dials(
    client: TestClient,
) -> None:
    def refuse(number: str, account: str | None) -> None:
        raise twilio.NotPlaced("Twilio error 21215: not allowed")

    desk = TestClient(twilio.build_desk(refuse))
    for _ in range(2):
        refused = desk.post("/dial", json={"number": "01012345678"})
        assert refused.status_code == 502 and refused.json() == {"detail": "not_placed"}
    assert client.post("/dial", json={"number": "01012345678"}).status_code == 404
