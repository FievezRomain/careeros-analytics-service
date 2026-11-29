from typing import Protocol

from careeros_analytics.domain.lifecycle import Observation


class ReplayConflict(Exception):
    pass


class StorageUnavailable(Exception):
    pass


class LifecycleStore(Protocol):
    def record(self, observation: Observation) -> bool:
        """Record one fact atomically and return whether it was a replay."""
        ...


class MigrationRunner(Protocol):
    def apply_pending(self) -> None: ...

    def verify(self) -> bool: ...
