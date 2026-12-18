from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "ResolveFlow AI API"
    app_env: str = "development"
    database_url: str = (
        "postgresql+asyncpg://resolveflow:resolveflow-local-only@localhost:5432/resolveflow"
    )
    azure_speech_key: SecretStr | None = None
    azure_speech_region: str | None = None
    elevenlabs_api_key: SecretStr | None = None
    # Agents are off unless the operator opts in. The Anthropic credential itself is read by the
    # SDK from ANTHROPIC_API_KEY or `ant auth login`, never stored in settings.
    agents_provider: Literal["off", "anthropic"] = "off"
    agents_model: str = "claude-sonnet-5-5"
    # Staff routes need this bearer token outside development and test; unset means they are
    # closed there. A shared token only proves "staff"; the staff id is self-declared.
    staff_token: SecretStr | None = None
    # Local speech recognition service (apps/asr), e.g. http://127.0.0.1:8766. Unset: no voice.
    asr_url: str | None = None
    # Local text-to-speech service (apps/asr, resolveflow_asr.tts), e.g. http://127.0.0.1:8767.
    tts_url: str | None = None
    # Spoken replies from ElevenLabs with this voice (for example a cloned voice), using
    # ELEVENLABS_API_KEY. When it fails, the local TTS_URL service answers instead, if set.
    elevenlabs_voice_id: str | None = None
    elevenlabs_tts_model: str = "eleven_v4"
    # Signs caller tokens on web calls. Unset: a random key per process, so calls end on restart.
    call_signing_key: SecretStr | None = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
