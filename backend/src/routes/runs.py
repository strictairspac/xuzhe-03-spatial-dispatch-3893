from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from src.constants import Status
from src.repositories.batches import read_batch
from src.repositories.runs import enqueue, get_run, list_runs
from src.repositories.versions import read_version
from src.schemas.jobs import RunCreate
from src.security.access import Actor, actor, can_write
from src.services.evidence import make_export
from src.services.profile import describe


router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.get("", dependencies=[Depends(actor)])
def index(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return {"items": list_runs(limit, offset), "limit": limit, "offset": offset}


@router.post("", status_code=202)
def submit(body: RunCreate, current: Actor = Depends(can_write)):
    input_id = str(body.input_id)
    if read_batch(input_id) is None:
        raise HTTPException(404, "Input batch not found")
    return enqueue(input_id, current.email)


def _require_run(run_id: UUID, *, refresh: bool = False):
    row = get_run(str(run_id), refresh=refresh)
    if row is None:
        raise HTTPException(404, "Run not found")
    return row


@router.get("/{run_id}", dependencies=[Depends(actor)])
def detail(run_id: UUID):
    return _require_run(run_id, refresh=True)


@router.get("/{run_id}/closure", dependencies=[Depends(actor)])
def closure_record(run_id: UUID):
    """Historical read: the exact closure snapshot this run was computed against."""
    run = _require_run(run_id, refresh=True)
    version = read_version(run["closure_version_id"]) if run["closure_version_id"] else None
    if version is None:
        raise HTTPException(404, "Closure version not found")
    return {
        "run_id": run["id"],
        "stale": run["stale"],
        "superseded_by": run["superseded_by"],
        "closure_version": version,
    }


@router.get("/{run_id}/export", dependencies=[Depends(actor)])
def export(run_id: UUID):
    run = _require_run(run_id, refresh=True)
    if run["status"] != Status.SUCCEEDED:
        raise HTTPException(409, "Evidence is available after successful execution")
    if run["stale"]:
        raise HTTPException(409, "Evidence is invalidated by a newer closure version")
    return Response(
        make_export(describe(), run), media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{run_id}.json"'},
    )
