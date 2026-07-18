from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Cortea Fraud Auditor API"
    audit_db_path: Path = Path("../../data/audit.duckdb")
    practice_dataset_path: Path = Path("../../Uebungsdaten Muster Verpackungen")
    uploads_path: Path = Path("../../uploads")
    cors_origins: list[str] = ["http://localhost:3000"]

    openai_api_key: str | None = None
    openai_model: str | None = None

    agents_service_url: str = "http://localhost:8100"

    cognee_base_url: str | None = None
    cognee_api_key: str | None = None
    cognee_source_dataset_id: str | None = None
    cognee_investigation_dataset_id: str | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()

