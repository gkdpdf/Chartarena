"""Application configuration, loaded from environment variables (prefix CA_)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CA_", env_file=".env", extra="ignore")

    app_name: str = "ChartArena"
    environment: str = "development"
    # SQLite works for local development and tests; Docker Compose uses PostgreSQL.
    database_url: str = f"sqlite:///{BASE_DIR / 'data' / 'chartarena.db'}"
    data_dir: Path = BASE_DIR / "data"
    # "local" (Parquet files on disk), "db" (Parquet blobs inside the database — use on
    # hosts without a persistent disk) or "s3" (requires boto3 and the CA_S3_* settings)
    storage_backend: str = "local"
    s3_bucket: str | None = None
    s3_prefix: str = "datasets/"

    jwt_secret: str = "dev-only-insecure-secret-change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expiry_minutes: int = 60 * 24 * 7

    admin_email: str = "admin@example.com"
    admin_password: str = "admin12345"
    admin_username: str = "admin"

    cors_origins: str = "http://localhost:3000"
    # Optional regex for extra allowed origins, e.g. Vercel preview deployments:
    # ^https://chartarena-[a-z0-9-]+\.vercel\.app$
    cors_origin_regex: str | None = None
    # Number of trusted reverse proxies in front of the API. The client IP used for rate
    # limiting is the N-th entry from the right of X-Forwarded-For (0 = ignore header).
    proxy_hops: int = 1

    # Rate limiting (requests per window per client per bucket)
    rate_limit_enabled: bool = True
    rate_limit_auth_per_minute: int = 20
    rate_limit_game_per_minute: int = 60
    rate_limit_default_per_minute: int = 240
    rate_limit_backtest_per_minute: int = 20

    # Seed synthetic demo data automatically when the database has no datasets.
    auto_seed_demo: bool = True
    # Run bootstrap (seeding, feature backfill) in a background thread so the server
    # binds its port immediately — needed on slow hosts with start-up port checks.
    bootstrap_in_background: bool = False
    scoring_version: str = "1.0.0"


    @field_validator("database_url")
    @classmethod
    def _driver(cls, v: str) -> str:
        # Hosted Postgres providers (Neon, Render, Heroku) hand out postgres:// URLs;
        # SQLAlchemy needs the psycopg (v3) driver spelled out.
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    def check_production(self) -> None:
        if self.environment != "production":
            return
        problems = []
        if self.jwt_secret.startswith("dev-only") or len(self.jwt_secret) < 32:
            problems.append("CA_JWT_SECRET must be set to a random string of at least 32 characters")
        if self.admin_password in ("admin12345", "") or len(self.admin_password) < 10:
            problems.append("CA_ADMIN_PASSWORD must be set to a strong password (10+ characters)")
        if self.database_url.startswith("sqlite"):
            problems.append("CA_DATABASE_URL must point to PostgreSQL in production")
        if problems:
            raise RuntimeError("Refusing to start in production: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
