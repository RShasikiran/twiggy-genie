from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]
DATA_DIR = ROOT_DIR / "data"
FRONTEND_DIST_DIR = ROOT_DIR / "frontend" / "dist"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "Twiggy Genie"
    app_secret_key: str = "dev-only-change-me-twiggy-genie-secret-key-2026"
    access_token_expire_minutes: int = 1440
    confirmation_expire_seconds: int = 600
    order_stage_seconds: int = 25
    high_value_threshold_inr: float = 2000.0

    # Database
    database_url: str = f"sqlite:///{(ROOT_DIR / 'twiggy_genie.db').as_posix()}"

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # LLM Provider
    llm_provider: str = "auto"  # auto | gemini | openai | anthropic | deterministic
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-3-5-sonnet-20241022"

    # Demo seeding & simulator
    seed_demo_users: bool = True
    demo_user_password: str = "TwiggyDemo123!"
    enable_order_simulator: bool = True

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def normalized_database_url(self) -> str:
        # Render / Heroku sometimes supply postgres:// which SQLAlchemy 2.x expects as postgresql+psycopg://
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql://") and "+psycopg" not in url:
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
