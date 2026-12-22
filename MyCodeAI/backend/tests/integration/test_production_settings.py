import pytest
from pydantic import ValidationError

from backend.app.config.settings import Settings

VALID_SECRET = "a" * 32


def test_local_default_without_redis_and_wildcard_proxy():
    s = Settings(jwt_secret=VALID_SECRET, _env_file=None)
    assert s.deployment_mode == "local"
    assert s.redis_enabled is False
    assert s.trusted_proxy_ips == "127.0.0.1"
    assert s.ready_ollama_timeout_seconds == 2.0
    assert s.ready_ollama_cache_seconds == 10

    s_wild = Settings(jwt_secret=VALID_SECRET, trusted_proxy_ips="*", _env_file=None)
    assert s_wild.trusted_proxy_ips == "*"


def test_production_single_and_multi_modes():
    s_single = Settings(
        deployment_mode="production_single",
        jwt_secret=VALID_SECRET,
        redis_enabled=False,
        database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
        chroma_mode="server",
        _env_file=None,
    )
    assert s_single.deployment_mode == "production_single"

    s_multi = Settings(
        deployment_mode="production_multi",
        jwt_secret=VALID_SECRET,
        redis_enabled=True,
        redis_url="redis://localhost:6379/0",
        database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
        chroma_mode="server",
        _env_file=None,
    )
    assert s_multi.deployment_mode == "production_multi"

    with pytest.raises(ValidationError, match="REDIS_ENABLED=true"):
        Settings(
            deployment_mode="production_multi",
            jwt_secret=VALID_SECRET,
            redis_enabled=False,
            _env_file=None,
        )

    with pytest.raises(ValidationError):
        Settings(deployment_mode="unknown_mode", jwt_secret=VALID_SECRET, _env_file=None)

    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        Settings(deployment_mode="production_single", jwt_secret="short", _env_file=None)

    with pytest.raises(ValidationError, match="ALLOW_INSECURE_DEV_JWT=true is prohibited"):
        Settings(
            deployment_mode="production_single",
            jwt_secret=VALID_SECRET,
            allow_insecure_dev_jwt=True,
            _env_file=None,
        )

    with pytest.raises(ValidationError, match="ALLOW_INSECURE_DEV_JWT=true is prohibited"):
        Settings(
            deployment_mode="production_multi",
            jwt_secret=VALID_SECRET,
            redis_enabled=True,
            redis_url="redis://localhost:6379/0",
            allow_insecure_dev_jwt=True,
            _env_file=None,
        )

    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        Settings(
            deployment_mode="production_multi",
            jwt_secret="short",
            redis_enabled=True,
            redis_url="redis://localhost:6379/0",
            _env_file=None,
        )

    s_local_dev = Settings(
        deployment_mode="local",
        jwt_secret="short",
        allow_insecure_dev_jwt=True,
        _env_file=None,
    )
    assert s_local_dev.effective_jwt_secret() == "short"


def test_trusted_proxy_validation():
    with pytest.raises(ValidationError, match="Wildcard"):
        Settings(
            deployment_mode="production_single",
            jwt_secret=VALID_SECRET,
            trusted_proxy_ips="*",
            _env_file=None,
        )

    with pytest.raises(ValidationError, match="Invalid TRUSTED_PROXY_IPS"):
        Settings(jwt_secret=VALID_SECRET, trusted_proxy_ips="not-an-ip", _env_file=None)

    s_ok = Settings(
        deployment_mode="production_single",
        jwt_secret=VALID_SECRET,
        trusted_proxy_ips="10.0.0.1, 192.168.1.0/24",
        database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
        chroma_mode="server",
        _env_file=None,
    )
    assert "10.0.0.1" in s_ok.trusted_proxy_ips


def test_readiness_timeout_and_cache_validation():
    with pytest.raises(ValidationError, match="READY_OLLAMA_TIMEOUT_SECONDS"):
        Settings(jwt_secret=VALID_SECRET, ready_ollama_timeout_seconds=0, _env_file=None)
    with pytest.raises(ValidationError, match="READY_OLLAMA_TIMEOUT_SECONDS"):
        Settings(jwt_secret=VALID_SECRET, ready_ollama_timeout_seconds=31.0, _env_file=None)
    with pytest.raises(ValidationError, match="READY_OLLAMA_CACHE_SECONDS"):
        Settings(jwt_secret=VALID_SECRET, ready_ollama_cache_seconds=-1, _env_file=None)
    with pytest.raises(ValidationError, match="READY_OLLAMA_CACHE_SECONDS"):
        Settings(jwt_secret=VALID_SECRET, ready_ollama_cache_seconds=301, _env_file=None)


