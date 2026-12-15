"""A scripted model that answers by role, so tests can run agents concurrently.

``FakeModel`` replays one queue, which breaks when several agents call it at once. Here each
script is keyed by a marker string. The first marker found in a request's instructions picks
the script, so every role keeps its own queue and the order of concurrent calls is irrelevant.
"""

from collections import deque
from collections.abc import Iterable, Mapping

from resolveflow_api.agents.llm import ModelError, ModelRequest


class ScriptedModel:
    def __init__(self, scripts: Mapping[str, Iterable[str | ModelError]]) -> None:
        self._scripts = {marker: deque(responses) for marker, responses in scripts.items()}
        self.requests: list[ModelRequest] = []

    def requests_for(self, marker: str) -> list[ModelRequest]:
        return [request for request in self.requests if marker in request.instructions]

    async def complete(self, request: ModelRequest) -> str:
        self.requests.append(request)
        for marker, queue in self._scripts.items():
            if marker in request.instructions:
                if not queue:
                    raise AssertionError(f"No scripted response remains for {marker!r}.")
                response = queue.popleft()
                if isinstance(response, ModelError):
                    raise response
                return response
        raise AssertionError("No script matches these instructions.")
