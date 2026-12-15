"""Scripted model responses for repeatable offline tests."""

from collections import deque
from collections.abc import Iterable

from resolveflow_api.agents.llm import ModelError, ModelRequest


class FakeModel:
    def __init__(self, responses: Iterable[str | ModelError]) -> None:
        self._responses = deque(responses)
        self.requests: list[ModelRequest] = []

    async def complete(self, request: ModelRequest) -> str:
        self.requests.append(request)
        if not self._responses:
            raise AssertionError("No scripted model response remains.")
        response = self._responses.popleft()
        if isinstance(response, ModelError):
            raise response
        return response
