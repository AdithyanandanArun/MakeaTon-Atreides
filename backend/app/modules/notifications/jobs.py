"""Durable worker batches and manager inspection endpoints.

Mount ``router`` under the application's API prefix.
"""
from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from app.api.dependencies import DatabaseSession
from app.api.learning import AuthenticatedUser, UserRole, require_roles
from app.db.base import Base


def utcnow():
    return datetime.now(UTC)


class Job(Base):
    __tablename__ = "notification_jobs"
    __table_args__ = (
        CheckConstraint("status IN ('pending','running','succeeded','failed')", name="status"),
        Index("ix_notification_jobs_due", "status", "available_at"),
        Index("ix_notification_jobs_lease", "status", "lease_until"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    unique_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[str | None] = mapped_column(String(36))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    unique_key: str
    kind: str
    status: str
    attempts: int
    max_attempts: int
    available_at: datetime
    lease_until: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


router = APIRouter(prefix="/jobs", tags=["jobs"])
Manager = Annotated[AuthenticatedUser, Depends(require_roles(UserRole.MANAGER, UserRole.ADMIN))]


@router.get("", response_model=list[JobRead])
def list_jobs(db: DatabaseSession, actor: Manager, status: str | None = None,
              limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    query = select(Job)
    if status is not None:
        if status not in {"pending", "running", "succeeded", "failed"}:
            raise HTTPException(422, "Invalid job status.")
        query = query.where(Job.status == status)
    return db.scalars(query.order_by(Job.created_at.desc(), Job.id.desc()).offset(offset).limit(limit)).all()


@router.get("/{job_id}", response_model=JobRead)
def get_job(job_id: str, db: DatabaseSession, actor: Manager):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "Job not found.")
    return job


@router.post("/{job_id}/retry", response_model=JobRead)
def retry_job(job_id: str, db: DatabaseSession, actor: Manager):
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise HTTPException(404, "Job not found.")
    if job.status != "failed":
        raise HTTPException(409, "Only failed jobs can be retried.")
    job.status, job.attempts, job.last_error = "pending", 0, None
    job.lease_until, job.lease_token = None, None
    job.available_at = job.updated_at = utcnow()
    db.commit()
    return job
