"""Versioned closure store plus the shared serialization row."""

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from src.constants import Action
from src.database import engine
from src.domain.closures import closure_snapshot
from src.domain.inputs import Closure
from src.encoding import checksum, new_id, now_ms
from src.models import closure_state, closure_versions
from src.repositories.audit import record


def ensure_state(connection) -> None:
    """Create the serialization row if absent, tolerating a concurrent insert."""
    if connection.dialect.name == "postgresql":
        connection.execute(
            pg_insert(closure_state).values(id=1, revision=0)
            .on_conflict_do_nothing(index_elements=["id"])
        )
    elif connection.execute(select(closure_state.c.revision).where(closure_state.c.id == 1)).first() is None:
        connection.execute(closure_state.insert().values(id=1, revision=0))


def lock_state(connection) -> int:
    """Take the serialization row and return the current revision.

    Closure reporting and result publication both take this lock, so a
    published result cannot miss a correction that committed first, and a
    correction cannot miss a result that committed first.
    """
    ensure_state(connection)
    return connection.execute(
        select(closure_state.c.revision).where(closure_state.c.id == 1).with_for_update()
    ).scalar_one()


def latest_row(connection) -> dict | None:
    row = connection.execute(
        select(closure_versions).order_by(closure_versions.c.revision.desc()).limit(1)
    ).mappings().first()
    return dict(row) if row else None


def append_under_lock(connection, closures: list[dict], revision: int, actor: str) -> dict:
    """Write a new immutable version; the caller already holds the state lock."""
    row = {
        "id": new_id(), "revision": revision, "checksum": checksum(closures),
        "closures": closures, "actor": actor, "created_at_ms": now_ms(),
    }
    connection.execute(closure_versions.insert().values(**row))
    connection.execute(
        closure_state.update().where(closure_state.c.id == 1).values(revision=revision)
    )
    return row


def publish(closures: list[Closure], actor: str) -> dict:
    """Append an immutable closure version and re-evaluate published results."""
    from src.repositories.runs import reevaluate_under_lock

    body = closure_snapshot(closures)
    with engine.begin() as connection:
        ensure_state(connection)
        revision = lock_state(connection) + 1
        row = append_under_lock(connection, body, revision, actor)
        record(connection, actor, Action.CLOSURE, row["id"])
        invalidated = reevaluate_under_lock(connection, row)
    return {**row, "invalidated_runs": invalidated}


def read_version(version_id: str) -> dict | None:
    with engine.connect() as connection:
        row = connection.execute(
            select(closure_versions).where(closure_versions.c.id == version_id)
        ).mappings().first()
        return dict(row) if row else None


def list_versions(limit: int, offset: int):
    query = select(
        closure_versions.c.id, closure_versions.c.revision, closure_versions.c.checksum,
        closure_versions.c.actor, closure_versions.c.created_at_ms,
        func.json_array_length(closure_versions.c.closures).label("closure_count"),
    ).order_by(closure_versions.c.revision.desc())
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query.limit(limit).offset(offset)).mappings()]
