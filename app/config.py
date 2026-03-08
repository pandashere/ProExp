from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "ProExp"
    app_env: str = "dev"
    tenant_id: str = "default"
    default_project_id: str = "p1"
    database_url: str = "sqlite:///./memory.db"
    database_enable_pgvector: bool = True

    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_api_key: str | None = None
    llm_model: str = "qwen3.5-35b-a3b"
    llm_timeout_seconds: int = 40

    embedding_base_url: str | None = None
    embedding_api_key: str | None = None
    embedding_model: str = "text-embedding-v4"
    embedding_timeout_seconds: int = 20
    embedding_dimension: int = 1024

    similarity_threshold: float = 0.82
    retrieval_min_score: float = 0.0
    retrieval_half_life_days: int = 90
    retrieve_top_k_default: int = 5
    max_context_messages: int = 20
    visibility_scope_mode: str = "private+group+shared"

    auth_enabled: bool = False
    auth_api_keys: str | None = None
    auth_exempt_paths: str = "/health,/v1/ui-config,/v1/auth/register,/v1/auth/login,/v1/auth/logout,/v1/auth/session"
    admin_auth_enabled: bool = True
    admin_api_keys: str | None = None
    user_session_ttl_hours: int = 168

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def effective_embedding_base_url(self) -> str:
        return self.embedding_base_url or self.llm_base_url

    @property
    def effective_embedding_api_key(self) -> str | None:
        return self.embedding_api_key or self.llm_api_key

    @property
    def auth_api_key_set(self) -> set[str]:
        if not self.auth_api_keys:
            return set()
        return {item.strip() for item in self.auth_api_keys.split(",") if item.strip()}

    @property
    def auth_exempt_path_set(self) -> set[str]:
        return {item.strip() for item in self.auth_exempt_paths.split(",") if item.strip()}

    @property
    def admin_api_key_set(self) -> set[str]:
        if not self.admin_api_keys:
            return set()
        return {item.strip() for item in self.admin_api_keys.split(",") if item.strip()}

    @property
    def visible_scopes(self) -> set[str]:
        raw = self.visibility_scope_mode.lower()
        if raw == "private":
            return {"private"}
        if raw in {"private+group", "group"}:
            return {"private", "group"}
        if raw in {"private+group+shared", "all", "shared"}:
            return {"private", "group", "shared"}
        return {"private", "group", "shared"}

    @model_validator(mode="after")
    def validate_admin_api_keys(self) -> "Settings":
        if self.app_env.lower() != "prod":
            return self

        keys = self.admin_api_key_set
        if not keys or keys == {"admin-change-me"}:
            raise ValueError("admin_api_keys must be explicitly configured in prod")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
