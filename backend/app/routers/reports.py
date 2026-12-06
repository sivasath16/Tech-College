import csv
import io
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.audit import audit
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import require_roles
from app.models import (
    AnalyticsOutput, Application, ApplicationStatus, DriveRegistration, Job, OfferLetter, OfferStatus,
    PlacementDrive, PlacementStatus, Recruiter, RegistrationStatus, Role, Student, User,
)
from app.notifications import send_reminders
from app.schemas.reports import (
    AnalyticsIn, AnalyticsOut, CompanyRow, DepartmentRow, DriveReportRow, JobSummaryRow, PlacementStats,
)
from app.services import utcnow

router = APIRouter(prefix="/admin", tags=["Reports"])
admin_only = require_roles(Role.ADMIN)
AS = ApplicationStatus


def _pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


PIPELINE = [AS.APPLIED, AS.SHORTLISTED, AS.INTERVIEW_SCHEDULED, AS.INTERVIEWED, AS.SELECTED]


def _reached(a: Application, stage: ApplicationStatus) -> bool:
    """True if the application is at, or ever got as far as, `stage`. A rejected application keeps the furthest
    stage it reached, read from its status history; applications that predate the history fall back on status."""
    seen = [PIPELINE.index(x) for x in [a.status, *(e.to_status for e in a.events)] if x in PIPELINE]
    return max(seen, default=0) >= PIPELINE.index(stage)


def _students(db: Session) -> list[Student]:
    return list(db.scalars(select(Student)))


def _apps(db: Session) -> list[Application]:
    return list(db.scalars(select(Application).options(joinedload(Application.job).joinedload(Job.recruiter),
                                                       joinedload(Application.student), joinedload(Application.offer),
                                                       joinedload(Application.events))).unique())


# ---------- report builders (shared by the JSON and CSV endpoints) ----------

def placement_stats(db: Session) -> PlacementStats:
    students, apps = _students(db), _apps(db)
    placed = sum(s.placement_status == PlacementStatus.PLACED for s in students)
    by_status = {s.value: 0 for s in AS}
    for a in apps:
        by_status[a.status.value] += 1
    offers = [a.offer for a in apps if a.offer]
    offers_by = {s.value: 0 for s in OfferStatus}
    for o in offers:
        offers_by[o.status.value] += 1
    decided = offers_by["ACCEPTED"] + offers_by["DECLINED"]
    applied = len({a.student_id for a in apps})
    return PlacementStats(
        students=len(students), placed=placed, unplaced=len(students) - placed,
        placement_percent=_pct(placed, len(students)), students_applied=applied, applications=len(apps),
        applications_by_status=by_status, selection_rate=_pct(by_status["SELECTED"], len(apps)),
        offers_by_status=offers_by, offer_acceptance_rate=_pct(offers_by["ACCEPTED"], decided),
        avg_applications_per_student=round(len(apps) / len(students), 2) if students else 0.0)


def department_report(db: Session) -> list[DepartmentRow]:
    groups: dict[str, list[Student]] = defaultdict(list)
    names: dict[str, str] = {}
    for s in _students(db):
        key = s.department.strip().lower()
        names.setdefault(key, s.department.strip())
        groups[key].append(s)
    apps_by_student = defaultdict(list)
    for a in _apps(db):
        apps_by_student[a.student_id].append(a)
    rows = []
    for key, members in groups.items():
        placed = sum(s.placement_status == PlacementStatus.PLACED for s in members)
        apps = [a for s in members for a in apps_by_student[s.id]]
        rows.append(DepartmentRow(
            department=names[key], students=len(members), placed=placed, placement_percent=_pct(placed, len(members)),
            applications=len(apps), selected=sum(a.status == AS.SELECTED for a in apps),
            avg_cgpa=round(sum(float(s.degree_cgpa) for s in members) / len(members), 2)))
    return sorted(rows, key=lambda r: (-r.placement_percent, r.department))


def company_report(db: Session) -> list[CompanyRow]:
    recruiters = list(db.scalars(select(Recruiter).order_by(Recruiter.company_name)))
    jobs_per = dict(db.execute(select(Job.recruiter_id, func.count()).group_by(Job.recruiter_id)).all())
    by_company = defaultdict(list)
    for a in _apps(db):
        by_company[a.job.recruiter_id].append(a)
    rows = []
    for r in recruiters:
        apps = by_company[r.id]
        selected = sum(a.status == AS.SELECTED for a in apps)
        rows.append(CompanyRow(
            recruiter_id=r.id, company_name=r.company_name, jobs=jobs_per.get(r.id, 0), applications=len(apps),
            shortlisted=sum(_reached(a, AS.SHORTLISTED) for a in apps),
            interviewed=sum(_reached(a, AS.INTERVIEWED) for a in apps), selected=selected,
            offers_issued=sum(a.offer is not None for a in apps),
            offers_accepted=sum(a.offer is not None and a.offer.status == OfferStatus.ACCEPTED for a in apps),
            selection_rate=_pct(selected, len(apps))))
    return sorted(rows, key=lambda r: (-r.selected, r.company_name))


