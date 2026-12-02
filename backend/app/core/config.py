from functools import lru_cache
from typing import List
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "App Abogado Ecuador API"
    APP_VERSION: str = "1.1.0"

    GEMINI_API_KEY: str = ""
    TAVILY_API_KEY: str = ""

    # Modelos Gemini por capa: Pro para razonamiento complejo (Capas 3 y 5), Flash para Capa 4A/4B/4C
    GEMINI_MODEL: str = "gemini-2.5-pro"
    GEMINI_MODEL_REASONING: str = "gemini-2.5-pro"
    GEMINI_MODEL_FAST: str = "gemini-2.5-flash"
    GEMINI_TIMEOUT_SECONDS: float = 60.0
    GEMINI_MAX_RETRIES: int = 3

    DATABASE_URL: str = "sqlite:///./legaltech_local.db"

    LLM_PROVIDER: str = "auto"
    SEARCH_PROVIDER: str = "auto"

    CACHE_TTL_DAYS: int = 15

    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            return "sqlite:///./legaltech_local.db"
        value = value.strip()
        if value.startswith("postgres://"):
            return value.replace("postgres://", "postgresql://", 1)
        return value

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def use_live_llm(self) -> bool:
        if self.LLM_PROVIDER.lower() == "fallback":
            return False
        return bool(self.GEMINI_API_KEY.strip())

    @property
    def use_live_search(self) -> bool:
        if self.SEARCH_PROVIDER.lower() == "fallback":
            return False
        return bool(self.TAVILY_API_KEY.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
