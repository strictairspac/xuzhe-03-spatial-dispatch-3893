from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.domain.inputs import Closure, Payload


class BatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=100)
    data: Payload


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_id: UUID


class ClosureReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    closures: list[Closure] = Field(max_length=200)

    @model_validator(mode="after")
    def unique_ids(self) -> "ClosureReport":
        if len({closure.closure_id for closure in self.closures}) != len(self.closures):
            raise ValueError("每条封航记录只能出现一次")
        return self
