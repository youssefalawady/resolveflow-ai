"""Spoken replies: ElevenLabs (hosted, the configured voice) or Magpie (local GPU), with fallback.

Only the reply text the customer is about to hear is sent. Case references are left out: they are
shown on screen, and read aloud they are noise.
"""

import logging
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol

import httpx2 as httpx

logger = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 8 * 1024 * 1024
LIVE_TIMEOUT_SECONDS = 6.0  # to connect, and between two pieces of live audio
ELEVENLABS = "https://api.elevenlabs.io"
REFERENCE = re.compile(
    r"\s*\((?:رقم|number) [0-9A-F]{8}\)|(?:رقم الشكوى|Complaint|Number|number) [0-9A-F]{8}\.?"
)
Language = Literal["ar", "en"]
LIVE_RATE = 24_000  # Hz; live audio is 16-bit mono PCM, so a browser can play it as it arrives


class TtsUnavailable(RuntimeError):
    """The service did not answer, or answered with something that is not audio."""


@dataclass(frozen=True)
class SpokenAudio:
    audio: bytes
    media_type: str
    provider: str


class Speaker(Protocol):
    async def speak(self, text: str, language: Language) -> SpokenAudio: ...


LONG_NUMBER = re.compile(r"(?:ORD-)?(\d{4,})")


def spoken_text(text: str) -> str:
    """Drop case references and masks; read order and card numbers one digit at a time."""
    text = REFERENCE.sub("", text).replace("*", " ")
    text = LONG_NUMBER.sub(lambda m: " ".join(m.group(1)), text)
    return " ".join(text.split())


# "عندك" is "3andak" to a man and "3andik" to a woman, and unmarked the voice has to guess. After a
# long vowel (معاك, ليك) the spelling itself differs, so those are left alone.
YOUR = re.compile(r"(?<!\w)(\w*[^\W\d_اوىيآ])ك(?!\w)")
NOT_YOURS = {"بنك", "ذلك", "كذلك", "تلك", "ديسك", "ماسك", "شك", "سمك", "مشترك", "فيسبك", "تيك"}


def marked(text: str, voice: Literal["male", "female"] | None) -> str:
    """The text with the vowel of every "your/you" ending written out, for the voice only."""
    if voice is None:
        return text
    vowel = "\u064e" if voice == "male" else "\u0650"
    return YOUR.sub(
        lambda m: (
            m.group() if m.group().removeprefix("ال") in NOT_YOURS else f"{m.group(1)}{vowel}ك"
        ),
        text,
    )


class TtsClient:
    """The local Magpie service (apps/asr, resolveflow_asr.tts). Returns WAV."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,  # tests pass a mock transport
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout_seconds
        self.transport = transport

    async def speak(self, text: str, language: Language) -> SpokenAudio:
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                response = await client.post(
                    f"{self.base_url}/speak", json={"text": text, "language": language}
                )
        except httpx.HTTPError as error:
            raise TtsUnavailable("Speech synthesis did not answer.") from error
        audio = response.content
        if response.status_code != 200 or not audio.startswith(b"RIFF"):
            raise TtsUnavailable(f"Speech synthesis failed ({response.status_code}).")
        if len(audio) > MAX_AUDIO_BYTES:
            raise TtsUnavailable("Speech synthesis returned too much audio.")
        return SpokenAudio(audio, "audio/wav", "magpie")


class ElevenLabsTts:
    """ElevenLabs text to speech with one voice (for example the team's own cloned voice)."""

    def __init__(
        self,
        api_key: str,
        voice_id: str,
        *,
        model_id: str = "eleven_multilingual_v2",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.voice_id = voice_id
        self.model_id = model_id
        self.timeout = timeout_seconds
        self.transport = transport
        self._line: httpx.AsyncClient | None = None

    def line(self) -> httpx.AsyncClient:
        """One connection kept open during a call, so each reply skips connecting again."""
        if self._line is None:
            self._line = httpx.AsyncClient(
                timeout=LIVE_TIMEOUT_SECONDS,
                transport=self.transport,
                limits=httpx.Limits(max_keepalive_connections=5, keepalive_expiry=120),
            )
        return self._line

    async def connect(self) -> None:
        """Open the connection before the first reply needs it. Makes no speech, costs nothing."""
        try:
            await self.line().get(f"{ELEVENLABS}/v1/models", headers={"xi-api-key": self.api_key})
        except httpx.HTTPError:
            logger.warning("Connecting to ElevenLabs early failed.")

    def body(self, text: str, language: Language) -> dict[str, object]:
        body: dict[str, object] = {
            "text": spoken_text(text),
            "model_id": self.model_id,
            # A cloned voice: stay close to the speaker and steady from one reply to the next.
            "voice_settings": {
                "stability": 0.6,
                "similarity_boost": 0.9,
                "use_speaker_boost": True,
            },
        }
        if self.model_id != "eleven_multilingual_v2":  # that model rejects language_code
            body["language_code"] = language
        return body

    async def speak(self, text: str, language: Language) -> SpokenAudio:
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                response = await client.post(
                    f"{ELEVENLABS}/v1/text-to-speech/{self.voice_id}",
                    params={"output_format": "mp3_44100_128"},
                    headers={"xi-api-key": self.api_key},
                    json=self.body(text, language),
                )
        except httpx.HTTPError as error:
            raise TtsUnavailable("ElevenLabs did not answer.") from error
        audio = response.content
        media_type = response.headers.get("content-type", "").split(";")[0]
        if response.status_code != 200 or not media_type.startswith("audio/") or not audio:
            # The status only: the body can echo the request, and the key is never logged.
            raise TtsUnavailable(f"ElevenLabs failed ({response.status_code}).")
        if len(audio) > MAX_AUDIO_BYTES:
            raise TtsUnavailable("ElevenLabs returned too much audio.")
        return SpokenAudio(audio, media_type, "elevenlabs")

    async def live(self, text: str, language: Language) -> AsyncIterator[bytes]:
        """The same speech as raw PCM (LIVE_RATE), piece by piece while it is being made.

        A caller is waiting, so a stalled request is given up early and tried once more; once
        sound has gone out it is never started again.
        """
        for attempt in (1, 2):
            sent = 0
            try:
                async with self.line().stream(
                    "POST",
                    f"{ELEVENLABS}/v1/text-to-speech/{self.voice_id}/stream",
                    params={"output_format": f"pcm_{LIVE_RATE}"},
                    headers={"xi-api-key": self.api_key},
                    json=self.body(text, language),
                ) as response:
                    if response.status_code != 200:
                        raise TtsUnavailable(f"ElevenLabs failed ({response.status_code}).")
                    async for piece in response.aiter_bytes():
                        sent += len(piece)
                        if sent > MAX_AUDIO_BYTES:
                            raise TtsUnavailable("ElevenLabs returned too much audio.")
                        yield piece
                if not sent:
                    raise TtsUnavailable("ElevenLabs returned no audio.")
                return
            except httpx.HTTPError as error:
                if sent or attempt == 2:
                    raise TtsUnavailable("ElevenLabs did not answer.") from error


class FallbackTts:
    """Try each speaker in order; the first that answers wins."""

    def __init__(self, *speakers: Speaker) -> None:
        self.speakers = speakers

    async def speak(self, text: str, language: Language) -> SpokenAudio:
        failure: TtsUnavailable | None = None
        for speaker in self.speakers:
            try:
                return await speaker.speak(text, language)
            except TtsUnavailable as error:
                failure = error
        raise failure or TtsUnavailable("No speech synthesis is configured.")
