"""Provider-neutral structured generation with a per-attempt deadline."""

import asyncio
import json
import math
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

Output = TypeVar("Output", bound=BaseModel)


class ModelError(RuntimeError):
    """A model call failed. Messages are safe to include in workflow traces."""


class TransientModelError(ModelError):
    """The provider can be retried within the call's budget."""


class ModelUnavailable(ModelError):
    """The retry budget was exhausted."""


class InvalidModelOutput(ModelError):
    """The response did not satisfy the requested contract."""


class ModelRefusal(ModelError):
    """The provider declined to generate a response."""


@dataclass(frozen=True)
class ModelRequest:
    instructions: str
    input_text: str
    schema_name: str
    json_schema: dict[str, Any]


class ModelProvider(Protocol):
    async def complete(self, request: ModelRequest) -> str:
        """Return JSON or raise a classified model error."""
        ...


class StructuredLLM:
    def __init__(
        self,
        provider: ModelProvider,
        *,
        timeout_seconds: float = 10.0,
        max_attempts: int = 3,
        retry_delay_seconds: float = 0.25,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive and finite.")
        if not 1 <= max_attempts <= 5:
            raise ValueError("max_attempts must be between 1 and 5.")
        if not math.isfinite(retry_delay_seconds) or retry_delay_seconds < 0:
            raise ValueError("retry_delay_seconds must be nonnegative and finite.")
        self._provider = provider
        self._timeout = timeout_seconds
        self._max_attempts = max_attempts
        self._retry_delay = retry_delay_seconds

    async def generate(self, output: type[Output], *, instructions: str, input_text: str) -> Output:
        request = ModelRequest(
            instructions, input_text, output.__name__, output.model_json_schema()
        )
        # Conservative byte ceiling for untrusted content including tool/schema JSON.
        # This does not depend on a provider-specific token estimator.
        encoded = json.dumps([instructions, input_text, request.json_schema], ensure_ascii=False)
        if len(encoded.encode()) > 64000:
            raise ModelError("Model input exceeds the local request budget.")
        for attempt in range(self._max_attempts):
            try:
                async with asyncio.timeout(self._timeout):
                    raw = await self._provider.complete(request)
            except (TimeoutError, TransientModelError):
                if attempt + 1 == self._max_attempts:
                    raise ModelUnavailable("Model retry budget exhausted.") from None
                await asyncio.sleep(self._retry_delay * 2**attempt)
                continue
            try:
                return output.model_validate_json(raw, strict=True)
            except ValidationError:
                raise InvalidModelOutput("Model output failed schema validation.") from None
        raise AssertionError("Retry loop exited without a result.")
