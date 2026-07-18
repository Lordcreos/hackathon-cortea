from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Cortea Investigator Agents"
    audit_api_url: str = "http://localhost:8000"

    openai_api_key: str | None = None
    openai_model: str = "gpt-5.6-luna"

    cognee_base_url: str | None = None
    cognee_api_key: str | None = None
    cognee_investigation_dataset_id: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
