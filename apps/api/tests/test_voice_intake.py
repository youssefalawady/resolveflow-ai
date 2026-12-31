"""Voice intake: spoken digits, the ASR client, and POST /complaints/intake/voice."""

import json
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from resolveflow_api.main import app
from resolveflow_api.routes.complaints import asr_client, live_tts, tts_client
from resolveflow_api.seed import ScenarioIds
from resolveflow_api.voice.asr import AsrClient, AsrUnavailable, AudioRejected, Transcript
from resolveflow_api.voice.numbers import spoken_digits_to_numbers
from resolveflow_api.voice.tts import ElevenLabsTts, FallbackTts, TtsClient, TtsUnavailable, marked
from tests.test_agents_routes import Harness, client, harness  # noqa: F401
from tests.test_workflow_agents import customer_ref

INTAKE = "You help a customer open a complaint"
WAV = b"RIFF....WAVEfmt fake audio"


@pytest.mark.parametrize(
    ("spoken", "written"),
    [
        ("رقم الطلب أربعة خمسة سبعة اثنين والغلاية بايظة", "رقم الطلب 4572 والغلاية بايظة"),
        ("order four five seven two please", "order 4572 please"),
        ("جالي واحد بس", "جالي واحد بس"),  # one digit word is just a word
        ("I got one of them", "I got one of them"),
        ("٤٥٧٢", "4572"),
        ("تلاتة واتنين", "32"),
        ("for five", "for five"),  # "for" is never read as a digit
    ],
)
def test_spoken_digit_runs_become_numbers(spoken: str, written: str) -> None:
    assert spoken_digits_to_numbers(spoken) == written


def reply(**values: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "best": "الأوردر وصل مكسور",
        "language": "ar",
        "arabic": "الأوردر وصل مكسور",
        "english": "",
        "seconds": 2.5,
        "ms": 120,
    }
    return {**base, **values}


def asr_with(status: int, body: Any) -> AsrClient:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/transcribe" and request.content == WAV
        return httpx.Response(status, json=body)

    return AsrClient("http://asr.test", transport=httpx.MockTransport(handle))


async def test_the_client_returns_both_readings() -> None:
    transcript = await asr_with(200, reply(english="Order was a broken")).transcribe(WAV)
    assert transcript.text == "الأوردر وصل مكسور"
    assert transcript.alternatives == ["Order was a broken"]
    assert transcript.voice is None  # an older speech service does not send it


async def test_the_client_passes_on_how_the_voice_sounds() -> None:
    assert (await asr_with(200, reply(voice="female")).transcribe(WAV)).voice == "female"
    with pytest.raises(AsrUnavailable):
        await asr_with(200, reply(voice="robot")).transcribe(WAV)


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (500, {"detail": "boom"}, AsrUnavailable),
        (200, {"best": "x"}, AsrUnavailable),  # incomplete reply is not trusted
        (200, reply(language="fr"), AsrUnavailable),
        (415, {"detail": "Send a WAV file."}, AudioRejected),
        (413, {"detail": "too long"}, AudioRejected),
    ],
)
async def test_the_client_rejects_bad_replies(status: int, body: Any, error: type) -> None:
    with pytest.raises(error):
        await asr_with(status, body).transcribe(WAV)


async def test_an_unreachable_service_is_reported() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(AsrUnavailable):
        await AsrClient("http://asr.test", transport=httpx.MockTransport(refuse)).transcribe(WAV)


class FakeAsr:
    def __init__(self, transcript: Transcript | Exception) -> None:
        self.transcript = transcript
        self.calls = 0

    async def transcribe(self, wav: bytes) -> Transcript:
        self.calls += 1
        if isinstance(self.transcript, Exception):
            raise self.transcript
        return self.transcript


def draft(order_number: str | None, issue: str | None) -> str:
    return json.dumps(
        {
            "order_number": order_number,
            "line_number": 1,
            "quantity": 1,
            "issue_type": issue,
            "human_requested": False,
        }
    )


async def post_voice(http: Any, ref: str, body: bytes = WAV) -> Any:
    return await http.post(
        "/complaints/intake/voice",
        content=body,
        headers={"X-Demo-Customer-Ref": ref, "Content-Type": "audio/wav"},
    )


