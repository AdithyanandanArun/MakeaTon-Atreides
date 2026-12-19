"""Define the minimal audit event response and instructor link input."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class EventView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_id: UUID | None
    action: str
    target_type: str
    target_id: str
    occurred_at: datetime


class InstructorLinkInput(BaseModel):
    instructor_id: int = Field(gt=0)
