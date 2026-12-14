import csv
import io
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import audit
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import require_roles
from app.models import (
    AnalyticsOutput, Application, ApplicationEvent, ApplicationStatus, DriveRegistration, Job, OfferLetter, OfferStatus,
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


def _reached(stage: ApplicationStatus):
    """SQL condition: the application is at, or ever got as far as, `stage`. A rejected application keeps the
    furthest stage it reached, read from its status history (`application_events`)."""
    later = PIPELINE[PIPELINE.index(stage):]
    ever = select(ApplicationEvent.id).where(ApplicationEvent.application_id == Application.id,
                                            ApplicationEvent.to_status.in_(later)).exists()
    return Application.status.in_(later) | ever


def _students(db: Session) -> list[Student]:
    return list(db.scalars(select(Student)))


# ---------- report builders (shared by the JSON and CSV endpoints) ----------
# Every figure is aggregated by PostgreSQL: a report costs a handful of queries however many rows there are.

def placement_stats(db: Session) -> PlacementStats:
    students, placed = db.execute(select(func.count(), func.count().filter(
        Student.placement_status == PlacementStatus.PLACED)).select_from(Student)).one()
    applications, applied = db.execute(select(func.count(), func.count(func.distinct(Application.student_id)))
                                       .select_from(Application)).one()
    by_status = {s.value: 0 for s in AS}
    by_status.update({k.value: v for k, v in db.execute(
        select(Application.status, func.count()).group_by(Application.status))})
    offers_by = {s.value: 0 for s in OfferStatus}
    offers_by.update({k.value: v for k, v in db.execute(
        select(OfferLetter.status, func.count()).group_by(OfferLetter.status))})
    decided = offers_by["ACCEPTED"] + offers_by["DECLINED"]
    return PlacementStats(
        students=students, placed=placed, unplaced=students - placed,
        placement_percent=_pct(placed, students), students_applied=applied, applications=applications,
        applications_by_status=by_status, selection_rate=_pct(by_status["SELECTED"], applications),
        offers_by_status=offers_by, offer_acceptance_rate=_pct(offers_by["ACCEPTED"], decided),
        avg_applications_per_student=round(applications / students, 2) if students else 0.0)


def department_report(db: Session) -> list[DepartmentRow]:
    key = func.lower(func.trim(Student.department))
    apps = {k: (n, sel) for k, n, sel in db.execute(
        select(key, func.count(Application.id), func.count(Application.id).filter(Application.status == AS.SELECTED))
        .select_from(Application).join(Student, Application.student_id == Student.id).group_by(key))}
    rows = []
    for k, name, n, placed, cgpa in db.execute(select(
            key, func.min(func.trim(Student.department)), func.count(),
            func.count().filter(Student.placement_status == PlacementStatus.PLACED), func.avg(Student.degree_cgpa))
            .group_by(key)):
        applications, selected = apps.get(k, (0, 0))
        rows.append(DepartmentRow(
            department=name, students=n, placed=placed, placement_percent=_pct(placed, n),
            applications=applications, selected=selected, avg_cgpa=round(float(cgpa), 2)))
    return sorted(rows, key=lambda r: (-r.placement_percent, r.department))


def company_report(db: Session) -> list[CompanyRow]:
    jobs_per = dict(db.execute(select(Job.recruiter_id, func.count()).group_by(Job.recruiter_id)).all())
    stats = {rid: row for rid, *row in db.execute(
        select(Job.recruiter_id, func.count(Application.id),
               func.count().filter(_reached(AS.SHORTLISTED)), func.count().filter(_reached(AS.INTERVIEWED)),
               func.count().filter(Application.status == AS.SELECTED),
               func.count(OfferLetter.id), func.count().filter(OfferLetter.status == OfferStatus.ACCEPTED))
        .select_from(Application).join(Job, Application.job_id == Job.id)
        .outerjoin(OfferLetter, OfferLetter.application_id == Application.id).group_by(Job.recruiter_id))}
    rows = []
    for r in db.scalars(select(Recruiter).order_by(Recruiter.company_name)):
        total, shortlisted, interviewed, selected, issued, accepted = stats.get(r.id, (0,) * 6)
        rows.append(CompanyRow(
            recruiter_id=r.id, company_name=r.company_name, jobs=jobs_per.get(r.id, 0), applications=total,
            shortlisted=shortlisted, interviewed=interviewed, selected=selected, offers_issued=issued,
            offers_accepted=accepted, selection_rate=_pct(selected, total)))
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
    count = lambda *statuses: func.count().filter(Application.status.in_(statuses))
    rows = [JobSummaryRow(job_id=j, title=t, company_name=c, applicants=n, shortlisted=sh, interviewed=iv, selected=se,
                          rejected=rj)
            for j, t, c, n, sh, iv, se, rj in db.execute(
                select(Job.id, Job.title, Recruiter.company_name, func.count(Application.id), count(AS.SHORTLISTED),
                       count(AS.INTERVIEW_SCHEDULED, AS.INTERVIEWED), count(AS.SELECTED), count(AS.REJECTED))
                .select_from(Job).join(Recruiter, Job.recruiter_id == Recruiter.id)
                .outerjoin(Application, Application.job_id == Job.id).group_by(Job.id, Recruiter.company_name))]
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
