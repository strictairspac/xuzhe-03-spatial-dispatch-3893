from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


Code = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9][A-Z0-9_-]*$")]
Meter = Annotated[int, Field(ge=-50_000, le=50_000)]
Minute = Annotated[int, Field(ge=0, le=1440)]


class Located(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    zone: Code
    x_m: Meter
    y_m: Meter


class Vessel(Located):
    vessel_id: Code
    status: Literal["available", "maintenance", "on_mission"]
    capacity_kg: int = Field(ge=1, le=5000)
    draft_cm: int = Field(ge=1, le=500)
    travel_budget_m: int = Field(ge=0, le=300_000)


class Pickup(Located):
    pickup_id: Code
    urgency: int = Field(ge=1, le=5)
    reported_minute: int = Field(ge=0, le=1439)
    load_kg: int = Field(ge=1, le=5000)
    depth_cm: int = Field(ge=1, le=2000)


class Closure(BaseModel):
    """Patrol-reported closed-water rectangle with a half-open time window.

    A closure belongs to one navigation zone, matching the zone filter used by
    dispatch, and its rectangle is in the same metre-plane as vessel and pickup
    positions in that zone.  `closed_from_minute` is inclusive and
    `reopened_at_minute` exclusive.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    closure_id: Code
    zone: Code
    x_min_m: Meter
    y_min_m: Meter
    x_max_m: Meter
    y_max_m: Meter
    closed_from_minute: Minute
    reopened_at_minute: Minute

    @model_validator(mode="after")
    def ordered(self) -> "Closure":
        if self.x_min_m > self.x_max_m:
            raise ValueError("封航水域的 x_min_m 不能大于 x_max_m")
        if self.y_min_m > self.y_max_m:
            raise ValueError("封航水域的 y_min_m 不能大于 y_max_m")
        if self.closed_from_minute >= self.reopened_at_minute:
            raise ValueError("封航开始时刻必须早于恢复航行时刻")
        return self


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    vessels: list[Vessel] = Field(min_length=1, max_length=500)
    pickups: list[Pickup] = Field(min_length=1, max_length=40)
    nearest_limit: int = Field(default=3, ge=1, le=10)
    clearance_cm: int = Field(default=15, ge=0, le=100)

    @model_validator(mode="after")
    def unique_codes(self) -> "Payload":
        if len({vessel.vessel_id for vessel in self.vessels}) != len(self.vessels):
            raise ValueError("每艘船在调度快照中只能出现一次")
        if len({pickup.pickup_id for pickup in self.pickups}) != len(self.pickups):
            raise ValueError("每个打捞点在调度快照中只能出现一次")
        return self
