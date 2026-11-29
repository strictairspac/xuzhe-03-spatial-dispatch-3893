from sqlalchemy import Engine

from .closures import active_at, passage_blocked, qualifies_without_reservation
from .eligibility import rejection_counts
from .inputs import Closure, Payload
from .selection import rank_candidates
from .spatial_index import create_spatial_index, nearest_candidates


def _blocked_ids(
    payload: Payload, pickup, reserved: set[str], closed: list[Closure],
) -> set[str]:
    """Qualified, not-yet-reserved vessels whose straight leg hits closed water."""
    return {
        vessel.vessel_id
        for vessel in payload.vessels
        if vessel.zone == pickup.zone
        and vessel.vessel_id not in reserved
        and qualifies_without_reservation(vessel, pickup, payload.clearance_cm)
        and passage_blocked(vessel, pickup, closed)
    }


def compute(payload: Payload, closures: list[Closure], db: Engine) -> dict:
    pickups = sorted(
        payload.pickups, key=lambda pickup: (-pickup.urgency, pickup.reported_minute, pickup.pickup_id)
    )
    reserved: set[str] = set()
    dispatch = []
    with db.begin() as connection:
        create_spatial_index(connection, payload.vessels)
        for pickup in pickups:
            closed = active_at(closures, pickup)
            blocked = _blocked_ids(payload, pickup, reserved, closed)
            excluded = rejection_counts(pickup, payload.vessels, payload.clearance_cm, reserved, closed)
            candidates, plan = nearest_candidates(
                connection, pickup, payload.clearance_cm, payload.nearest_limit, reserved, blocked
            )
            ranked = rank_candidates(pickup, candidates)
            winner = ranked[0] if ranked else None
            if winner:
                reserved.add(winner["vessel_id"])
            dispatch.append({
                "pickup_id": pickup.pickup_id,
                "chosen": winner,
                "nearest_candidates": ranked,
                "boundary_tie": len(ranked) > payload.nearest_limit,
                "rejected_vessels": excluded,
                "blocked_water_vessels": sorted(blocked),
                "active_closures": [closure.closure_id for closure in closed],
                "query_plan": plan,
            })
    return {
        "dispatch": dispatch,
        "assigned": len(reserved),
        "unassigned": len(dispatch) - len(reserved),
    }
