import logging

import jwt
from fastapi import FastAPI
from sqlalchemy import create_engine

from careeros_analytics.adapters.http import create_app
from careeros_analytics.adapters.oidc import OidcVerifier
from careeros_analytics.adapters.postgresql.migrations.runner import SqlMigrations
from careeros_analytics.adapters.postgresql.store import SqlLifecycle
from careeros_analytics.application.ingestion import IngestLifecycle
from careeros_analytics.application.reporting import ReadFunnel
from careeros_analytics.application.startup import StartAnalytics
from careeros_analytics.settings import Settings


def create() -> FastAPI:
    config = Settings()
    logger = logging.getLogger("careeros.analytics")
    logger.setLevel(config.log_level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.propagate = False

    engine = create_engine(
        config.analytics_database_url.get_secret_value(),
        pool_pre_ping=True,
        isolation_level="READ COMMITTED",
        hide_parameters=True,
    )
    identity = OidcVerifier(
        jwt.PyJWKClient(str(config.oidc_jwks_url), timeout=5),
        str(config.oidc_issuer).rstrip("/"),
        config.oidc_audience,
    )
    store = SqlLifecycle(engine)
    return create_app(
        IngestLifecycle(store),
        StartAnalytics(SqlMigrations(engine)),
        identity,
        engine.dispose,
        reporting=ReadFunnel(store),
    )
