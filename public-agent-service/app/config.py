"""Website agent configuration. Everything is off until PUBLIC_AGENT_ENABLED=true."""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PUBLIC_AGENT_ENABLED: bool = False
    # Shared with the backend (the deployment's ASSISTANT_INTERNAL_KEY): only the
    # backend may call this service. Empty refuses every request.
    INTERNAL_KEY: str = ""
    # How the agent introduces itself; the widget shows the same name from the backend.
    PUBLIC_AGENT_NAME: str = "Crystal"
    # Taking contact details and adding leads. Off for now; the code stays for later.
    PUBLIC_AGENT_LEADS: bool = False

    # The brain: an open model on Groq, through its OpenAI-compatible API.
    PUBLIC_AGENT_GROQ_API_KEY: str = ""
    PUBLIC_AGENT_BASE_URL: str = "https://api.groq.com/openai/v1"
    PUBLIC_AGENT_MODEL: str = "openai/gpt-oss-120b"
    # gpt-oss thinks before answering; "low" keeps a reply under a second or two.
    # Empty sends no setting (for models that do not take one).
    PUBLIC_AGENT_REASONING_EFFORT: str = "low"
    PUBLIC_AGENT_MAX_TOKENS: int = 900
    PUBLIC_AGENT_TIMEOUT_SECONDS: float = 25.0

    # The face and voice. Anam's own AI stays off: it only speaks our answers.
    ANAM_API_KEY: str = ""
    ANAM_AVATAR_ID: str = ""
    ANAM_VOICE_ID: str = ""
    # Optional, such as cara-4-latest; empty uses Anam's default for the avatar.
    ANAM_AVATAR_MODEL: str = ""
    ANAM_API_URL: str = "https://api.anam.ai"
    # One video chat lasts at most this long; Anam ends it.
    ANAM_MAX_SESSION_SECONDS: int = 300
    # Video minutes allowed per day across all visitors; the backend counts them.
    PUBLIC_AGENT_DAILY_VIDEO_MINUTES: int = 30

    LOG_LEVEL: str = "INFO"

    def chat_ready(self) -> bool:
        return self.PUBLIC_AGENT_ENABLED and bool(self.PUBLIC_AGENT_GROQ_API_KEY.strip()) and bool(self.INTERNAL_KEY.strip())

    def video_ready(self) -> bool:
        return self.chat_ready() and all(v.strip() for v in (self.ANAM_API_KEY, self.ANAM_AVATAR_ID, self.ANAM_VOICE_ID))

    # One .env feeds every service, so keys meant for others must be ignored.
    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True, extra="ignore")


settings = Settings()
