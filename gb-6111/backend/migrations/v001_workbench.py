from sqlalchemy import inspect, text

from src.models import audit, cases, reviews, runs, users  # Register the tables.
from src.models.base import metadata

# Columns added after the first release; declared here so an existing database is
# brought forward without a destructive rebuild of the runs table.
ADDED_RUN_COLUMNS = {
    "archive_bytes": "integer",
    "wait_reason": "varchar(320)",
    "bypasses": "integer NOT NULL DEFAULT 0",
    "attempts": "integer NOT NULL DEFAULT 0",
    "lease_until": "bigint",
    "started_at": "bigint",
}


def upgrade(connection):
    metadata.create_all(connection)
    existing = {column["name"] for column in inspect(connection).get_columns("runs")}
    for name, definition in ADDED_RUN_COLUMNS.items():
        if name not in existing:
            connection.execute(text(f"ALTER TABLE runs ADD COLUMN {name} {definition}"))
