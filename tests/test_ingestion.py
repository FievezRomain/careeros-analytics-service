import json
import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from os import environ
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, make_url

from careeros_analytics.adapters.http import create_app
from careeros_analytics.adapters.postgresql.migrations.runner import SqlMigrations
from careeros_analytics.adapters.postgresql.store import SqlLifecycle
from careeros_analytics.application.ingestion import Actor, IngestLifecycle
from careeros_analytics.application.reporting import ReadFunnel
from careeros_analytics.application.startup import StartAnalytics

PATH = "/v1/internal/lifecycle-events/"
OWNER = UUID(int=12)
TENANT = UUID(int=13)
MATCH_SCOPE = "analytics:recommendations:ingest"
APP_SCOPE = "analytics:applications:ingest"


class Identity:
    def verify(self, token: str) -> Actor:
        match token:
            case "fixture-recommendations":
                return Actor(account_id=OWNER, tenant_id=TENANT, scopes=frozenset({MATCH_SCOPE}))
            case "fixture-funnel":
                return Actor(
                    account_id=OWNER, tenant_id=TENANT, scopes=frozenset({"analytics:funnel:read"})
                )
            case "fixture-other-funnel":
                return Actor(
                    account_id=UUID(int=19),
                    tenant_id=TENANT,
                    scopes=frozenset({"analytics:funnel:read"}),
                )
            case "fixture-applications":
                return Actor(account_id=OWNER, tenant_id=TENANT, scopes=frozenset({APP_SCOPE}))
            case _:
                raise ValueError("Unknown fixture identity")


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    target = make_url(
        environ.get("TEST_ANALYTICS_DATABASE_URL", f"sqlite:///{tmp_path / 'analytics.db'}")
    )
    if target.get_backend_name() == "postgresql" and not (target.database or "").endswith("_test"):
        pytest.fail("Use an isolated Analytics test database")
    engine = create_engine(target, hide_parameters=True)
    try:
        yield engine
    finally:
        SqlMigrations(engine).downgrade()
        engine.dispose()


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    app = create_app(
        IngestLifecycle(SqlLifecycle(engine)),
        StartAnalytics(SqlMigrations(engine)),
        Identity(),
        engine.dispose,
        reporting=ReadFunnel(SqlLifecycle(engine)),
    )
    with TestClient(app) as client:
        yield client


def recommendation() -> dict[str, Any]:
    return {
        "specversion": "1.0",
        "id": str(UUID(int=20)),
        "source": "urn:careeros:matching-service",
        "type": "com.careeros.recommendation.created.v1",
        "time": "2026-11-29T15:30:00Z",
        "correlationid": str(UUID(int=71)),
        "datacontenttype": "application/json",
        "data": {
            "accountId": str(OWNER),
            "tenantId": str(TENANT),
            "recommendationId": str(UUID(int=80)),
            "opportunityVersionId": str(UUID(int=81)),
            "profileSnapshotId": str(UUID(int=82)),
            "criteriaVersionId": str(UUID(int=83)),
        },
    }


def test_commit_and_concurrent_replay(client: TestClient) -> None:
    body = recommendation()

    def send() -> tuple[int, str | None]:
        result = client.put(
            PATH + body["id"],
            json=body,
            headers={"Authorization": "Bearer fixture-recommendations"},
        )
        return result.status_code, result.headers.get("Idempotency-Replayed")

    with ThreadPoolExecutor(max_workers=2) as relay:
        first, second = relay.submit(send), relay.submit(send)
    results = [first.result(), second.result()]
    assert results.count((204, None)) == 1
    assert results.count((204, "true")) == 1


def test_http_contract_is_owned_and_redacted(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="careeros.analytics")
    body = recommendation()
    path = PATH + body["id"]
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ready"}
    assert client.put(path, json=body).status_code == 401
    assert (
        client.put(
            path, json=body, headers={"Authorization": "Bearer fixture-applications"}
        ).status_code
        == 403
    )
    correlation_id = str(UUID(int=43))
    headers = {
        "Authorization": "Bearer fixture-recommendations",
        "X-Correlation-ID": correlation_id,
    }
    marker = "synthetic text excluded from analytics"
    denied = client.put(
        path,
        json={**body, "data": {**body["data"], "tenantId": str(UUID(int=91)), "note": marker}},
        headers=headers,
    )
    assert denied.status_code == 403
    assert denied.headers["X-Correlation-ID"] == correlation_id
    assert denied.headers["Content-Type"] == "application/problem+json"
    assert marker not in denied.text and "fixture-recommendations" not in denied.text
    assert json.loads(caplog.records[-1].message) == {
        "service": "analytics",
        "correlationId": correlation_id,
        "status": 403,
    }
    assert marker not in caplog.text
    assert client.put(path, json=body, headers=headers).status_code == 204


def test_funnel_reads_the_authenticated_account(client: TestClient) -> None:
    body = recommendation()
    inserted = client.put(
        PATH + body["id"],
        json=body,
        headers={"Authorization": "Bearer fixture-recommendations"},
    )
    assert inserted.status_code == 204

    params = {"from": "2026-11-29", "to": "2026-11-30"}
    route = "/v1/analytics/funnel"
    assert (
        client.get(
            route, params=params, headers={"Authorization": "Bearer fixture-recommendations"}
        ).status_code
        == 403
    )
    owner = client.get(route, params=params, headers={"Authorization": "Bearer fixture-funnel"})
    assert owner.status_code == 200
    assert owner.json()["period"] == params
    assert owner.json()["counts"]["detected"] == 1
    assert body["data"]["recommendationId"] not in owner.text
    other = client.get(
        route, params=params, headers={"Authorization": "Bearer fixture-other-funnel"}
    )
    assert other.status_code == 200
    assert other.json()["counts"]["detected"] is None


def test_migration_upgrade_and_rollback(engine: Engine) -> None:
    migrations = SqlMigrations(engine)
    assert not migrations.verify()
    migrations.apply_pending()
    migrations.apply_pending()
    assert migrations.verify()
    migrations.downgrade()
    assert not migrations.verify()
    migrations.apply_pending()
    assert migrations.verify()


class IncompleteMigration:
    ran = False

    def apply_pending(self) -> None:
        self.ran = True

    def verify(self) -> bool:
        return False


def test_incomplete_schema_refuses_startup(engine: Engine) -> None:
    migrations = IncompleteMigration()
    app = create_app(
        IngestLifecycle(SqlLifecycle(engine)),
        StartAnalytics(migrations),
        Identity(),
        engine.dispose,
        reporting=ReadFunnel(SqlLifecycle(engine)),
    )
    with pytest.raises(RuntimeError, match="schema is incomplete"), TestClient(app):
        pytest.fail("Application must refuse startup")
    assert migrations.ran and not app.state.ready
