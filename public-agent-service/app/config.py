"""Website agent configuration. Everything is off until PUBLIC_AGENT_ENABLED=true."""
from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PUBLIC_AGENT_ENABLED: bool = False
    # Shared with the backend (the deployment's ASSISTANT_INTERNAL_KEY): only the
    # backend may call this service. Empty refuses every request.
    INTERNAL_KEY: str = ""
    # How the agent introduces itself; the widget shows the same name from the backend.
    PUBLIC_AGENT_NAME: str = "Crystal"
    # What the agent is about. Spoken words that sound like it (Madrid for MedRad) are read as it.
    PUBLIC_AGENT_PRODUCT_NAME: str = "MedRad"
    # Getting to know the visitor during the chat: name, company, then email or phone, one at a time.
    PUBLIC_AGENT_LEADS: bool = True
    # Replies between two questions about the visitor; a topic once asked is never asked again.
    PUBLIC_AGENT_ASK_GAP: int = 2
    # Discovery questions (what they need) may follow up while the visitor answers them, up to this many.
    PUBLIC_AGENT_DISCOVERY_MAX: int = 3
    # After this many visitor messages without a name and email or phone, the chat is flagged
    # for a person once and the assistant mentions a representative.
    PUBLIC_AGENT_ESCALATE_AFTER: int = 10

    # The brain: an open model on Groq, through its OpenAI-compatible API.
    PUBLIC_AGENT_GROQ_API_KEY: str = ""
    PUBLIC_AGENT_BASE_URL: str = "https://api.groq.com/openai/v1"
    PUBLIC_AGENT_MODEL: str = "openai/gpt-oss-120b"
    # gpt-oss thinks before answering; "medium" follows the conversation rules better than "low", a little slower.
    # Empty sends no setting (for models that do not take one).
    PUBLIC_AGENT_REASONING_EFFORT: str = "medium"
    # Thinking plus answer. Groq counts it against the per-minute token limit before the model writes,
    # so it is kept close to what a reply needs (a cut reply is logged). Live replies used up to 280 with the old prompt; the 30-50 word rule needs far less.
    PUBLIC_AGENT_MAX_TOKENS: int = 270
    # Over the per-minute limit: wait and try again when Groq asks for a short wait, up to this many times.
    PUBLIC_AGENT_RATE_RETRIES: int = 2
    PUBLIC_AGENT_RATE_MAX_WAIT_SECONDS: float = 3.0
    PUBLIC_AGENT_TIMEOUT_SECONDS: float = 25.0

    # Knowledge base search (search_kb): a Chroma index inside this service, built from the
    # guide when the image is built. No database. Without search the agent does not answer.
    KB_INDEX_DIR: str = str(Path(__file__).resolve().parents[1] / "kb_index")
    KB_EMBED_MODEL: str = "BAAI/bge-small-en-v1.5"
    # Where the model files are; the image has them baked in. Empty: fastembed's default cache.
    KB_MODEL_DIR: str = ""
    # The cross-encoder that decides whether a piece really answers the query.
    KB_RERANK_MODEL: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    # Reranker score a piece needs to count as evidence. Set from tests/kb_golden.py.
    KB_MIN_RERANK: float = 1.0
    # At most this many guide sections go to the model per search.
    KB_MAX_SECTIONS: int = 3

    # The face and voice. Anam's own AI stays off: it only speaks our answers.
    ANAM_API_KEY: str = ""
    ANAM_AVATAR_ID: str = ""
    ANAM_VOICE_ID: str = ""
    # Optional, such as cara-4-latest; empty uses Anam's default for the avatar.
    ANAM_AVATAR_MODEL: str = ""
    ANAM_API_URL: str = "https://api.anam.ai"
    # One video chat lasts at most this long; Anam ends it.
    ANAM_MAX_SESSION_SECONDS: int = 300
    # Anam listens in this language only, so nearby talk in other languages isn't written out.
    ANAM_LANGUAGE_CODE: str = "en"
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
