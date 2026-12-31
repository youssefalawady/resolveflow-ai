"""Opt-in Anthropic Messages transport with schema-constrained JSON output."""

from typing import Any

import anthropic
import httpx2 as httpx

from resolveflow_api.agents.llm import (
    InvalidModelOutput,
    ModelError,
    ModelRefusal,
    ModelRequest,
    TransientModelError,
)

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_MAX_TOKENS = 16_000


def make_client(*, timeout_seconds: float = 30.0) -> anthropic.AsyncAnthropic:
    """Build a client that reads its credentials from the environment or `ant auth login`.

    The SDK's own retries are off: `StructuredLLM` owns the retry budget, so retries do not stack.
    """
    # On a call the next request comes 5 to 20 s later: keep the connection open for it.
    limits = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=120)
    return anthropic.AsyncAnthropic(
        max_retries=0,
        timeout=timeout_seconds,
        http_client=anthropic.DefaultAsyncHttpxClient(limits=limits),
    )


class AnthropicModel:
    def __init__(
        self,
        client: Any,  # an AsyncAnthropic, or a test double with `messages.create`
        *,
        model: str = DEFAULT_MODEL,
        effort: str = "medium",
        max_tokens: int = DEFAULT_MAX_TOKENS,
        think_first: bool = True,
    ) -> None:
        if not model.strip():
            raise ValueError("A model id is required.")
        if effort not in {"low", "medium", "high", "xhigh", "max"}:
            raise ValueError("Unknown effort level.")
        if max_tokens < 1024:
            raise ValueError("max_tokens is too small to hold thinking and the answer.")
        self._client = client
        self._model = model
        self._effort = effort
        self._max_tokens = max_tokens
        # "between_tools" answers without thinking first: sooner, for simple reading and wording.
        self._thinking = {} if think_first else {"thinking": {"type": "between_tools"}}

    async def complete(self, request: ModelRequest) -> str:
        try:
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=self._max_tokens,
                # The rules are long and the same every turn: cached, the answer starts sooner.
                system=[
                    {
                        "type": "text",
                        "text": request.instructions,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": request.input_text}],
                **self._thinking,
                output_config={
                    "effort": self._effort,
                    "format": {
                        "type": "json_schema",
                        "schema": anthropic.transform_schema(request.json_schema),
                    },
                },
            )
        except (anthropic.APITimeoutError, anthropic.APIConnectionError):
            raise TransientModelError("Model transport failed.") from None
        except anthropic.APIStatusError as error:
            status = error.status_code
            if status in {408, 409, 429} or status >= 500:
                raise TransientModelError(f"Model provider returned HTTP {status}.") from None
            raise ModelError(f"Model provider returned HTTP {status}.") from None
        except anthropic.APIError:
            raise ModelError("Model request failed.") from None

        stop_reason = getattr(response, "stop_reason", None)
        if stop_reason == "refusal":
            raise ModelRefusal("Model declined the request.")
        if stop_reason != "end_turn":
            raise InvalidModelOutput("Model response was incomplete.")
        texts = [b.text for b in response.content if getattr(b, "type", None) == "text"]
        if len(texts) != 1 or not texts[0]:
            raise InvalidModelOutput("Expected one text block.")
        return str(texts[0])
