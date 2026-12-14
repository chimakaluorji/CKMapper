from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # MongoDB: everything - CKMapper's records, the schemas and data being mapped, and the loads
    mongodb_url: str = "mongodb://localhost:27017"
    mongodb_db: str = "ckmapper_db"
    # LEGACY, used only by scripts/migrate_to_mongo.py to copy the old PostgreSQL (Supabase) database into MongoDB
    database_url: str = ""

    admin_email: str = "admin@admin.ca"
    admin_password: str = "password"  # development credential
    jwt_secret: str = "change-me-to-a-long-random-string"
    access_token_minutes: int = 30
    refresh_token_days: int = 7

    llm_provider: str = "openrouter"
    llm_model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    openrouter_api_key: str = ""

    frontend_origin: str = "http://localhost:5173"
    default_sample_values: int = 100
    agent_step_delay: float = 0.4  # seconds between agent steps, so the live feed is readable
    agent_workers: int = 4         # global columns scored (and LLM-reranked) in parallel


settings = Settings()

