from sqlalchemy import and_, or_, select

from src.constants import Action, LEASE_MS, MAX_ATTEMPTS, Status
from src.database import engine
from src.domain.closures import judgment_flipped, load_closures
from src.domain.inputs import Payload
from src.encoding import checksum, new_id, now_ms
from src.models import closure_versions, inputs, results, runs
from src.repositories.audit import record
from src.repositories.versions import append_under_lock, latest_row, lock_state


public = [column for column in runs.c if column.name not in {"claim", "lease_at_ms"}]
public_names = {column.name for column in public}


def verdict(pinned: dict, latest: dict, payload: Payload) -> tuple[bool, str | None, int]:
    """Return (stale, superseded_by, checked_revision) for a pinned snapshot.

    A result is stale exactly when an unassigned-qualified vessel's straight-leg
    passage verdict for some pickup differs between the pinned version and the
    newest one.  An unrelated correction leaves the result valid, and a later
    correction that restores the pinned verdicts makes it valid again, because
    the dispatch would then match what the current rules produce.
    """
    if latest["revision"] <= pinned["revision"]:
        return False, None, pinned["revision"]
    if judgment_flipped(load_closures(pinned["closures"]), load_closures(latest["closures"]), payload):
        return True, latest["id"], latest["revision"]
    return False, None, latest["revision"]


def _pinned(connection, version_id: str | None) -> dict | None:
    if version_id is None:
        return None
    row = connection.execute(
        select(closure_versions).where(closure_versions.c.id == version_id)
    ).mappings().first()
    return dict(row) if row else None


def _current(connection) -> dict | None:
    return latest_row(connection)


def enqueue(batch_id: str, actor: str):
    """Queue a run pinned to the closure version current at submission time."""
    row = {
        "id": new_id(), "input_id": batch_id, "actor": actor,
        "status": Status.QUEUED, "attempts": 0, "created_at_ms": now_ms(),
        "stale": False, "checked_revision": 0,
    }
    with engine.begin() as connection:
        revision = lock_state(connection)
        version = latest_row(connection)
        if version is None:
            version = append_under_lock(connection, [], revision + 1, actor)
        row["closure_version_id"] = version["id"]
        row["checked_revision"] = version["revision"]
        connection.execute(runs.insert().values(**row))
        record(connection, actor, Action.QUEUE, row["id"])
    return {name: row.get(name) for name in public_names}


def claim_next():
    with engine.begin() as connection:
        now = now_ms()
        claimable = or_(
            runs.c.status == Status.QUEUED,
            and_(runs.c.status == Status.RUNNING, runs.c.lease_at_ms <= now),
        )
        query = select(runs).where(claimable).order_by(runs.c.created_at_ms, runs.c.id)
        row = connection.execute(query.limit(1).with_for_update(skip_locked=True)).mappings().first()
        if row is None:
            return None
        if row["attempts"] >= MAX_ATTEMPTS:
            connection.execute(runs.update().where(runs.c.id == row["id"]).values(
                status=Status.FAILED, finished_at_ms=now, claim=None, lease_at_ms=None,
                error="Execution lease expired repeatedly",
            ))
            record(connection, row["actor"], Action.COMPLETE, row["id"])
            return None
        claim = new_id()
        connection.execute(runs.update().where(runs.c.id == row["id"]).values(
            status=Status.RUNNING, attempts=row["attempts"] + 1, claim=claim, lease_at_ms=now + LEASE_MS,
        ))
        payload = connection.execute(
            select(inputs.c.payload).where(inputs.c.id == row["input_id"])
        ).scalar_one()
        return row["id"], claim, row["actor"], payload, row["closure_version_id"]


