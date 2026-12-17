"""Client for the local text-to-speech service (apps/asr, resolveflow_asr.tts)."""

from typing import Literal

import httpx2 as httpx

MAX_WAV_BYTES = 8 * 1024 * 1024


class TtsUnavailable(RuntimeError):
    """The service did not answer, or answered with something that is not a WAV file."""


class TtsClient:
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

    async def speak(self, text: str, language: Literal["ar", "en"]) -> bytes:
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                response = await client.post(
                    f"{self.base_url}/speak", json={"text": text, "language": language}
                )
        except httpx.HTTPError as error:
            raise TtsUnavailable("Speech synthesis did not answer.") from error
        wav = response.content
        if response.status_code != 200 or not wav.startswith(b"RIFF") or len(wav) > MAX_WAV_BYTES:
            raise TtsUnavailable(f"Speech synthesis failed ({response.status_code}).")
        return wav
