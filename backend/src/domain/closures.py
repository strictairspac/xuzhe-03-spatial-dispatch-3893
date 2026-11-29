"""Closed-water rules shared by trial dispatch, staleness checks and history lookups."""

from .geometry import segment_intersects_rectangle
from .inputs import Closure, Payload, Pickup, Vessel


def closure_snapshot(closures: list[Closure]) -> list[dict]:
    """Canonical body of a closure version: code-sorted, JSON-ready records."""
    return [
        closure.model_dump(mode="json")
        for closure in sorted(closures, key=lambda closure: closure.closure_id)
    ]


def load_closures(body: list[dict]) -> list[Closure]:
    return [Closure.model_validate(item) for item in body]


def active_at(closures: list[Closure], pickup: Pickup) -> list[Closure]:
    """Zone-matching closures whose half-open window contains the report time."""
    minute = pickup.reported_minute
    return [
        closure
        for closure in closures
        if closure.zone == pickup.zone
        and closure.closed_from_minute <= minute < closure.reopened_at_minute
    ]


def passage_blocked(vessel: Vessel, pickup: Pickup, closures: list[Closure]) -> bool:
    """A closure blocks passage when the straight leg touches the closed rectangle.

    `closures` is expected to already be filtered to the pickup's zone and
    report time.
    """
    return any(
        segment_intersects_rectangle(
            vessel.x_m, vessel.y_m, pickup.x_m, pickup.y_m,
            closure.x_min_m, closure.y_min_m, closure.x_max_m, closure.y_max_m,
        )
        for closure in closures
    )


def qualifies_without_reservation(vessel: Vessel, pickup: Pickup, clearance_cm: int) -> bool:
    """Vessel qualifies for the pickup before reservations and closed water."""
    if vessel.zone != pickup.zone or vessel.status != "available":
        return False
    if vessel.capacity_kg < pickup.load_kg:
        return False
    if vessel.draft_cm + clearance_cm > pickup.depth_cm:
        return False
    dx = vessel.x_m - pickup.x_m
    dy = vessel.y_m - pickup.y_m
    return 4 * (dx * dx + dy * dy) <= vessel.travel_budget_m ** 2


def judgment_flipped(older: list[Closure], newer: list[Closure], payload: Payload) -> bool:
    """Whether any unassigned-qualified vessel's passage verdict changed.

    Each pickup is judged at its own report time, and only vessels that
    qualify before any reservation are considered.  Only the straight-leg
    passage verdict is compared, so a correction that does not touch a
    qualifying vessel's route leaves existing results valid.
    """
    for pickup in payload.pickups:
        old_active = active_at(older, pickup)
        new_active = active_at(newer, pickup)
        for vessel in payload.vessels:
            if not qualifies_without_reservation(vessel, pickup, payload.clearance_cm):
                continue
            if passage_blocked(vessel, pickup, old_active) != passage_blocked(vessel, pickup, new_active):
                return True
    return False
