"""Minimal, dependency-free schema migrations.

``Base.metadata.create_all`` creates *new tables*; this module records which schema
versions were applied (``schema_migrations`` table) and runs ordered, idempotent steps
for anything create_all cannot do (adding columns to existing tables, backfills).
Existing V1 databases upgrade in place and keep all their transactions.

To add a migration: append ``(version, description, fn)`` to ``MIGRATIONS``.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, List, Tuple

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

Migration = Tuple[int, str, Callable[[Engine], None]]


def _m001_v1_baseline(engine: Engine) -> None:
    """V1 schema (transactions, feedback_events, ingestion_batches, settings) - nothing to do."""


def _m002_v2_tables(engine: Engine) -> None:
    """alerts, behavioural_profiles, subscriptions, engine_runs are created by create_all.
    Backfill: V1 rows have no persisted alerts/profile, so flag them for a one-off re-score."""
    insp = inspect(engine)
    if "settings" in insp.get_table_names() and "transactions" in insp.get_table_names():
        with engine.begin() as conn:
            if conn.execute(text("SELECT COUNT(*) FROM transactions")).scalar() == 0:
                return  # fresh database: nothing to backfill
            conn.execute(text("DELETE FROM settings WHERE key = 'v2_backfill_pending'"))
            conn.execute(text("INSERT INTO settings (key, value) VALUES ('v2_backfill_pending', '{\"pending\": true}')"))


MIGRATIONS: List[Migration] = [
    (1, "V1 baseline schema", _m001_v1_baseline),
    (2, "V2: alerts, behavioural profiles, subscriptions, engine runs", _m002_v2_tables),
]


def run_migrations(engine: Engine) -> List[int]:
    """Apply pending migrations; return the versions applied this call."""
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, description VARCHAR(200), applied_at VARCHAR(40))"
        ))
        done = {r[0] for r in conn.execute(text("SELECT version FROM schema_migrations"))}
    applied: List[int] = []
    for version, desc, fn in MIGRATIONS:
        if version in done:
            continue
        fn(engine)
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO schema_migrations (version, description, applied_at) VALUES (:v, :d, :t)"),
                         {"v": version, "d": desc, "t": datetime.utcnow().isoformat()})
        applied.append(version)
    return applied
