import ipaddress
import re
from functools import lru_cache
from pathlib import Path
from typing import List, Literal
from urllib.parse import urlparse

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=(
            str(PROJECT_ROOT / "backend" / ".env"),
            str(PROJECT_ROOT / ".env"),
        ),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "MyCodeAI"
    app_env: str = "development"
    deployment_mode: Literal["local", "production_single", "production_multi"] = "local"
    log_level: str = "INFO"
    auto_migrate: bool = True
    pre_migrate_backup_keep: int = 5
    redis_enabled: bool = False
    redis_url: str = ""
    trusted_proxy_ips: str = "127.0.0.1"
    ready_ollama_timeout_seconds: float = 2.0
    ready_ollama_cache_seconds: int = 10

    @field_validator("ready_ollama_timeout_seconds")
    @classmethod
    def _validate_ready_ollama_timeout(cls, v: float) -> float:
        if v <= 0 or v > 30.0:
            raise ValueError("READY_OLLAMA_TIMEOUT_SECONDS must be > 0 and <= 30.0.")
        return v

    @field_validator("ready_ollama_cache_seconds")
    @classmethod
    def _validate_ready_ollama_cache(cls, v: int) -> int:
        if v < 0 or v > 300:
            raise ValueError("READY_OLLAMA_CACHE_SECONDS must be >= 0 and <= 300.")
        return v

    @field_validator("chroma_port")
    @classmethod
    def _validate_chroma_port(cls, v: int) -> int:
        if v < 1 or v > 65535:
            raise ValueError("CHROMA_PORT must be between 1 and 65535.")
        return v

    @field_validator("rag_max_upload_bytes", "rag_max_documents_per_user", "rag_max_total_bytes_per_user")
    @classmethod
    def _validate_positive_rag_quota(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("RAG quota settings must be positive integers.")
        return v

    @model_validator(mode="after")
    def _validate_deployment_and_proxy(self) -> "Settings":
        is_prod = self.deployment_mode in {"production_single", "production_multi"} or (
            self.app_env.lower() == "production"
        )
        if self.deployment_mode == "production_multi" and not self.redis_enabled:
            raise ValueError("REDIS_ENABLED=true is required when DEPLOYMENT_MODE=production_multi.")

        if self.redis_enabled:
            cleaned_redis_url = self.redis_url.strip()
            if not cleaned_redis_url:
                raise ValueError("REDIS_URL must not be empty when REDIS_ENABLED=true.")
            parsed_redis = urlparse(cleaned_redis_url)
            if parsed_redis.scheme not in {"redis", "rediss"} or not parsed_redis.hostname:
                raise ValueError(
                    "REDIS_URL must use redis:// or rediss:// scheme with a valid hostname."
                )

        entries = [p.strip() for p in self.trusted_proxy_ips.split(",") if p.strip()]
        if not entries:
            raise ValueError("TRUSTED_PROXY_IPS must not be empty.")
        for entry in entries:
            if entry == "*":
                if is_prod:
                    raise ValueError("Wildcard TRUSTED_PROXY_IPS='*' is forbidden in production.")
                continue
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(f"Invalid TRUSTED_PROXY_IPS entry: {entry!r}") from exc

        if self.deployment_mode in {"production_single", "production_multi"}:
            if self.allow_insecure_dev_jwt:
                raise ValueError(
                    "ALLOW_INSECURE_DEV_JWT=true is prohibited in production deployment modes."
                )
            self.effective_jwt_secret()
            if not self.database_url.strip().startswith("postgresql+psycopg://"):
                raise ValueError(
                    "DATABASE_URL must use postgresql+psycopg:// in production deployment modes."
                )
            if self.chroma_mode != "server":
                raise ValueError(
                    "CHROMA_MODE=server is required in production deployment modes."
                )

        cleaned_db_url = self.database_url.strip()
        if cleaned_db_url and not (
            cleaned_db_url.startswith("sqlite:///")
            or cleaned_db_url.startswith("postgresql+psycopg://")
        ):
            raise ValueError(
                "Unsupported DATABASE_URL scheme; use sqlite:/// or postgresql+psycopg://."
            )

        if self.chroma_mode == "server" and not self.chroma_host.strip():
            raise ValueError("CHROMA_HOST must not be empty when CHROMA_MODE=server.")

        if (
            self.deployment_mode in {"production_single", "production_multi"}
            and self.chroma_mode == "server"
            and not self.chroma_allow_public
        ):
            host = self.chroma_host.strip().lower()
            is_local = host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".internal") or host.endswith(".local")
            if not is_local:
                try:
                    ip = ipaddress.ip_address(host)
                    is_local = ip.is_private or ip.is_loopback
                except ValueError:
                    is_local = False
            if not is_local:
                raise ValueError(
                    "Public CHROMA_HOST requires CHROMA_ALLOW_PUBLIC=true acknowledgement."
                )

        if self.cookie_samesite == "none" and self.cookie_secure is not True:
            raise ValueError(
                "COOKIE_SECURE=true is required when COOKIE_SAMESITE=none."
            )

        has_cf_id = bool(self.cf_access_client_id.strip())
        has_cf_secret = bool(self.cf_access_client_secret.strip())
        if has_cf_id != has_cf_secret:
            raise ValueError(
                "CF_ACCESS_CLIENT_ID and CF_ACCESS_CLIENT_SECRET must both be set or both be empty."
            )
        return self
    backend_host: str = "127.0.0.1"
    allowed_hosts: str = "localhost,127.0.0.1,[::1]"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cookie_secure: bool | None = None
    cookie_domain: str | None = None
    cf_access_client_id: str = ""
    cf_access_client_secret: str = ""
    ollama_gateway_token: str = ""
    llm_streaming: bool = True
    llm_read_timeout_seconds: float = 180.0
    chroma_allow_public: bool = False
    setup_token: str = ""
    enable_terminal: bool | None = None

    @property
    def effective_enable_terminal(self) -> bool:
        if self.enable_terminal is not None:
            return self.enable_terminal
        return self.deployment_mode == "local"

    # LLM settings
    llm_provider: str = "mock"
    llm_model: str = "gpt-4o-mini"
    llm_base_url: str = ""
    llm_temperature: float = 0.2
    llm_max_tokens: int = 2048
    llm_timeout_seconds: int = 60
    llm_ollama_think: bool = False
    llm_ollama_keep_alive: str = "10m"

    @field_validator("llm_ollama_keep_alive")
    @classmethod
    def _validate_ollama_keep_alive(cls, value: str) -> str:
        cleaned = value.strip()
        if not re.fullmatch(r"[1-9]\d*(?:ms|s|m|h)", cleaned):
            raise ValueError(
                "LLM_OLLAMA_KEEP_ALIVE must be a positive finite duration such as '10m', '30s', or '1h'."
            )
        return cleaned

    # Web search settings
    web_search_enabled: bool = True
    web_search_provider: str = "duckduckgo"
    web_search_backends: str = "bing,yahoo,duckduckgo"
    web_search_max_results: int = 5
    web_search_timeout_seconds: int = 10

    # RAG embedding settings
    rag_chroma_dir: str = str(Path(__file__).resolve().parents[3] / "data" / "chroma")
    chroma_mode: Literal["embedded", "server"] = "embedded"
    chroma_host: str = "localhost"
    chroma_port: int = 8000
    chroma_ssl: bool = False
    chroma_auth_token: str = ""
    rag_embedding_base_url: str = "http://localhost:11434"
    rag_embedding_model: str = "all-minilm"
    rag_embedding_timeout_seconds: int = 30
    rag_embedding_batch_size: int = 16
    rag_top_k: int = 5
    rag_max_distance: float = 0.72
    rag_max_context_chars: int = 4000
    rag_max_upload_bytes: int = 5 * 1024 * 1024
    rag_max_documents_per_user: int = 50
    rag_max_total_bytes_per_user: int = 50 * 1024 * 1024
    rag_reconcile_min_age_minutes: int = 10

    # Workspace security settings
    approved_workspace_roots: str = ""
    workspace_root: str = ""
    max_file_size_bytes: int = 5 * 1024 * 1024
    max_scan_depth: int = 12

    # Codex context budget settings
    codex_max_files: int = 5
    codex_max_chars_per_file: int = 4000
    codex_max_context_chars: int = 16000

    # Codex tool execution limits
    codex_max_tool_calls: int = 4
    codex_tool_timeout_seconds: int = 15
    codex_max_tool_output_chars: int = 4000

    # Terminal session limits
    terminal_max_sessions_per_user: int = 3
    terminal_max_output_chars: int = 32_768
    terminal_max_command_length: int = 512
    terminal_default_timeout_seconds: int = 60
    terminal_session_ttl_seconds: int = 1800

    @property
    def approved_root_list(self) -> List[Path]:
        raw = self.approved_workspace_roots.strip() or self.workspace_root.strip()
        return [
            Path(p.strip()).resolve()
            for p in raw.split(",")
            if p.strip()
        ]
    database_url: str = ""

    # Authentication settings
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60
    allow_registration: bool = False
    allow_insecure_dev_jwt: bool = False

    def effective_jwt_secret(self) -> str:
        if self.jwt_secret and len(self.jwt_secret) >= 32:
            return self.jwt_secret
        if self.allow_insecure_dev_jwt:
            return self.jwt_secret or "dev-only-insecure-jwt-secret-change-me-32chars"
        raise RuntimeError(
            "JWT_SECRET must be set to a strong secret (>= 32 chars)."
        )

    @property
    def allowed_host_list(self) -> List[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def prompts_dir(self) -> Path:
        return Path(__file__).resolve().parent.parent / "prompts"


@lru_cache
def get_settings() -> Settings:
    return Settings()
