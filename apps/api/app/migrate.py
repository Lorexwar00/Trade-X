"""Transactional, checksum-checked PostgreSQL migration runner.

Run only with the controlled migration credential. The API uses a separate
TX_DATABASE_URL and never receives this credential.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path


MIGRATION_NAME = re.compile(r"^(?!0000)([0-9]{4}_[a-z0-9_]+)\.sql$")
MIGRATION_LOCK_KEY = 0x54584445564D4947


class MigrationError(Exception):
    pass


def migration_files(directory: Path) -> list[tuple[str, Path, bytes]]:
    files: list[tuple[str, Path, bytes]] = []
    for path in sorted(directory.glob("*.sql")):
        match = MIGRATION_NAME.fullmatch(path.name)
        if match:
            content = path.read_bytes()
            files.append((match.group(1), path, hashlib.sha256(content).digest()))
    return files


def apply_migrations(dsn: str, directory: Path) -> list[str]:
    import psycopg

    migrations = migration_files(directory)
    known = {version: checksum for version, _path, checksum in migrations}
    applied_now: list[str] = []

    with psycopg.connect(dsn) as connection:
        for version, path, checksum in migrations:
            try:
                with connection.transaction():
                    connection.execute("SET LOCAL ROLE trade_x_schema_owner")
                    connection.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK_KEY,))
                    history_exists = connection.execute(
                        "SELECT to_regclass('trade_x.schema_migration_history') IS NOT NULL"
                    ).fetchone()[0]
                    if history_exists:
                        recorded = connection.execute(
                            "SELECT version, checksum, execution_state "
                            "FROM trade_x.schema_migration_history ORDER BY version"
                        ).fetchall()
                        for recorded_version, recorded_checksum, state in recorded:
                            expected = known.get(recorded_version)
                            if expected is None:
                                raise MigrationError("database contains an unknown migration version")
                            if recorded_checksum != expected or state != "applied":
                                raise MigrationError("database migration checksum or state mismatch")
                        current = next((row for row in recorded if row[0] == version), None)
                        if current is not None:
                            continue
                    connection.execute(
                        "SELECT set_config('trade_x.migration_checksum', %s, true)",
                        (checksum.hex(),),
                    )
                    # A migration is a trusted, hash-checked multi-statement
                    # script. ClientCursor uses PostgreSQL's simple-query
                    # protocol so dollar-quoted function bodies remain intact.
                    psycopg.ClientCursor(connection).execute(path.read_text(encoding="utf-8"))
                applied_now.append(version)
            except MigrationError:
                raise
            except psycopg.Error as exc:
                code = exc.sqlstate or "unknown"
                raise MigrationError(f"migration {version} failed (SQLSTATE {code})") from None
    return applied_now


def main() -> int:
    dsn = os.environ.get("TX_MIGRATOR_DATABASE_URL")
    if not dsn:
        print("migration refused: TX_MIGRATOR_DATABASE_URL is not configured", file=sys.stderr)
        return 2
    try:
        applied = apply_migrations(dsn, Path(__file__).resolve().parent.parent / "migrations")
    except MigrationError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    for version in applied:
        print(f"applied {version}")
    if not applied:
        print("migrations already current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
