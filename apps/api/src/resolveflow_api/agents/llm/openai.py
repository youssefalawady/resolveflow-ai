"""Opt-in OpenAI Chat Completions transport for Structured Outputs."""

import httpx2
from pydantic import BaseModel, SecretStr, ValidationError

from resolveflow_api.agents.llm import (
    InvalidModelOutput,
    ModelError,
    ModelRefusal,
    ModelRequest,
    TransientModelError,
)


class _Message(BaseModel):
    refusal: str | None = None
    content: str | None = None


class _Choice(BaseModel):
    finish_reason: str
    message: _Message


class _Completion(BaseModel):
    choices: list[_Choice]


class OpenAIModel:
    def __init__(self, client: httpx2.AsyncClient, *, api_key: SecretStr, model: str) -> None:
        if not api_key.get_secret_value().strip() or not model.strip():
            raise ValueError("An OpenAI API key and a structured-output model are required.")
        self._client = client
        self._api_key = api_key
        self._model = model

    async def complete(self, request: ModelRequest) -> str:
        try:
            response = await self._client.post(
                "https://api.openai.com/v1/chat/completions",
                follow_redirects=False,
                headers={"Authorization": f"Bearer {self._api_key.get_secret_value()}"},
                json={
                    "model": self._model,
                    "store": False,
                    "messages": [
                        {"role": "system", "content": request.instructions},
                        {"role": "user", "content": request.input_text},
                    ],
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {
                            "name": request.schema_name,
                            "strict": True,
                            "schema": request.json_schema,
                        },
                    },
                },
            )
        except (httpx2.TimeoutException, httpx2.NetworkError, httpx2.RemoteProtocolError):
            raise TransientModelError("Model transport failed.") from None
        except httpx2.HTTPError:
            raise ModelError("Model request failed.") from None

        status = response.status_code
        if status in {408, 429} or 500 <= status < 600:
            raise TransientModelError(f"Model provider returned HTTP {status}.")
        if not response.is_success:
            raise ModelError(f"Model provider returned HTTP {status}.")

        try:
            completion = _Completion.model_validate_json(response.content, strict=True)
        except ValidationError:
            raise InvalidModelOutput("Invalid completion envelope.") from None
        if len(completion.choices) != 1:
            raise InvalidModelOutput("Expected one model choice.")
        choice = completion.choices[0]
        if choice.message.refusal or choice.finish_reason == "content_filter":
            raise ModelRefusal("Model declined the request.")
        if choice.finish_reason != "stop" or not choice.message.content:
            raise InvalidModelOutput("Model response was incomplete.")
        return choice.message.content