async def test_speech_goes_to_intake_with_both_readings(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    model = harness.agents_on({INTAKE: [draft(damaged.order_number, "damaged")]})
    heard = Transcript.model_validate(
        reply(
            best="الأردن رقم أربعة خمسة وصل مقصورة",
            arabic="الأردن رقم أربعة خمسة وصل مقصورة",
            english="Order number four five was broken",
        )
    )
    app.dependency_overrides[asr_client] = lambda: FakeAsr(heard)
    async with client() as http:
        response = await post_voice(http, ref)
    body = response.json()
    assert response.status_code == 200 and body["proposal"]["ready"] is True
    assert body["heard"]["text"] == "الأردن رقم 45 وصل مقصورة"
    sent = json.loads(model.requests[0].input_text)
    assert sent["source"] == "speech"
    assert sent["customer_text"] == "الأردن رقم 45 وصل مقصورة"
    assert sent["speech_alternatives"] == ["Order number four five was broken"]
    assert ref not in model.requests[0].input_text
    assert body["proposal"]["read_back"].startswith("فهمت إن الأوردر")


async def test_typed_intake_is_not_marked_as_speech(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    damaged = scenarios["damaged_item"]
    ref = await customer_ref(db_engine, damaged)
    model = harness.agents_on({INTAKE: [draft(damaged.order_number, "damaged")]})
    async with client() as http:
        await http.post(
            "/complaints/intake", json={"text": "broken"}, headers={"X-Demo-Customer-Ref": ref}
        )
    assert "source" not in json.loads(model.requests[0].input_text)


@pytest.mark.parametrize(
    ("problem", "status"),
    [
        (AsrUnavailable("down"), 502),
        (AudioRejected("not wav"), 422),
        (Transcript.model_validate(reply(best="", arabic="", english="")), 422),
    ],
)
async def test_speech_problems_are_reported_and_cost_no_model_call(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
    problem: Transcript | Exception,
    status: int,
) -> None:
    ref = await customer_ref(db_engine, scenarios["damaged_item"])
    model = harness.agents_on({INTAKE: []})
    app.dependency_overrides[asr_client] = lambda: FakeAsr(problem)
    async with client() as http:
        response = await post_voice(http, ref)
    assert response.status_code == status and model.requests == []


async def test_voice_is_off_without_the_service_or_the_agents(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ref = await customer_ref(db_engine, scenarios["damaged_item"])
    fake = FakeAsr(Transcript.model_validate(reply()))
    async with client() as http:
        app.dependency_overrides[asr_client] = lambda: fake
        assert (await post_voice(http, ref)).status_code == 503  # agents off
        harness.agents_on({INTAKE: []})
        app.dependency_overrides[asr_client] = lambda: None
        assert (await post_voice(http, ref)).status_code == 503  # no ASR_URL
        app.dependency_overrides[asr_client] = lambda: fake
        assert (await post_voice(http, ref, b"")).status_code == 413
        assert (await post_voice(http, ref, b"x" * (12 * 1024 * 1024 + 1))).status_code == 413
    assert fake.calls == 0


async def test_spoken_replies_come_back_as_wav(
    harness: Harness,  # noqa: F811
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ref = await customer_ref(db_engine, scenarios["damaged_item"])
    sent: list[Any] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=b"RIFF....WAVEdata")

    def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>oops</html>")

    body = {"text": "فهمت إن الأوردر وصل تالفاً", "language": "ar"}
    headers = {"X-Demo-Customer-Ref": ref}
    async with client() as http:
        app.dependency_overrides[tts_client] = lambda: None
        off = await http.post("/complaints/speak", json=body, headers=headers)
        app.dependency_overrides[tts_client] = lambda: TtsClient(
            "http://tts.test", transport=httpx.MockTransport(handle)
        )
        on = await http.post("/complaints/speak", json=body, headers=headers)
        too_long = await http.post(
            "/complaints/speak", json={**body, "text": "x" * 601}, headers=headers
        )
        app.dependency_overrides[tts_client] = lambda: TtsClient(
            "http://tts.test", transport=httpx.MockTransport(broken)
        )
        bad = await http.post("/complaints/speak", json=body, headers=headers)
    assert off.status_code == 503
    assert on.status_code == 200 and on.headers["content-type"] == "audio/wav"
    assert on.content.startswith(b"RIFF") and sent == [body]
    assert too_long.status_code == 422 and len(sent) == 1
    assert bad.status_code == 502  # a reply that is not a WAV file is not passed on


async def test_elevenlabs_gets_the_reply_without_references_and_the_key_in_a_header() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"ID3mp3", headers={"content-type": "audio/mpeg"})

    tts = ElevenLabsTts(
        "test-key", "voice-1", model_id="eleven_v4_turbo", transport=httpx.MockTransport(handle)
    )
    spoken = await tts.speak("سجّلنا شكوتك (رقم D82C7DAF). على Visa **** 4417", "ar")
    request = seen[0]
    assert spoken.media_type == "audio/mpeg" and spoken.provider == "elevenlabs"
    assert request.url.path == "/v1/text-to-speech/voice-1"
    assert request.headers["xi-api-key"] == "test-key"
    assert "test-key" not in str(request.url)
    assert json.loads(request.content) == {
        "text": "سجّلنا شكوتك. على Visa 4 4 1 7",
        "model_id": "eleven_v4_turbo",
        "language_code": "ar",
        "voice_settings": {"stability": 0.6, "similarity_boost": 0.9, "use_speaker_boost": True},
    }


async def test_when_elevenlabs_fails_the_local_voice_answers() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "invalid key"})

    def local(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"RIFF....WAVEdata")

    def not_audio(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"})

    remote = ElevenLabsTts("k", "v", transport=httpx.MockTransport(refuse))
    magpie = TtsClient("http://tts.test", transport=httpx.MockTransport(local))
    spoken = await FallbackTts(remote, magpie).speak("hello", "en")
    assert spoken.provider == "magpie" and spoken.media_type == "audio/wav"
    html = ElevenLabsTts("k", "v", transport=httpx.MockTransport(not_audio))
    with pytest.raises(TtsUnavailable):
        await FallbackTts(remote, html).speak("hello", "en")
    with pytest.raises(TtsUnavailable):
        await FallbackTts().speak("hello", "en")


async def test_live_speech_streams_pcm_and_fails_plainly_before_any_sound(
    db_engine: AsyncEngine,
    scenarios: dict[str, ScenarioIds],
) -> None:
    ref = await customer_ref(db_engine, scenarios["damaged_item"])
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) == 1:
            raise httpx.ReadTimeout("stalled")  # tried once more
        return httpx.Response(200, content=b"\x01\x00" * 50)

    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401)

    body = {"text": "رقم الأوردر كام؟", "language": "ar"}
    headers = {"X-Demo-Customer-Ref": ref}

    async def speak(voice: ElevenLabsTts | None) -> httpx.Response:
        app.dependency_overrides[live_tts] = lambda: voice
        return await http.post("/complaints/speak/live", json=body, headers=headers)

    async with client() as http:
        off = await speak(None)
        on = await speak(ElevenLabsTts("k", "v", transport=httpx.MockTransport(handle)))
        bad = await speak(ElevenLabsTts("k", "v", transport=httpx.MockTransport(refuse)))
    assert (off.status_code, on.status_code, bad.status_code) == (503, 200, 502)
    assert on.content == b"\x01\x00" * 50 and on.headers["x-audio-rate"] == "24000"
    assert len(seen) == 2 and seen[1].url.params["output_format"] == "pcm_24000"
    assert seen[1].url.path == "/v1/text-to-speech/v/stream"


