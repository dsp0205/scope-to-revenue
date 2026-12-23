"""Application settings loaded from environment variables / repo-root .env."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_DIR = REPO_ROOT / "backend" / "fixtures"
DEFAULT_DEV_OWNER_KEY = "dev-owner-key"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql://postgres:postgres@127.0.0.1:55432/scope_to_revenue"

    # Owner access. Owner API endpoints require "Authorization: Bearer <key>".
    # The Next.js server holds this key server-side and never exposes it to the browser.
    owner_access_key: str = DEFAULT_DEV_OWNER_KEY
    owner_email: str = "owner@scope-to-revenue.example"
    owner_name: str = "Studio Owner"
    session_secret: str | None = None

    # Email ingress. "console" is the local draft-only stub.
    email_provider: Literal["console", "agentmail", "resend"] = "console"
    agentmail_api_key: str | None = None
    agentmail_inbox_id: str | None = None
    agentmail_webhook_secret: str | None = None
    resend_api_key: str | None = None
    resend_webhook_secret: str | None = None

    # Extraction. When llm_model is empty the deterministic demo extractor is used.
    llm_model: str | None = None
    llm_daily_spend_cap_usd: Decimal = Field(default=Decimal("1.00"), ge=0)
    llm_max_output_tokens: int = Field(default=1500, ge=100, le=16000)
    # Conservative fallback pricing used only when the provider does not report cost.
    llm_input_usd_per_million: Decimal = Field(default=Decimal("3.00"), ge=0)
    llm_output_usd_per_million: Decimal = Field(default=Decimal("15.00"), ge=0)

    # Durable 48-hour follow-up. DBOS uses a separate system database/schema.
    reminder_delay_seconds: int = Field(default=48 * 3600, ge=0)
    dbos_enabled: bool = False
    dbos_system_database_url: str | None = None
    dbos_system_schema: str = "dbos_system"

    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    demo_client_slug: str = "northstar-coffee"
    agency_name: str = "Scope & Ledger Studio"
    agency_from_email: str = "studio@scope-to-revenue.example"

    # Public playground rate limit (per client IP, sliding window).
    playground_rate_limit: int = Field(default=20, ge=1, le=1000)
    playground_rate_window_seconds: int = Field(default=60, ge=1)

    @field_validator("database_url", "dbos_system_database_url", mode="before")
    @classmethod
    def _strip_pasted_control_chars(cls, value: object) -> object:
        # Env values pasted through dashboards/terminals can acquire a stray
        # newline; libpq then fails with "database \"postgre<newline>s\" does not exist".
        if isinstance(value, str):
            return value.translate({ord(ch): None for ch in "\r\n\t"}).strip()
        return value

    # Fallback poller (when DBOS is disabled) checks for due follow-ups.
    reminder_poll_seconds: int = Field(default=15, ge=1)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def use_llm(self) -> bool:
        return bool(self.llm_model and self.llm_model.strip())

    @property
    def is_production(self) -> bool:
        return self.app_env == "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