def test_redis_url_validation_when_enabled() -> None:
    # 1. Empty URL rejected when Redis enabled
    with pytest.raises(ValueError, match="REDIS_URL must not be empty"):
        Settings(
            deployment_mode="local",
            allow_insecure_dev_jwt=True,
            redis_enabled=True,
            redis_url="",
        )

    # 2. Whitespace-only URL rejected when Redis enabled
    with pytest.raises(ValueError, match="REDIS_URL must not be empty"):
        Settings(
            deployment_mode="local",
            allow_insecure_dev_jwt=True,
            redis_enabled=True,
            redis_url="   ",
        )

    # 3. Unsupported scheme rejected
    with pytest.raises(ValueError, match="redis:// or rediss://"):
        Settings(
            deployment_mode="local",
            allow_insecure_dev_jwt=True,
            redis_enabled=True,
            redis_url="http://localhost:6379",
        )

    # 4. Missing hostname rejected
    with pytest.raises(ValueError, match="redis:// or rediss://"):
        Settings(
            deployment_mode="local",
            allow_insecure_dev_jwt=True,
            redis_enabled=True,
            redis_url="redis:///0",
        )

    # 5. Valid redis:// URL accepted
    s_plain = Settings(
        deployment_mode="local",
        allow_insecure_dev_jwt=True,
        redis_enabled=True,
        redis_url="redis://localhost:6379",
    )
    assert s_plain.redis_url == "redis://localhost:6379"

    # 6. Valid rediss:// URL accepted
    s_tls = Settings(
        deployment_mode="production_single",
        jwt_secret="x" * 32,
        redis_enabled=True,
        redis_url="rediss://localhost:6380",
        database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
        chroma_mode="server",
    )
    assert s_tls.redis_url == "rediss://localhost:6380"

    # 7. URLs with credentials accepted; invalid credentialed URLs do not leak secrets
    s_creds = Settings(
        deployment_mode="production_multi",
        jwt_secret="x" * 32,
        redis_enabled=True,
        redis_url="rediss://user:supersecret@redis.example.com:6380/0",
        database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
        chroma_mode="server",
    )
    assert s_creds.redis_enabled is True

    with pytest.raises(ValueError) as exc_info:
        Settings(
            deployment_mode="local",
            allow_insecure_dev_jwt=True,
            redis_enabled=True,
            redis_url="http://user:supersecret@localhost:6379",
        )
    assert "supersecret" not in str(exc_info.value)

    # 8. Redis-disabled local accepts empty default URL
    s_local = Settings(deployment_mode="local", allow_insecure_dev_jwt=True)
    assert s_local.redis_enabled is False
    assert s_local.redis_url == ""

    # 9. Redis-disabled production_single remains unchanged
    s_prod_single = Settings(
        deployment_mode="production_single",
        jwt_secret="x" * 32,
        redis_enabled=False,
        redis_url="",
        database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
        chroma_mode="server",
    )
    assert s_prod_single.redis_enabled is False

    # 10. production_multi without Redis remains rejected
    with pytest.raises(ValueError, match="REDIS_ENABLED=true is required"):
        Settings(
            deployment_mode="production_multi",
            jwt_secret="x" * 32,
            redis_enabled=False,
        )


def test_postgresql_and_chroma_server_validation() -> None:
    # Local defaults: SQLite + embedded ChromaDB
    s_local = Settings(deployment_mode="local", allow_insecure_dev_jwt=True, _env_file=None)
    assert s_local.chroma_mode == "embedded"
    assert s_local.chroma_host == "localhost"
    assert s_local.chroma_port == 8000
    assert s_local.chroma_ssl is False

    # SQLite local configuration
    s_sqlite = Settings(
        deployment_mode="local",
        allow_insecure_dev_jwt=True,
        database_url="sqlite:///./data/test.db",
        _env_file=None,
    )
    assert s_sqlite.database_url == "sqlite:///./data/test.db"

    # Invalid/unsupported database scheme rejected without leaking URL
    with pytest.raises(ValueError, match="Unsupported DATABASE_URL scheme") as exc_db:
        Settings(
            deployment_mode="local",
            allow_insecure_dev_jwt=True,
            database_url="mysql://user:secretpw@localhost:3306/db",
            _env_file=None,
        )
    assert "secretpw" not in str(exc_db.value)

    # Production multi rejects SQLite
    with pytest.raises(ValueError, match="postgresql\\+psycopg://"):
        Settings(
            deployment_mode="production_multi",
            jwt_secret=VALID_SECRET,
            redis_enabled=True,
            redis_url="redis://localhost:6379/0",
            database_url="sqlite:///./data/mycodeai.db",
            chroma_mode="server",
            _env_file=None,
        )

    # Production multi rejects embedded ChromaDB
    with pytest.raises(ValueError, match="CHROMA_MODE=server"):
        Settings(
            deployment_mode="production_multi",
            jwt_secret=VALID_SECRET,
            redis_enabled=True,
            redis_url="redis://localhost:6379/0",
            database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
            chroma_mode="embedded",
            _env_file=None,
        )

    # Missing ChromaDB host rejected
    with pytest.raises(ValueError, match="CHROMA_HOST must not be empty"):
        Settings(
            deployment_mode="production_multi",
            jwt_secret=VALID_SECRET,
            redis_enabled=True,
            redis_url="redis://localhost:6379/0",
            database_url="postgresql+psycopg://user:pass@localhost:5432/mycodeai",
            chroma_mode="server",
            chroma_host="   ",
            _env_file=None,
        )

    # Invalid ChromaDB port rejected
    with pytest.raises(ValueError, match="CHROMA_PORT must be between 1 and 65535"):
        Settings(
            deployment_mode="local",
            allow_insecure_dev_jwt=True,
            chroma_port=70000,
            _env_file=None,
        )

    # Production multi accepts valid PostgreSQL + ChromaDB server
    s_valid = Settings(
        deployment_mode="production_multi",
        jwt_secret=VALID_SECRET,
        redis_enabled=True,
        redis_url="redis://localhost:6379/0",
        database_url="postgresql+psycopg://user:pass@db.internal:5432/mycodeai",
        chroma_mode="server",
        chroma_host="chroma.internal",
        chroma_port=8443,
        chroma_ssl=True,
        chroma_auth_token="chroma-secret-token",
        _env_file=None,
    )
    assert s_valid.chroma_mode == "server"
    assert s_valid.chroma_ssl is True
