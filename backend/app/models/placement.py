from datetime import date, datetime

from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import ARRAY, Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import (
    ApplicationStatus, EmailStatus, JobType, NotificationKind, OfferStatus, RegistrationStatus, VerificationStatus,
)
from app.models.user import Recruiter, Student, User


class StudentDocument(Base):
    """Certificate uploaded by a student (the resume lives on `students.resume_path`)."""

    __tablename__ = "student_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(150))
    original_name: Mapped[str] = mapped_column(String(255))
    path: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (CheckConstraint("min_cgpa >= 0 AND min_cgpa <= 10", name="ck_jobs_min_cgpa"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    recruiter_id: Mapped[int] = mapped_column(ForeignKey("recruiters.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    job_type: Mapped[JobType] = mapped_column(Enum(JobType, name="job_type"), default=JobType.JOB)
    description: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(String(150))
    salary: Mapped[str | None] = mapped_column(String(100))
    required_skills: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    min_cgpa: Mapped[float] = mapped_column(Numeric(4, 2), default=0)
    eligible_departments: Mapped[list[str]] = mapped_column(ARRAY(String), default=list, server_default="{}")
    deadline: Mapped[date] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Admin verification: students see a job only once it is APPROVED (published).
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, name="verification_status"), default=VerificationStatus.PENDING
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    recruiter: Mapped[Recruiter] = relationship()


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("student_id", "job_id", name="uq_application_student_job"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(ApplicationStatus, name="application_status"), default=ApplicationStatus.APPLIED
    )
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    student: Mapped[Student] = relationship()
    job: Mapped[Job] = relationship()
    interviews: Mapped[list["Interview"]] = relationship(back_populates="application", order_by="Interview.scheduled_at")
    offer: Mapped["OfferLetter | None"] = relationship(back_populates="application", uselist=False)
    events: Mapped[list["ApplicationEvent"]] = relationship(order_by="ApplicationEvent.id", cascade="all, delete-orphan")


class ApplicationEvent(Base):
    """One row per status transition: the application's audit timeline."""

    __tablename__ = "application_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    from_status: Mapped[ApplicationStatus | None] = mapped_column(Enum(ApplicationStatus, name="application_status"))
    to_status: Mapped[ApplicationStatus] = mapped_column(Enum(ApplicationStatus, name="application_status"))
    actor: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Interview(Base):
    __tablename__ = "interviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    mode: Mapped[str] = mapped_column(String(30))
    location: Mapped[str] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)

    application: Mapped[Application] = relationship(back_populates="interviews")


class OfferLetter(Base):
    __tablename__ = "offer_letters"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), unique=True)
    status: Mapped[OfferStatus] = mapped_column(Enum(OfferStatus, name="offer_status"), default=OfferStatus.PENDING)
    package: Mapped[str | None] = mapped_column(String(100))
    joining_date: Mapped[date | None] = mapped_column(Date)
    file_path: Mapped[str | None] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    application: Mapped[Application] = relationship(back_populates="offer")


class PlacementDrive(Base):
    __tablename__ = "placement_drives"
    __table_args__ = (CheckConstraint("min_cgpa >= 0 AND min_cgpa <= 10", name="ck_drives_min_cgpa"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    company_name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    venue: Mapped[str] = mapped_column(String(200))
    drive_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    min_cgpa: Mapped[float] = mapped_column(Numeric(4, 2), default=0)
    departments: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DriveRegistration(Base):
    __tablename__ = "drive_registrations"
    __table_args__ = (UniqueConstraint("drive_id", "student_id", name="uq_drive_registration"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    drive_id: Mapped[int] = mapped_column(ForeignKey("placement_drives.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    status: Mapped[RegistrationStatus] = mapped_column(
        Enum(RegistrationStatus, name="registration_status"), default=RegistrationStatus.REGISTERED
    )
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    marked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    drive: Mapped[PlacementDrive] = relationship()
    student: Mapped[Student] = relationship()


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[NotificationKind] = mapped_column(Enum(NotificationKind, name="notification_kind"))
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    email_status: Mapped[EmailStatus] = mapped_column(Enum(EmailStatus, name="email_status"), default=EmailStatus.SKIPPED)
    # Set for reminders so the same reminder is never sent twice to the same user.
    dedupe_key: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped[User] = relationship()

    __table_args__ = (UniqueConstraint("user_id", "dedupe_key", name="uq_notification_dedupe"),)


class AnalyticsOutput(Base):
    """Approved analytics result (from the data science team) imported by the placement cell."""

    __tablename__ = "analytics_outputs"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(200))
    approved_by: Mapped[str] = mapped_column(String(150))
    metrics: Mapped[list[dict]] = mapped_column(JSONB, default=list)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
