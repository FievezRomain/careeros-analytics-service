from careeros_analytics.application.ports import MigrationRunner


class StartAnalytics:
    def __init__(self, migrations: MigrationRunner) -> None:
        self._migrations = migrations

    def run(self) -> None:
        self._migrations.apply_pending()
        if not self._migrations.verify():
            raise RuntimeError("Analytics schema is incomplete")
