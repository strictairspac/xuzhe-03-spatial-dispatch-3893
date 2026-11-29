from fastapi import APIRouter, Depends, HTTPException, Query

from src.repositories.versions import list_versions, publish, read_version
from src.schemas.jobs import ClosureReport
from src.security.access import Actor, actor, can_write


router = APIRouter(prefix="/api/closures", tags=["closures"])


@router.get("", dependencies=[Depends(actor)])
def versions(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return {"items": list_versions(limit, offset), "limit": limit, "offset": offset}


@router.get("/{version_id}", dependencies=[Depends(actor)])
def version(version_id: str):
    value = read_version(version_id)
    if value is None:
        raise HTTPException(404, "Closure version not found")
    return value


@router.post("", status_code=201)
def report(body: ClosureReport, current: Actor = Depends(can_write)):
    """Correction endpoint: append a closure version and invalidate affected results."""
    return publish(body.closures, current.email)
