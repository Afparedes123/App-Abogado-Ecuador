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

    # Arquitectura Gemini 4 con pensamiento alto (HIGH / XHIGH) y fallback inteligente por tier
    GEMINI_PRIMARY_MODEL: str = "gemini-4-carbon"
    GEMINI_SECONDARY_MODEL: str = "gemini-4-neon"
    GEMINI_FAST_HIGH_MODEL: str = "gemini-4-hydrogen"
    GEMINI_EXTRACTION_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_THINKING_LEVEL: str = "high"
    GEMINI_DEEP_THINKING_LEVEL: str = "xhigh"
    GEMINI_MAX_OUTPUT_TOKENS: int = 65536

    # Alias retrocompatibles apuntando a Gemini 4
    GEMINI_MODEL: str = "gemini-4-carbon"
    GEMINI_MODEL_REASONING: str = "gemini-4-carbon"
    GEMINI_MODEL_FAST: str = "gemini-4-hydrogen"
    GEMINI_TIMEOUT_SECONDS: float = 120.0
    GEMINI_MAX_RETRIES: int = 3

    SEARCH_TIMEOUT_SECONDS: float = 18.0
    SEARCH_MAX_RETRIES: int = 3
    STAGE_TIMEOUT_SECONDS: float = 240.0

    DATABASE_URL: str = "sqlite:///./legaltech_local.db"

    LLM_PROVIDER: str = "auto"
    SEARCH_PROVIDER: str = "auto"

    CACHE_TTL_DAYS: int = 15

    # Clave maestra opcional: si está definida en .env, protege /api/v1/* con cabecera X-App-Pin
    APP_ACCESS_PIN: str = ""

    # Orígenes CORS permitidos (local + producción Vercel/Netlify/Render)
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"
    CORS_ORIGINS: str = ""
    CORS_ORIGIN_REGEX: str = r"https://.*\.onrender\.com"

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
    def sync_database_url(self) -> str:
        url = self.DATABASE_URL
        if url.startswith("sqlite+aiosqlite://"):
            return url.replace("sqlite+aiosqlite://", "sqlite://", 1)
        if url.startswith("postgresql+asyncpg://"):
            return url.replace("postgresql+asyncpg://", "postgresql://", 1)
        return url

    @property
    def allowed_origins_list(self) -> List[str]:
        merged: List[str] = []
        seen = set()
        for raw in (self.ALLOWED_ORIGINS, self.CORS_ORIGINS):
            for origin in (raw or "").split(","):
                clean = origin.strip().rstrip("/")
                if clean and clean not in seen:
                    seen.add(clean)
                    merged.append(clean)
        return merged

    @property
    def cors_origins_list(self) -> List[str]:
        return self.allowed_origins_list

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
