from collections.abc import Iterable
from typing import Protocol
from uuid import UUID

from careeros_analytics.domain.lifecycle import Observation


class ReplayConflict(Exception):
    pass


class StorageUnavailable(Exception):
    pass


class LifecycleStore(Protocol):
    def record(self, observation: Observation) -> bool:
        """Record one fact atomically and return whether it was a replay."""
        ...


class LifecycleHistory(Protocol):
    def observations(self, tenant_id: UUID, account_id: UUID) -> Iterable[Observation]: ...


class MigrationRunner(Protocol):
    def apply_pending(self) -> None: ...

    def verify(self) -> bool: ...
