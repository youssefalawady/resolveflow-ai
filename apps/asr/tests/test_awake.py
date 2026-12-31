import asyncio

import numpy as np
import pytest

from resolveflow_asr import app as service
from resolveflow_asr.choose import Readings


def test_an_idle_service_listens_now_and_then_and_a_busy_one_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    heard: list[int] = []

    def hear(audio: np.ndarray) -> Readings:
        heard.append(len(audio))
        if len(heard) == 1:
            raise RuntimeError("one failure does not stop it")
        return Readings("", "ar", "", "")

    monkeypatch.setattr(service, "hear", hear)
    monkeypatch.setattr(service, "voice", lambda audio: None)
    monkeypatch.setattr(service, "AWAKE_SECONDS", 0.02)

    async def idle() -> None:
        async with service.lifespan(service.app):
            await asyncio.sleep(0.3)

    asyncio.run(idle())
    assert len(heard) >= 2

    heard.clear()
    monkeypatch.setattr(service, "last_heard", float("inf"))  # just used
    asyncio.run(idle())
    assert heard == []
