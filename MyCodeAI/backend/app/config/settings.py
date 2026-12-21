from functools import lru_cache
from pathlib import Path
from typing import List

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
    log_level: str = "INFO"
    auto_migrate: bool = True
    pre_migrate_backup_keep: int = 5
    backend_host: str = "127.0.0.1"
    allowed_hosts: str = "localhost,127.0.0.1,[::1]"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # LLM settings
    llm_provider: str = "mock"
    llm_model: str = "gpt-4o-mini"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_temperature: float = 0.2
    llm_max_tokens: int = 2048
    llm_timeout_seconds: int = 60
    llm_ollama_think: bool = False

    # Web search settings
    web_search_enabled: bool = True
    web_search_provider: str = "duckduckgo"
    web_search_backends: str = "bing,yahoo,duckduckgo"
    web_search_max_results: int = 5
    web_search_timeout_seconds: int = 10

    # RAG embedding settings
    rag_chroma_dir: str = str(Path(__file__).resolve().parents[3] / "data" / "chroma")
    rag_embedding_base_url: str = "http://localhost:11434"
    rag_embedding_model: str = "all-minilm"
    rag_embedding_timeout_seconds: int = 30
    rag_embedding_batch_size: int = 16
    rag_top_k: int = 5
    rag_max_distance: float = 0.72
    rag_max_context_chars: int = 4000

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
