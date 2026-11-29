from uuid import UUID

from pydantic import BaseModel, ConfigDict

from careeros_analytics.application.ports import LifecycleStore
from careeros_analytics.domain.lifecycle import Observation, RecommendationObserved


class Actor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant_id: UUID
    account_id: UUID
    scopes: frozenset[str]


class Forbidden(Exception):
    pass


class IngestLifecycle:
    def __init__(self, store: LifecycleStore) -> None:
        self._store = store

    def record(self, actor: Actor, observation: Observation) -> bool:
        scope = (
            "analytics:recommendations:ingest"
            if isinstance(observation, RecommendationObserved)
            else "analytics:applications:ingest"
        )
        if (
            scope not in actor.scopes
            or observation.tenant_id != actor.tenant_id
            or observation.account_id != actor.account_id
        ):
            raise Forbidden
        return self._store.record(observation)
