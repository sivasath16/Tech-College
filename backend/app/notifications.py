"""In-app notifications with optional email delivery.

`notify()` stores one Notification per user inside the caller's transaction. When SMTP is configured the email is
queued as PENDING and sent by a background thread after the transaction commits, so a slow mail server never blocks
a request and a rolled-back change never sends an email. Without SMTP the email is logged and marked SKIPPED.
"""
import logging
import smtplib
import ssl
import socket
import threading
from datetime import timedelta
from email.message import EmailMessage
from typing import Iterable

from sqlalchemy import event, select
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import (
    Application, DriveRegistration, EmailStatus, Interview, Notification, NotificationKind, PlacementDrive,
    RegistrationStatus, Student, User,
)
from app.services import utcnow

log = logging.getLogger("placement.notify")


def email_enabled() -> bool:
    return bool(settings.smtp_host)


def send_email(to: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, to, subject
    msg.set_content(body)
    context = ssl.create_default_context()  # verifies the server certificate and host name
    if settings.smtp_port == 465:  # implicit TLS
        client = smtplib.SMTP_SSL(settings.smtp_host, 465, timeout=10, local_hostname=socket.gethostname(),
                                  context=context)
    else:
        client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10, local_hostname=socket.gethostname())
    with client as smtp:
        if settings.smtp_starttls and settings.smtp_port != 465:
            smtp.starttls(context=context)
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(msg)


def notify(db: Session, users: Iterable[User], kind: NotificationKind, title: str, message: str,
           dedupe_key: str | None = None) -> int:
    """Add a notification for every user (skipping inactive users and, with a key, repeats). Returns the count."""
    created = 0
    for user in users:
        if not user.is_active:
            continue
        if dedupe_key and db.scalar(select(Notification.id).where(Notification.user_id == user.id,
                                                                  Notification.dedupe_key == dedupe_key)):
            continue
        status = EmailStatus.PENDING if email_enabled() else EmailStatus.SKIPPED
        db.add(Notification(user_id=user.id, kind=kind, title=title, message=message, email_status=status,
                            dedupe_key=dedupe_key))
        if status == EmailStatus.SKIPPED:
            log.info("EMAIL not sent (SMTP not configured) -> %s : %s", user.email, title)
        else:
            db.info["emails_pending"] = True
        created += 1
    db.flush()
    return created


def deliver_pending_emails() -> dict[str, int]:
    """Send every PENDING email; failures are recorded as FAILED (not retried automatically).

    Each row is claimed with FOR UPDATE SKIP LOCKED and committed after sending, so several workers (one thread is
    started per committed request) can run at once and no email is ever sent twice.
    """
    result = {"sent": 0, "failed": 0}
    while True:
        with SessionLocal() as db:
            n = db.scalar(select(Notification).where(Notification.email_status == EmailStatus.PENDING)
                          .options(joinedload(Notification.user)).order_by(Notification.id).limit(1)
                          .with_for_update(skip_locked=True, of=Notification))
            if n is None:
                return result
            try:
                send_email(n.user.email, n.title, f"{n.message}\n\n-- Placement Portal")
                n.email_status = EmailStatus.SENT
                result["sent"] += 1
            except Exception as exc:  # noqa: BLE001  (any SMTP / network error must not break the portal)
                log.warning("Email to %s failed: %s", n.user.email, exc)
                n.email_status = EmailStatus.FAILED
                result["failed"] += 1
            db.commit()


@event.listens_for(Session, "after_commit")
def _send_after_commit(session: Session) -> None:
    if session.info.pop("emails_pending", False):
        threading.Thread(target=deliver_pending_emails, daemon=True).start()


# ---------- audiences ----------

def eligible_student_users(db: Session, min_cgpa: float, departments: list[str] | None) -> list[User]:
    """Active, verified students who meet a job's or drive's CGPA and department rules."""
    students = db.scalars(select(Student).where(Student.is_verified.is_(True), Student.degree_cgpa >= min_cgpa)
                          .options(joinedload(Student.user))).all()
    wanted = {d.lower() for d in departments or []}
    return [s.user for s in students if not wanted or s.department.lower() in wanted]


# ---------- reminders ----------

def send_reminders(db: Session, hours: int | None = None) -> dict[str, int]:
    """Remind students about interviews and registered drives starting within `hours` (default 24).
    Idempotent: each reminder carries a dedupe key, so running this repeatedly never repeats a message."""
    now = utcnow()
    until = now + timedelta(hours=hours or settings.reminder_hours)
    interviews = db.scalars(
        select(Interview).where(Interview.scheduled_at >= now, Interview.scheduled_at <= until)
        .options(joinedload(Interview.application).joinedload(Application.student).joinedload(Student.user),
                 joinedload(Interview.application).joinedload(Application.job))).all()
    sent_interviews = sum(notify(
        db, [i.application.student.user], NotificationKind.INTERVIEW_REMINDER, "Interview reminder",
        f"Your interview for {i.application.job.title} is on {i.scheduled_at:%d %b %Y at %H:%M} UTC "
        f"({i.mode}: {i.location}).", dedupe_key=f"interview-reminder:{i.id}") for i in interviews)
    regs = db.scalars(
        select(DriveRegistration).join(PlacementDrive)
        .where(PlacementDrive.drive_date >= now, PlacementDrive.drive_date <= until,
               DriveRegistration.status == RegistrationStatus.REGISTERED)
        .options(joinedload(DriveRegistration.drive), joinedload(DriveRegistration.student).joinedload(Student.user))
    ).all()
    sent_drives = sum(notify(
        db, [r.student.user], NotificationKind.DRIVE_REMINDER, "Placement drive reminder",
        f"{r.drive.title} starts on {r.drive.drive_date:%d %b %Y at %H:%M} UTC at {r.drive.venue}.",
        dedupe_key=f"drive-reminder:{r.drive_id}") for r in regs)
    return {"interviews": sent_interviews, "drives": sent_drives}
