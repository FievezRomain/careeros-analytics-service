import argparse

from sqlalchemy import (
    Column,
    Engine,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    create_engine,
    inspect,
    select,
    text,
)
from sqlalchemy.engine import Connection

from careeros_analytics.settings import DatabaseSettings

HEAD = "0001_lifecycle_observations"
ledger = Table("analytics_schema", MetaData(), Column("revision", String(80), primary_key=True))
observations = Table(
    "lifecycle_observations",
    MetaData(),
    Column("tenant_id", Uuid(), primary_key=True),
    Column("account_id", Uuid(), primary_key=True),
    Column("kind", String(24), primary_key=True),
    Column("event_id", Uuid(), primary_key=True),
    Column("subject_id", Uuid(), nullable=False),
    Column("position", Integer()),
    Column("projection", Text(), nullable=False),
    UniqueConstraint("tenant_id", "account_id", "kind", "subject_id", "position"),
)


def lock_schema(connection: Connection) -> None:
    if connection.dialect.name == "postgresql":
        connection.execute(text("SELECT pg_advisory_xact_lock(851300001)"))
    else:
        connection.exec_driver_sql("BEGIN IMMEDIATE")


class SqlMigrations:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def apply_pending(self) -> None:
        with self._engine.begin() as connection:
            lock_schema(connection)
            ledger.create(connection, checkfirst=True)
            revisions: tuple[str, ...] = tuple(connection.scalars(select(ledger.c.revision)))
            if not revisions:
                observations.create(connection)
                connection.execute(ledger.insert().values(revision=HEAD))
            elif revisions != (HEAD,):
                raise RuntimeError("Unexpected Analytics schema revision")

    def verify(self) -> bool:
        with self._engine.connect() as connection:
            schema = inspect(connection)
            return (
                schema.has_table(ledger.name)
                and tuple(connection.scalars(select(ledger.c.revision))) == (HEAD,)
                and schema.has_table(observations.name)
                and {column["name"] for column in schema.get_columns(observations.name)}
                == set(observations.c.keys())
            )

    def downgrade(self) -> None:
        with self._engine.begin() as connection:
            lock_schema(connection)
            if not inspect(connection).has_table(ledger.name):
                return
            if tuple(connection.scalars(select(ledger.c.revision))) != (HEAD,):
                raise RuntimeError("Unexpected Analytics schema revision")
            observations.drop(connection)
            ledger.drop(connection)


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate the owned Analytics database")
    parser.add_argument("operation", choices=("upgrade", "downgrade"))
    command = parser.parse_args().operation
    engine = create_engine(DatabaseSettings().analytics_database_url.get_secret_value())
    try:
        migrations = SqlMigrations(engine)
        if command == "upgrade":
            migrations.apply_pending()
            return int(not migrations.verify())
        migrations.downgrade()
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
