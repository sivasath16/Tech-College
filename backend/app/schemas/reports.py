from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.schemas.base import InputModel


class PlacementStats(BaseModel):
    students: int
    placed: int
    unplaced: int
    placement_percent: float
    students_applied: int
    applications: int
    applications_by_status: dict[str, int]
    selection_rate: float
    offers_by_status: dict[str, int]
    offer_acceptance_rate: float
    avg_applications_per_student: float


class DepartmentRow(BaseModel):
    department: str
    students: int
    placed: int
    placement_percent: float
    applications: int
    selected: int
    avg_cgpa: float


class CompanyRow(BaseModel):
    recruiter_id: int
    company_name: str
    jobs: int
    applications: int
    shortlisted: int
    interviewed: int
    selected: int
    offers_issued: int
    offers_accepted: int
    selection_rate: float


class DriveReportRow(BaseModel):
    drive_id: int
    title: str
    company_name: str
    drive_date: datetime
    started: bool
    eligible_students: int
    registered: int
    registration_rate: float
    present: int
    absent: int
    attendance_percent: float


class JobSummaryRow(BaseModel):
    job_id: int
    title: str
    company_name: str
    applicants: int
    shortlisted: int
    interviewed: int
    selected: int
    rejected: int


class Metric(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    value: str | float | int
    unit: str | None = Field(default=None, max_length=30)

    @field_validator("value")
    @classmethod
    def short_text(cls, v: Any) -> Any:
        if isinstance(v, str) and (not v.strip() or len(v) > 200):
            raise ValueError("Metric value must be a number or text of at most 200 characters")
        return v


class AnalyticsIn(InputModel):
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    source: str = Field(min_length=2, max_length=200, description="Who produced the analysis, e.g. Data Science team")
    approved_by: str = Field(min_length=2, max_length=150, description="Person who approved the output for use")
    metrics: list[Metric] = Field(min_length=1, max_length=50)


class AnalyticsOut(AnalyticsIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    title: str
    message: str
    is_read: bool
    email_status: str
    created_at: datetime