def drive_report(db: Session) -> list[DriveReportRow]:
    students = _students(db)
    counts: dict[int, dict[RegistrationStatus, int]] = defaultdict(dict)
    for did, st, n in db.execute(select(DriveRegistration.drive_id, DriveRegistration.status, func.count())
                                 .group_by(DriveRegistration.drive_id, DriveRegistration.status)):
        counts[did][st] = n
    now, rows = utcnow(), []
    for d in db.scalars(select(PlacementDrive).order_by(PlacementDrive.drive_date.desc())):
        wanted = {x.lower() for x in d.departments}
        eligible = sum(float(s.degree_cgpa) >= float(d.min_cgpa) and s.is_verified
                       and (not wanted or s.department.lower() in wanted) for s in students)
        c = counts[d.id]
        registered, present, absent = sum(c.values()), c.get(RegistrationStatus.PRESENT, 0), c.get(RegistrationStatus.ABSENT, 0)
        rows.append(DriveReportRow(
            drive_id=d.id, title=d.title, company_name=d.company_name, drive_date=d.drive_date,
            started=d.drive_date <= now, eligible_students=eligible, registered=registered,
            registration_rate=_pct(registered, eligible), present=present, absent=absent,
            attendance_percent=_pct(present, present + absent)))
    return rows


def application_summary(db: Session) -> list[JobSummaryRow]:
    by_job = defaultdict(list)
    for a in _apps(db):
        by_job[a.job_id].append(a)
    rows = []
    for job in db.scalars(select(Job).options(joinedload(Job.recruiter)).order_by(Job.id)):
        apps = by_job[job.id]
        rows.append(JobSummaryRow(
            job_id=job.id, title=job.title, company_name=job.recruiter.company_name, applicants=len(apps),
            shortlisted=sum(a.status == AS.SHORTLISTED for a in apps),
            interviewed=sum(a.status in (AS.INTERVIEW_SCHEDULED, AS.INTERVIEWED) for a in apps),
            selected=sum(a.status == AS.SELECTED for a in apps), rejected=sum(a.status == AS.REJECTED for a in apps)))
    return sorted(rows, key=lambda r: (-r.applicants, r.job_id))


# ---------- endpoints ----------

@router.get("/reports/placement-stats", response_model=PlacementStats)
def get_placement_stats(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return placement_stats(db)


@router.get("/reports/departments", response_model=list[DepartmentRow])
def get_department_report(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return department_report(db)


@router.get("/reports/companies", response_model=list[CompanyRow])
def get_company_report(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return company_report(db)


@router.get("/reports/drives", response_model=list[DriveReportRow])
def get_drive_report(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return drive_report(db)


@router.get("/reports/applications", response_model=list[JobSummaryRow])
def get_application_summary(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return application_summary(db)


CSV_REPORTS = {"departments": department_report, "companies": company_report, "drives": drive_report,
               "applications": application_summary}


@router.get("/reports/{name}/export")
def export_report(name: str, db: Session = Depends(get_db), admin: User = Depends(admin_only)):
    """Download a report as CSV (departments, companies, drives or applications)."""
    if name not in CSV_REPORTS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown report. Choose one of: {', '.join(CSV_REPORTS)}")
    rows = [r.model_dump(mode="json") for r in CSV_REPORTS[name](db)]
    out = io.StringIO()
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            # Prefix cells that a spreadsheet would execute as a formula.
            writer.writerow({k: f"'{v}" if isinstance(v, str) and v and v[0] in "=+-@\t\r" else v
                             for k, v in row.items()})
    audit(db, admin, "REPORT_EXPORTED", "report", None, report=name, rows=len(rows))
    db.commit()
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}_report.csv"'})


# ---------- approved analytics outputs (imported from the data science team) ----------

@router.get("/analytics", response_model=list[AnalyticsOut])
def list_analytics(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return db.scalars(select(AnalyticsOutput).order_by(AnalyticsOutput.id.desc())).all()


@router.post("/analytics", response_model=AnalyticsOut, status_code=status.HTTP_201_CREATED)
def import_analytics(body: AnalyticsIn, db: Session = Depends(get_db), admin: User = Depends(admin_only)):
    item = AnalyticsOutput(title=body.title.strip(), description=body.description, source=body.source.strip(),
                           approved_by=body.approved_by.strip(), uploaded_by=admin.id,
                           metrics=[m.model_dump() for m in body.metrics])
    db.add(item)
    db.flush()
    audit(db, admin, "ANALYTICS_IMPORTED", "analytics", item.id, title=item.title, approved_by=item.approved_by)
    db.commit()
    return item


@router.delete("/analytics/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_analytics(item_id: int, db: Session = Depends(get_db), admin: User = Depends(admin_only)):
    item = db.get(AnalyticsOutput, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Analytics output not found")
    audit(db, admin, "ANALYTICS_REMOVED", "analytics", item.id, title=item.title)
    db.delete(item)
    db.commit()


# ---------- reminders ----------

@router.post("/reminders/run")
def run_reminders(hours: int | None = None, db: Session = Depends(get_db), admin: User = Depends(admin_only)):
    """Send interview and drive reminders for events starting in the next `hours` (default 24). Idempotent."""
    if hours is not None and not 1 <= hours <= 168:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "hours must be between 1 and 168")
    result = send_reminders(db, hours)
    audit(db, admin, "REMINDERS_RUN", "reminders", None, hours=hours or settings.reminder_hours, **{
        k: v for k, v in result.items() if isinstance(v, int)})
    db.commit()
    return result
