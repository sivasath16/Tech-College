"""Fill a database with a realistic college-sized data set for performance checks.

    createdb placement_portal_perf
    DATABASE_URL=postgresql+psycopg://localhost/placement_portal_perf .venv/bin/alembic upgrade head
    DATABASE_URL=postgresql+psycopg://localhost/placement_portal_perf .venv/bin/python -m scripts.seed_load

Refuses to run unless the database name ends in `_perf` (it never touches the development or production data).
Default volume: 2,000 students, 60 recruiters, 300 postings, ~12,000 applications, 40 drives, 20,000 notifications.
"""
import random
import sys
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import insert, text

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.core.security import hash_password
from app.models import (
    Application, ApplicationEvent, AuditLog, DriveRegistration, Interview, Job, Notification, NotificationKind,
    OfferLetter, PlacementDrive, Recruiter, Student, User,
)
from app.models.enums import (
    ApplicationStatus as AS, EmailStatus, JobType, OfferStatus, PlacementStatus, RegistrationStatus, Role,
    VerificationStatus,
)

DEPTS = ["Computer Science", "Information Technology", "Electronics", "Mechanical", "Civil", "Electrical"]
SKILLS = ["Python", "Java", "SQL", "React", "Docker", "AWS", "C++", "Excel", "CAD", "Embedded C"]


def main(students: int = 2000, recruiters: int = 60, jobs: int = 300, apps: int = 12000) -> None:
    if not engine.url.database.endswith("_perf"):
        sys.exit(f"Refusing to load test data into '{engine.url.database}': the database name must end in _perf")
    rnd = random.Random(7)
    now = datetime.now(timezone.utc)
    pw = hash_password("Passw0rdOK")
    with SessionLocal() as db:
        db.execute(insert(User), [dict(email="admin@college.edu", password_hash=pw, role=Role.ADMIN, is_active=True)])
        u = [dict(email=f"s{i}@college.edu", password_hash=pw, role=Role.STUDENT, is_active=True) for i in range(students)]
        u += [dict(email=f"hr{i}@company{i}.com", password_hash=pw, role=Role.RECRUITER, is_active=True) for i in range(recruiters)]
        db.execute(insert(User), u)
        ids = {r.email: r.id for r in db.execute(text("select id, email from users"))}
        db.execute(insert(Student), [dict(
            user_id=ids[f"s{i}@college.edu"], college_id=f"C{i:05d}", full_name=f"Student {i}", mobile="9876543210",
            department=DEPTS[i % len(DEPTS)], tenth_percent=round(rnd.uniform(60, 98), 2),
            twelfth_percent=round(rnd.uniform(60, 98), 2), degree_cgpa=round(rnd.uniform(5.5, 9.8), 2),
            skills=rnd.sample(SKILLS, 3), resume_path="resumes/x.pdf" if i % 5 else None,
            placement_status=PlacementStatus.NOT_PLACED, is_verified=True) for i in range(students)])
        db.execute(insert(Recruiter), [dict(
            user_id=ids[f"hr{i}@company{i}.com"], company_name=f"Company {i}", contact_person="HR Manager",
            phone="9123456789", company_profile="A company that hires graduates.", logo_path=None,
            verification_status=VerificationStatus.APPROVED) for i in range(recruiters)])
        rec_ids = [r[0] for r in db.execute(text("select id from recruiters order by id"))]
        db.execute(insert(Job), [dict(
            recruiter_id=rec_ids[i % len(rec_ids)], title=f"Role {i}", job_type=JobType.JOB if i % 4 else JobType.INTERNSHIP,
            description="Work on real projects with a friendly team.", location="Pune", salary="8 LPA",
            required_skills=rnd.sample(SKILLS, 3), min_cgpa=rnd.choice([0, 6, 7, 8]),
            eligible_departments=rnd.sample(DEPTS, 3) if i % 3 == 0 else [], deadline=date.today() + timedelta(days=rnd.randint(-5, 60)),
            is_active=True, verification_status=VerificationStatus.APPROVED) for i in range(jobs)])
        job_ids = [r[0] for r in db.execute(text("select id from jobs order by id"))]
        stu_ids = [r[0] for r in db.execute(text("select id from students order by id"))]
        pairs = set()
        while len(pairs) < apps:
            pairs.add((rnd.choice(stu_ids), rnd.choice(job_ids)))
        statuses = [AS.APPLIED] * 5 + [AS.SHORTLISTED] * 2 + [AS.INTERVIEW_SCHEDULED, AS.INTERVIEWED, AS.SELECTED, AS.REJECTED, AS.REJECTED]
        rows = [dict(student_id=s, job_id=j, status=rnd.choice(statuses), applied_at=now - timedelta(days=rnd.randint(0, 40)))
                for s, j in pairs]
        db.execute(insert(Application), rows)
        app_rows = db.execute(text("select id, status from applications order by id")).all()
        db.execute(insert(ApplicationEvent), [dict(application_id=a, from_status=None, to_status=AS.APPLIED, actor="STUDENT")
                                              for a, _ in app_rows])
        db.execute(insert(Interview), [dict(application_id=a, scheduled_at=now + timedelta(days=rnd.randint(-10, 10)),
                                            mode="Online", location="https://meet.example/x")
                                       for a, s in app_rows if s in ("INTERVIEW_SCHEDULED", "INTERVIEWED", "SELECTED")])
        db.execute(insert(OfferLetter), [dict(application_id=a, status=rnd.choice([OfferStatus.ISSUED, OfferStatus.ACCEPTED, OfferStatus.DECLINED]),
                                              package="9 LPA") for a, s in app_rows if s == "SELECTED"])
        db.execute(insert(PlacementDrive), [dict(
            title=f"Drive {i}", company_name=f"Company {i}", description="On campus drive.", venue="Main hall",
            drive_date=now + timedelta(days=rnd.randint(-20, 30)), min_cgpa=rnd.choice([0, 6, 7]), departments=[])
            for i in range(40)])
        drive_ids = [r[0] for r in db.execute(text("select id from placement_drives"))]
        regs = {(d, rnd.choice(stu_ids)) for d in drive_ids for _ in range(100)}
        db.execute(insert(DriveRegistration), [dict(drive_id=d, student_id=s, status=rnd.choice(list(RegistrationStatus)))
                                               for d, s in regs])
        user_ids = [ids[f"s{i}@college.edu"] for i in range(students)]
        db.execute(insert(Notification), [dict(
            user_id=rnd.choice(user_ids), kind=NotificationKind.NEW_JOB, title=f"New job {i}", message="A job matching your profile.",
            is_read=bool(i % 3), email_status=EmailStatus.SKIPPED) for i in range(20000)])
        db.execute(insert(AuditLog), [dict(admin_id=ids["admin@college.edu"], action="DRIVE_UPDATED", entity_type="drive",
                                           entity_id=i % 40, details={"title": "x"}) for i in range(5000)])
        db.commit()
        db.execute(text("ANALYZE"))
        db.commit()
    print(f"Loaded {students} students, {recruiters} recruiters, {jobs} jobs, {apps} applications.")


if __name__ == "__main__":
    main()
