from pydantic import TypeAdapter
from sqlalchemy import Engine, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from careeros_analytics.adapters.postgresql.migrations.runner import observations
from careeros_analytics.application.ports import ReplayConflict, StorageUnavailable
from careeros_analytics.domain.lifecycle import ApplicationStatusObserved, Observation

projection_type: TypeAdapter[Observation] = TypeAdapter(Observation)


class SqlLifecycle:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(self, observation: Observation) -> bool:
        c = observations.c
        owner = {
            "tenant_id": observation.tenant_id,
            "account_id": observation.account_id,
            "kind": observation.kind,
            "event_id": observation.event_id,
        }
        try:
            with self._engine.begin() as connection:
                insert = (
                    postgres_insert if connection.dialect.name == "postgresql" else sqlite_insert
                )
                inserted = connection.scalar(
                    insert(observations)
                    .values(
                        **owner,
                        subject_id=observation.subject_id,
                        position=observation.position
                        if isinstance(observation, ApplicationStatusObserved)
                        else None,
                        projection=observation.model_dump_json(),
                    )
                    .on_conflict_do_nothing()
                    .returning(c.event_id)
                )
                if inserted is not None:
                    return False
                existing = connection.scalar(select(c.projection).filter_by(**owner))
                if existing is not None and projection_type.validate_json(existing) == observation:
                    return True
                raise ReplayConflict
        except SQLAlchemyError:
            raise StorageUnavailable from None
