"""Validated input and output contracts for course catalogue and enrolments."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Category = Literal["two_wheeler", "four_wheeler", "combined"]
VehicleCategory = Literal["two_wheeler", "four_wheeler"]
LessonKind = Literal["practical", "theory", "simulator"]
PricingUnit = Literal["package", "per_lesson"]
Prerequisite = Literal[
    "approved_registration",
    "valid_learner_licence",
    "valid_driving_licence",
]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class LessonType(BaseModel):
    """One credit-bearing allowance in a published version."""

    type: LessonKind
    count: int = Field(gt=0)
    duration_minutes: int = Field(gt=0, le=480)
    vehicle_category: VehicleCategory | None = None


class CurriculumItem(BaseModel):
    skill: ShortText
    objective: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    resource_ids: list[int] = Field(default_factory=list)


class CourseDefinition(BaseModel):
    """Course terms; edits publish a new version instead of rewriting history."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: ShortText
    category: Category
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    pricing_unit: PricingUnit = "package"
    duration_days: int = Field(gt=0)
    lesson_count: int = Field(ge=0)
    curriculum: str = Field(default="", max_length=4000)
    requirements: str = Field(default="", max_length=2000)
    additional: bool = False
    active: bool = True
    vehicle_categories: list[VehicleCategory] | None = None
    lesson_types: list[LessonType] | None = None
    included_services: list[ShortText] = Field(default_factory=list)
    theory_components: list[ShortText] = Field(default_factory=list)
    simulator_sessions: int = Field(default=0, ge=0)
    prerequisites: list[Prerequisite] = Field(default_factory=list)
    curriculum_items: list[CurriculumItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_categories(self):
        expected = {"two_wheeler", "four_wheeler"} if self.category == "combined" else {self.category}
        if self.vehicle_categories is not None:
            if not self.vehicle_categories or len(set(self.vehicle_categories)) != len(self.vehicle_categories):
                raise ValueError("Choose one or more distinct vehicle categories.")
            if not set(self.vehicle_categories) <= expected:
                raise ValueError("Vehicle categories must match the course category.")
        selected = set(self.vehicle_categories or expected)
        for lesson in self.lesson_types or []:
            if lesson.vehicle_category and lesson.vehicle_category not in selected:
                raise ValueError("A lesson type cannot target a category outside the course.")
        return self


class CourseVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    course_id: int
    version: int
    name: str
    category: str
    price: Decimal
    pricing_unit: str
    duration_days: int
    lesson_count: int
    vehicle_categories: list[str]
    lesson_types: list[dict]
    included_services: list[str]
    theory_components: list[str]
    simulator_sessions: int
    prerequisites: list[str]
    curriculum_items: list[dict]
    curriculum: str
    requirements: str
    created_at: datetime


class CourseEnrolmentCreate(BaseModel):
    student_id: int = Field(gt=0)
    course_id: int = Field(gt=0)
    vehicle_categories: list[VehicleCategory] | None = None

    @model_validator(mode="after")
    def validate_vehicle_categories(self):
        if self.vehicle_categories is not None and (
            not self.vehicle_categories
            or len(set(self.vehicle_categories)) != len(self.vehicle_categories)
        ):
            raise ValueError("Choose one or more distinct vehicle categories.")
        return self


class CourseEnrolmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    student_id: int
    course_id: int
    course_version_id: int
    vehicle_categories: list[str]
    purchased_price: Decimal
    purchased_terms: dict
    credits_total: dict[str, int]
    credits_remaining: dict[str, int]
    status: str
    purchased_at: datetime


class RequirementResult(BaseModel):
    key: str
    vehicle_category: str
    satisfied: bool
    message: str


class CourseEligibility(BaseModel):
    course_id: int
    student_id: int
    eligible: bool
    requirements: list[RequirementResult]
    reasons: list[str]
