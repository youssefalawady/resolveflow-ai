"""The ResolveFlow API as a phone call uses it: the same routes as a call from the web page."""

import io
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx2 as httpx
import numpy as np
import soundfile as sf

ARABIC = re.compile(r"[؀-ۿ]")
MAX_SPOKEN_CHARS = 600  # the API's limit for one spoken reply
# Speech routes want a customer header; a phone caller has none until the call identifies them.
SPEECH_HEADERS = {"X-Demo-Customer-Ref": "PHONE-CALLER"}


def pcm(pieces: Iterator[bytes]) -> Iterator[np.ndarray]:
    """16-bit sound as numbers. A piece can end in the middle of a sample."""
    left = b""
    for piece in pieces:
        data = left + piece
        whole = len(data) - len(data) % 2
        left = data[whole:]
        if whole:
            yield np.frombuffer(data[:whole], dtype="<i2").astype(np.float32) / 32768


class Api:
    def __init__(
        self,
        base_url: str,
        transport: httpx.BaseTransport | None = None,
        account: str | None = None,
    ) -> None:
        # The store account that asked for this call: the caller has to be its owner.
        self.account = account
        # The first spoken reply after an idle time has taken over a minute.
        self.http = httpx.Client(base_url=base_url, timeout=120.0, transport=transport)

    def start(self, language: str) -> dict[str, Any]:
        return self._json(self.http.post("/calls/start", params={"language": language}))

    def hear(self, audio: np.ndarray, rate: int) -> dict[str, Any] | None:
        """What was said, or None when no words were heard."""
        wav = io.BytesIO()
        sf.write(wav, audio, rate, format="WAV", subtype="PCM_16")
        response = self.http.post(
            "/complaints/speech",
            content=wav.getvalue(),
            headers={**SPEECH_HEADERS, "Content-Type": "audio/wav"},
        )
        return None if response.status_code == 422 else self._json(response)

    def turn(self, state: dict[str, Any], heard: dict[str, Any]) -> dict[str, Any]:
        # Without an account, the caller proves who they are by name and order number alone.
        body = {
            "state": state,
            "text": heard["text"][:1000],
            "alternatives": [text[:1000] for text in heard["alternatives"][:2]],
            "voice": heard["voice"],
        }
        headers = {"X-Demo-Customer-Ref": self.account} if self.account else {}
        return self._json(self.http.post("/calls/turn", json=body, headers=headers))

    @contextmanager
    def speech(
        self, text: str, voice: str | None = None
    ) -> Iterator[tuple[Iterator[np.ndarray], int]]:
        """A reply as sound, piece by piece while it is being made, and its sample rate."""
        language = "ar" if ARABIC.search(text) else "en"
        # voice: whether the caller is a man or a woman, which changes how endings are said.
        body = {"text": text[:MAX_SPOKEN_CHARS], "language": language, "voice": voice}
        with self.http.stream(
            "POST", "/complaints/speak/live", json=body, headers=SPEECH_HEADERS
        ) as response:
            if response.status_code == 200:
                yield pcm(response.iter_bytes()), int(response.headers["X-Audio-Rate"])
                return
        audio, rate = self.speak(text, voice)  # live speech is off or failing: all at once
        yield iter([audio]), rate

    def speak(self, text: str, voice: str | None = None) -> tuple[np.ndarray, int]:
        language = "ar" if ARABIC.search(text) else "en"
        response = self.http.post(
            "/complaints/speak",
            json={"text": text[:MAX_SPOKEN_CHARS], "language": language, "voice": voice},
            headers=SPEECH_HEADERS,
        )
        response.raise_for_status()
        audio, rate = sf.read(io.BytesIO(response.content), dtype="float32", always_2d=True)
        return audio.mean(axis=1), int(rate)

    def desk(self, case_id: str, token: str) -> dict[str, Any]:
        return self._json(
            self.http.get(f"/desk/cases/{case_id}", headers={"X-Caller-Token": token})
        )

    def tell_staff(self, case_id: str, token: str, text: str) -> None:
        self.http.post(
            f"/desk/cases/{case_id}/messages",
            json={"text": text[:1000]},
            headers={"X-Caller-Token": token},
        ).raise_for_status()

    @staticmethod
    def _json(response: httpx.Response) -> dict[str, Any]:
        response.raise_for_status()
        return dict(response.json())
