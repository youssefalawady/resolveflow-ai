"""Client for the local speech recognition service (apps/asr). Its reply is checked before use."""

import io
import logging
import wave
from typing import Annotated, Literal

import httpx2 as httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from resolveflow_api.voice.numbers import spoken_digits_to_numbers

logger = logging.getLogger(__name__)

Reading = Annotated[str, Field(max_length=4000)]
# How the voice sounds, from its pitch. A guess for word forms only; None when unsure.
Voice = Literal["male", "female"]


class AsrUnavailable(RuntimeError):
    """The service did not answer, or answered with something unusable."""


class AudioRejected(ValueError):
    """The service refused the audio itself (not a WAV file, too long, too large)."""


class Transcript(BaseModel):
    """Both readings of one utterance as the service returned them."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    best: Reading
    language: Literal["ar", "en"]
    arabic: Reading
    english: Reading
    seconds: float
    ms: int
    voice: Voice | None = None

    @property
    def text(self) -> str:
        """What the Intake agent reads first: the best reading with spoken digits as numbers."""
        return spoken_digits_to_numbers(self.best)

    @property
    def alternatives(self) -> list[str]:
        """The other reading(s) of the same audio, for words the best reading got wrong."""
        return [r for r in (self.arabic, self.english) if r and r != self.best]


class AsrClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,  # tests pass a mock transport
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout_seconds
        self.transport = transport

    async def wake(self) -> None:
        """Have the models ready by the time the caller speaks: an idle GPU starts slowly."""
        sound = io.BytesIO()
        with wave.open(sound, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(16000)
            out.writeframes(bytes(16000))  # half a second of silence
        try:
            await self.transcribe(sound.getvalue())
        except (AsrUnavailable, AudioRejected) as error:
            logger.warning("Speech recognition could not be woken: %s", type(error).__name__)

    async def transcribe(self, wav: bytes) -> Transcript:
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                response = await client.post(
                    f"{self.base_url}/transcribe",
                    content=wav,
                    headers={"Content-Type": "audio/wav"},
                )
        except httpx.HTTPError as error:
            raise AsrUnavailable("Speech recognition did not answer.") from error
        if response.status_code in {413, 415}:
            raise AudioRejected("Send a WAV recording of at most 60 seconds.")
        if response.status_code != 200:
            raise AsrUnavailable(f"Speech recognition failed ({response.status_code}).")
        try:
            return Transcript.model_validate_json(response.content)
        except ValidationError as error:
            raise AsrUnavailable("Speech recognition returned an unexpected reply.") from error
