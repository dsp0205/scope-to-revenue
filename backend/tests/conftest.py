"""Shared pytest fixtures: ephemeral Docker Postgres, seeded per test, app client."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Iterator
from datetime import date
from datetime import time as dtime
from pathlib import Path
from uuid import UUID

import psycopg

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")

import pytest
from fastapi.testclient import TestClient

from scope_to_revenue.app import create_app
from scope_to_revenue.config import Settings
from scope_to_revenue.pipeline import Pipeline
from scope_to_revenue.repository import Repository
from scope_to_revenue.schemas import Clause, Client, ContractPolicy, RateCardItem

REPO_ROOT = Path(__file__).resolve().parents[2]
SUPABASE_DIR = REPO_ROOT / "supabase"
SEED_SQL = (SUPABASE_DIR / "seed.sql").read_text(encoding="utf-8")
TEST_CONTAINER = "scope-to-revenue-pytest-pg"
TEST_PORT = 55433
TEST_DB = "scope_to_revenue_test"
OWNER_KEY = "test-owner-key-1234567890"


def _run(
    args: list[str], *, check: bool = True, input_bytes: bytes | None = None
) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(args, check=False, capture_output=True, input=input_bytes)
    if check and result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        stdout = result.stdout.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(args)}\n"
            f"stdout: {stdout}\nstderr: {stderr}"
        )
    return result


@pytest.fixture(scope="session")
def test_db_url() -> Iterator[str]:
    docker_check = _run(["docker", "info"], check=False)
    if docker_check.returncode != 0:
        pytest.fail("Docker is required for integration tests (start Docker Desktop)")

    _run(["docker", "rm", "-f", TEST_CONTAINER], check=False)
    _run(
        [
            "docker",
            "run",
            "-d",
            "--name",
            TEST_CONTAINER,
            "-e",
            "POSTGRES_PASSWORD=postgres",
            "-e",
            f"POSTGRES_DB={TEST_DB}",
            "-p",
            f"{TEST_PORT}:5432",
            "postgres:17-alpine",
        ]
    )
    try:
        # The official image briefly starts a temporary server during initdb, so
        # pg_isready can succeed and then the server restarts underneath us. Probe
        # with an actual query and keep retrying until the final server answers.
        ready = False
        for _ in range(60):
            probe = _run(
                [
                    "docker",
                    "exec",
                    TEST_CONTAINER,
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    TEST_DB,
                    "-c",
                    "select 1",
                ],
                check=False,
            )
            if probe.returncode == 0:
                ready = True
                break
            time.sleep(1)
        if not ready:
            pytest.fail("Postgres test container did not become ready")

        _run(["docker", "exec", TEST_CONTAINER, "rm", "-rf", "/work"], check=False)
        _run(["docker", "cp", str(SUPABASE_DIR), f"{TEST_CONTAINER}:/work"])

        for migration in sorted((SUPABASE_DIR / "migrations").glob("*.sql")):
            _run(
                [
                    "docker",
                    "exec",
                    TEST_CONTAINER,
                    "psql",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-U",
                    "postgres",
                    "-d",
                    TEST_DB,
                    "-f",
                    f"/work/migrations/{migration.name}",
                ]
            )
        _run(
            [
                "docker",
                "exec",
                TEST_CONTAINER,
                "psql",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "postgres",
                "-d",
                "postgres",
                "-c",
                "create database dbos_system;",
            ]
        )
        yield f"postgresql://postgres:postgres@127.0.0.1:{TEST_PORT}/{TEST_DB}"
    finally:
        _run(["docker", "rm", "-f", TEST_CONTAINER], check=False)


@pytest.fixture(scope="session")
def dbos_system_db_url(test_db_url: str) -> str:
    del test_db_url
    return f"postgresql://postgres:postgres@127.0.0.1:{TEST_PORT}/dbos_system"


@pytest.fixture
def clean_db(test_db_url: str) -> Iterator[str]:
    """Reset dynamic tables and re-apply the idempotent seed before each test."""
    conn = psycopg.connect(test_db_url, autocommit=True)
    try:
        conn.execute(
            "truncate table public.revenue_log, public.scope_request_items, "
            "public.scope_requests, public.inbound_emails, public.llm_spend_log "
            "restart identity cascade"
        )
        conn.execute(SEED_SQL)
    finally:
        conn.close()
    yield test_db_url


@pytest.fixture
def settings(clean_db: str) -> Settings:
    return Settings(
        app_env="test",
        database_url=clean_db,
        owner_access_key=OWNER_KEY,
        llm_model=None,
        email_provider="console",
        reminder_poll_seconds=3600,
        playground_rate_limit=1000,
        reminder_delay_seconds=48 * 3600,
    )


@pytest.fixture
def repo(clean_db: str) -> Repository:
    return Repository(clean_db)


@pytest.fixture
def pipeline(settings: Settings, repo: Repository) -> Pipeline:
    from scope_to_revenue.extraction import StubExtractor

    return Pipeline(repo, StubExtractor(), settings=settings)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {OWNER_KEY}"}


# ---------------------------------------------------------------------------
# Pure unit fixtures (no database)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def client_id() -> UUID:
    return UUID("00000000-0000-4000-8000-000000000101")


@pytest.fixture(scope="session")
def contract(client_id: UUID) -> ContractPolicy:
    return ContractPolicy(
        id=UUID("00000000-0000-4000-8000-000000000201"),
        client_id=client_id,
        title="Northstar Coffee - Monthly Brand & Web Retainer",
        status="active",
        signed_on=date(2026, 1, 15),
        signatory_name="Maya Lindqvist",
        signatory_email="maya@northstarcoffee.example",
        timezone="America/New_York",
        business_hours_start=dtime(9, 0),
        business_hours_end=dtime(17, 0),
        rush_threshold_business_hours=48,
        rush_fee_bps=2500,
    )


@pytest.fixture(scope="session")
def demo_client(client_id: UUID) -> Client:
    return Client(
        id=client_id,
        slug="northstar-coffee",
        name="Northstar Coffee",
        primary_contact_name="Maya Lindqvist",
        primary_contact_email="maya@northstarcoffee.example",
        billing_email="billing@northstarcoffee.example",
        is_demo=True,
    )


@pytest.fixture(scope="session")
def clauses(contract: ContractPolicy) -> list[Clause]:
    return [
        Clause(
            id=UUID(int=301),
            contract_id=contract.id,
            ref="1.1",
            heading="Services Included",
            body="The monthly retainer includes brand strategy and twelve social media posts.",
            category="in_scope",
            sort_order=10,
        ),
        Clause(
            id=UUID(int=302),
            contract_id=contract.id,
            ref="2.1",
            heading="Out-of-Scope Work",
            body="Any request that is not expressly listed in Section 1.1 is out of scope.",
            category="out_of_scope",
            sort_order=20,
        ),
        Clause(
            id=UUID(int=303),
            contract_id=contract.id,
            ref="2.2",
            heading="Add-On Rate Card and Rush Fee",
            body="Out-of-scope add-ons are billed at the current add-on rate card.",
            category="out_of_scope",
            sort_order=30,
        ),
        Clause(
            id=UUID(int=304),
            contract_id=contract.id,
            ref="2.3",
            heading="Explicitly Not Included",
            body="The retainer does not include new landing pages.",
            category="not_included",
            sort_order=40,
        ),
        Clause(
            id=UUID(int=305),
            contract_id=contract.id,
            ref="5.1",
            heading="Authorized Contact",
            body="Only Maya Lindqvist may request changes.",
            category="process",
            sort_order=50,
        ),
    ]


@pytest.fixture(scope="session")
def rate_card() -> list[RateCardItem]:
    return [
        RateCardItem(
            id=UUID(int=401),
            sku="LANDING-PAGE",
            name="Landing Page",
            description="Campaign landing page",
            unit="page",
            unit_price_cents=35000,
            currency="USD",
            rush_eligible=True,
            active=True,
        ),
        RateCardItem(
            id=UUID(int=402),
            sku="MAILCHIMP-SETUP",
            name="Mailchimp Setup",
            description="Mailchimp setup",
            unit="setup",
            unit_price_cents=45000,
            currency="USD",
            rush_eligible=True,
            active=True,
        ),
    ]