def test_the_multilingual_v2_model_is_not_sent_a_language_code() -> None:
    seen: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=b"ID3", headers={"content-type": "audio/mpeg"})

    import asyncio

    asyncio.run(ElevenLabsTts("k", "v", transport=httpx.MockTransport(handle)).speak("hi", "en"))
    assert "language_code" not in seen[0]


def test_order_numbers_are_read_digit_by_digit_and_amounts_stay_whole() -> None:
    from resolveflow_api.voice.tts import spoken_text

    assert (
        spoken_text("الطلب رقم ORD-4572: نرجّعلك 900 جنيه") == "الطلب رقم 4 5 7 2: نرجّعلك 900 جنيه"
    )


def test_endings_are_spoken_to_a_man_or_a_woman() -> None:
    text = "حقك علينا، معاك في البنك. اللي عندك؟"
    assert marked(text, "male") == "حق\u064eك علينا، معاك في البنك. اللي عند\u064eك؟"
    assert marked(text, "female") == "حق\u0650ك علينا، معاك في البنك. اللي عند\u0650ك؟"
    assert marked(text, None) == text


async def test_waking_the_service_sends_a_moment_of_sound_and_never_fails() -> None:
    sent: list[bytes] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request.content)
        return httpx.Response(503)

    await AsrClient("http://asr.test", transport=httpx.MockTransport(handle)).wake()
    assert len(sent) == 1 and sent[0].startswith(b"RIFF")


async def test_starting_a_call_wakes_speech_recognition(
    harness: Harness,  # noqa: F811
) -> None:
    woken: list[bool] = []

    class Sleepy:
        async def wake(self) -> None:
            woken.append(True)
            raise RuntimeError("still asleep")  # the call goes on without it

    app.dependency_overrides[asr_client] = lambda: Sleepy()
    async with client() as http:
        started = await http.post("/calls/start")
    assert started.status_code == 200 and woken == [True]
