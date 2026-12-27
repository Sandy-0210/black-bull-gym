from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"  # "production" enables strict startup checks
    database_url: str = "sqlite:///./blackbull.db"
    cors_origins: str = "http://localhost:5180"

    # "local": this API issues tokens. "supabase": verify Supabase Auth tokens.
    auth_mode: str = "local"
    jwt_secret: str = "dev-only-secret-change-me-0123456789abcdef"
    jwt_expire_minutes: int = 480
    supabase_url: str = ""
    supabase_jwt_secret: str = ""  # only for legacy HS256 projects
    supabase_service_role_key: str = ""  # only for Storage uploads
    supabase_storage_bucket: str = "member-photos"

    # Fernet key used to encrypt WhatsApp credentials at rest
    encryption_key: str = ""

    # When true no WhatsApp request leaves the server; messages are marked SIMULATED
    whatsapp_dry_run: bool = True

    upload_dir: str = "./uploads"

    anthropic_api_key: str = ""  # enables the AI assistant
    assistant_model: str = "claude-opus-5-6"

    @field_validator("database_url")
    @classmethod
    def _clean_database_url(cls, value: str) -> str:
        # Dashboards keep pasted quotes and spaces; some hosts give the old postgres:// scheme
        value = value.strip().strip("\"'").strip()
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix):]
        return value

    def check_production(self) -> None:
        if self.app_env != "production":
            return
        problems = []
        if self.auth_mode == "local" and self.jwt_secret.startswith("dev-only"):
            problems.append("JWT_SECRET must be set")
        if not self.encryption_key:
            problems.append("ENCRYPTION_KEY must be set")
        if self.database_url.startswith("sqlite"):
            problems.append("DATABASE_URL must point to PostgreSQL")
        if problems:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
