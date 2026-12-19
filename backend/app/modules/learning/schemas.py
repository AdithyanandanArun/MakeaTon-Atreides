"""Define validated HTTP request and response shapes for learning centre endpoints."""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ResourceType(StrEnum):
    YOUTUBE = "youtube"
    PDF = "pdf"
    THEORY_LESSON = "theory_lesson"
    TRAFFIC_RULE = "traffic_rule"
    ROAD_SIGN = "road_sign"


class VehicleCategory(StrEnum):
    TWO_WHEELER = "two_wheeler"
    FOUR_WHEELER = "four_wheeler"
    BOTH = "both"


class AssignmentTargetType(StrEnum):
    STUDENT = "student"
    COURSE = "course"


class EnrolmentStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    DROPPED = "dropped"


class CompletionStatus(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class ResourceCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    resource_type: ResourceType
    vehicle_category: VehicleCategory = VehicleCategory.BOTH
    topic: str = Field(default="general", min_length=1, max_length=100)
    youtube_url: str | None = Field(default=None, max_length=500)
    content_body: str | None = Field(default=None, max_length=50000)
    road_sign_code: str | None = Field(default=None, max_length=64)
    road_sign_category: str | None = Field(default=None, max_length=64)
    estimated_minutes: int = Field(default=10, ge=1, le=300)
    is_published: bool = True

    @model_validator(mode="after")
    def validate_type_fields(self) -> "ResourceCreate":
        if self.resource_type == ResourceType.YOUTUBE and not self.youtube_url:
            raise ValueError("youtube_url is required for youtube resources.")
        if self.resource_type in {
            ResourceType.THEORY_LESSON,
            ResourceType.TRAFFIC_RULE,
            ResourceType.ROAD_SIGN,
        } and not (self.content_body and self.content_body.strip()):
            raise ValueError(f"content_body is required for {self.resource_type.value} resources.")
        return self


class ResourceUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    vehicle_category: VehicleCategory | None = None
    topic: str | None = Field(default=None, min_length=1, max_length=100)
    youtube_url: str | None = Field(default=None, max_length=500)
    content_body: str | None = Field(default=None, max_length=50000)
    road_sign_code: str | None = Field(default=None, max_length=64)
    road_sign_category: str | None = Field(default=None, max_length=64)
    estimated_minutes: int | None = Field(default=None, ge=1, le=300)
    is_published: bool | None = None
    is_archived: bool | None = None


class ResourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    description: str
    resource_type: ResourceType
    vehicle_category: VehicleCategory
    topic: str
    youtube_url: str | None = None
    youtube_video_id: str | None = None
    pdf_filename: str | None = None
    pdf_content_type: str | None = None
    pdf_size_bytes: int | None = None
    has_pdf: bool = False
    content_body: str | None = None
    road_sign_code: str | None = None
    road_sign_category: str | None = None
    estimated_minutes: int
    is_published: bool
    is_archived: bool
    created_by: str
    created_at: datetime
    updated_at: datetime


class EnrolmentSyncRequest(BaseModel):
    student_id: str = Field(min_length=1, max_length=64)
    course_id: str = Field(min_length=1, max_length=64)
    vehicle_category: VehicleCategory = VehicleCategory.BOTH
    status: EnrolmentStatus = EnrolmentStatus.ACTIVE


class EnrolmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    student_id: str
    course_id: str
    vehicle_category: VehicleCategory
    status: EnrolmentStatus
    enrolled_at: datetime
    updated_at: datetime


class AssignmentCreate(BaseModel):
    resource_id: str = Field(min_length=1, max_length=36)
    target_type: AssignmentTargetType
    student_id: str | None = Field(default=None, min_length=1, max_length=64)
    course_id: str | None = Field(default=None, min_length=1, max_length=64)
    due_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_target(self) -> "AssignmentCreate":
        if self.target_type == AssignmentTargetType.STUDENT:
            if not self.student_id or self.course_id is not None:
                raise ValueError("Provide student_id (and omit course_id) for student assignments.")
        elif self.target_type == AssignmentTargetType.COURSE:
            if not self.course_id or self.student_id is not None:
                raise ValueError("Provide course_id (and omit student_id) for course assignments.")
        return self


class AssignmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    resource_id: str
    target_type: AssignmentTargetType
    student_id: str | None = None
    course_id: str | None = None
    due_at: datetime | None = None
    notes: str | None = None
    assigned_by: str
    created_at: datetime
    updated_at: datetime


class AssignmentSource(BaseModel):
    assignment_id: str
    target_type: AssignmentTargetType
    course_id: str | None = None
    due_at: datetime | None = None
    notes: str | None = None
    assigned_by: str


class CompletionUpdate(BaseModel):
    status: CompletionStatus
    progress_percent: int | None = Field(default=None, ge=0, le=100)


class CompletionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    student_id: str
    resource_id: str
    status: CompletionStatus
    progress_percent: int
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime | None = None


class StudentAssignedResourceRead(BaseModel):
    resource: ResourceRead
    due_at: datetime | None = None
    assignment_sources: list[AssignmentSource]
    completion: CompletionRead


class LearningCompletionSummary(BaseModel):
    student_id: str
    total_assigned: int
    completed_count: int
    in_progress_count: int
    not_started_count: int
    completion_rate_pct: float