def reevaluate_under_lock(connection, new_version: dict) -> list[str]:
    """Mark published results whose passage verdict the new rule flips.

    Runs while holding the state lock inside the closure transaction, so a
    result is either already published (and seen here) or finishes later and
    compares itself against this revision.
    """
    query = (
        select(runs.c.id, runs.c.closure_version_id, inputs.c.payload, runs.c.stale, runs.c.superseded_by)
        .select_from(runs.join(inputs, runs.c.input_id == inputs.c.id).join(results, runs.c.id == results.c.run_id))
        .where(runs.c.status == Status.SUCCEEDED)
    )
    invalidated = []
    for row in connection.execute(query).mappings():
        pinned = _pinned(connection, row["closure_version_id"])
        if pinned is None:
            continue
        stale, superseded_by, revision = verdict(
            pinned, new_version, Payload.model_validate(row["payload"])
        )
        connection.execute(runs.update().where(runs.c.id == row["id"]).values(
            stale=stale, superseded_by=superseded_by, checked_revision=revision,
        ))
        if stale:
            invalidated.append(row["id"])
    return invalidated


def finish(run_id: str, claim: str, actor: str, payload: Payload, evidence=None, error=None) -> bool:
    with engine.begin() as connection:
        lock_state(connection)
        statement = runs.update().where(
            runs.c.id == run_id, runs.c.claim == claim, runs.c.status == Status.RUNNING,
        ).values(
            status=Status.FAILED if error else Status.SUCCEEDED, finished_at_ms=now_ms(),
            claim=None, lease_at_ms=None, error=error,
        )
        if connection.execute(statement).rowcount != 1:
            return False
        if error is None:
            row = connection.execute(
                select(runs.c.closure_version_id, runs.c.stale, runs.c.superseded_by)
                .where(runs.c.id == run_id)
            ).mappings().one()
            pinned = _pinned(connection, row["closure_version_id"])
            latest = _current(connection)
            stale, superseded_by, revision = (
                verdict(pinned, latest, payload)
                if pinned is not None and latest is not None
                else (False, None, latest["revision"] if latest else 0)
            )
            connection.execute(results.insert().values(
                run_id=run_id, checksum=checksum(evidence), evidence=evidence,
            ))
            connection.execute(runs.update().where(runs.c.id == run_id).values(
                stale=stale, superseded_by=superseded_by, checked_revision=revision,
            ))
        record(connection, actor, Action.COMPLETE, run_id)
        return True


def get_run(run_id: str, *, refresh: bool = False):
    """Read a run together with the closure snapshot it was computed against.

    With refresh (detail and export reads), the stale verdict is re-derived
    against the newest closure version inside a locking transaction, so a
    result invalidated by a concurrent correction is never returned as current.
    """
    query = select(
        *public, results.c.evidence, results.c.checksum,
        closure_versions.c.revision.label("closure_revision"),
        closure_versions.c.checksum.label("closure_checksum"),
        closure_versions.c.closures.label("closures"),
    ).select_from(
        runs.outerjoin(results, runs.c.id == results.c.run_id)
        .outerjoin(closure_versions, runs.c.closure_version_id == closure_versions.c.id)
    ).where(runs.c.id == run_id)
    if not refresh:
        with engine.connect() as connection:
            row = connection.execute(query).mappings().first()
            return dict(row) if row else None
    with engine.begin() as connection:
        lock_state(connection)
        row = connection.execute(query).mappings().first()
        if row is None:
            return None
        value = dict(row)
        if value["status"] == Status.SUCCEEDED and value["evidence"] is not None:
            pinned = _pinned(connection, value["closure_version_id"])
            latest = _current(connection)
            if pinned is not None and latest is not None:
                payload = connection.execute(
                    select(inputs.c.payload).where(inputs.c.id == value["input_id"])
                ).scalar_one()
                stale, superseded_by, revision = verdict(pinned, latest, Payload.model_validate(payload))
                if (stale, superseded_by, revision) != (
                    value["stale"], value["superseded_by"], value["checked_revision"]
                ):
                    connection.execute(runs.update().where(runs.c.id == run_id).values(
                        stale=stale, superseded_by=superseded_by, checked_revision=revision,
                    ))
                    value.update(stale=stale, superseded_by=superseded_by, checked_revision=revision)
        return value


def list_runs(limit: int, offset: int):
    query = (
        select(*public).select_from(runs)
        .order_by(runs.c.created_at_ms.desc(), runs.c.id.desc())
        .limit(limit).offset(offset)
    )
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query).mappings()]
