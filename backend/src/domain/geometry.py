"""Exact integer geometry used for closed-water checks.

Coordinates are whole metres, so every predicate here is evaluated with
Python integers and stays exact.  Closed-water areas are closed axis-aligned
rectangles: touching an edge or a corner counts as a hit ("擦边也算").
"""


def point_in_rectangle(
    x: int, y: int,
    x_min: int, y_min: int, x_max: int, y_max: int,
) -> bool:
    return x_min <= x <= x_max and y_min <= y <= y_max


def _orientation(ax: int, ay: int, bx: int, by: int, cx: int, cy: int) -> int:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _within_bounds(ax: int, ay: int, bx: int, by: int, cx: int, cy: int) -> bool:
    return min(ax, bx) <= cx <= max(ax, bx) and min(ay, by) <= cy <= max(ay, by)


def segments_intersect(
    ax: int, ay: int, bx: int, by: int,
    cx: int, cy: int, dx: int, dy: int,
) -> bool:
    """Closed segment intersection: collinear overlap and shared endpoints count."""
    o1 = _orientation(ax, ay, bx, by, cx, cy)
    o2 = _orientation(ax, ay, bx, by, dx, dy)
    o3 = _orientation(cx, cy, dx, dy, ax, ay)
    o4 = _orientation(cx, cy, dx, dy, bx, by)
    if o1 == 0 and _within_bounds(ax, ay, bx, by, cx, cy):
        return True
    if o2 == 0 and _within_bounds(ax, ay, bx, by, dx, dy):
        return True
    if o3 == 0 and _within_bounds(cx, cy, dx, dy, ax, ay):
        return True
    if o4 == 0 and _within_bounds(cx, cy, dx, dy, bx, by):
        return True
    return (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0)


def segment_intersects_rectangle(
    ax: int, ay: int, bx: int, by: int,
    x_min: int, y_min: int, x_max: int, y_max: int,
) -> bool:
    """Whether the closed segment AB touches the closed axis-aligned rectangle."""
    if max(ax, bx) < x_min or min(ax, bx) > x_max:
        return False
    if max(ay, by) < y_min or min(ay, by) > y_max:
        return False
    if point_in_rectangle(ax, ay, x_min, y_min, x_max, y_max):
        return True
    if point_in_rectangle(bx, by, x_min, y_min, x_max, y_max):
        return True
    edges = (
        (x_min, y_min, x_max, y_min),
        (x_max, y_min, x_max, y_max),
        (x_max, y_max, x_min, y_max),
        (x_min, y_max, x_min, y_min),
    )
    return any(
        segments_intersect(ax, ay, bx, by, ex1, ey1, ex2, ey2)
        for ex1, ey1, ex2, ey2 in edges
    )
