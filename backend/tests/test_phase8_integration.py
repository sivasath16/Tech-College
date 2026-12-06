"""Phase 8: cross-module API integration, functional workflows and database relationship checks."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DataError, IntegrityError

from app.core.database import Base, SessionLocal
from app.models import (
    Application, ApplicationEvent, DriveRegistration, Interview, Job, Notification, NotificationKind, OfferLetter,
    PlacementDrive, Recruiter, Student, StudentDocument, User,
)
from tests.conftest import PDF, auth
from tests.helpers import (
    A, JOB, R, S, STUDENT2, admin, apply, future, make_job, make_recruiter, make_student, pipeline, student_id,
)

OFFER = b"%PDF-1.7\n" + b"offer " * 30


def _titles(client, headers):
    return [n["title"] for n in client.get("/api/v1/notifications", headers=headers).json()]


# ---------- end-to-end: Student + Recruiter + Admin ----------

def test_full_placement_lifecycle_across_all_three_roles(client):
    ad = admin(client)
    rec = make_recruiter(client)
    job = make_job(client, rec)
    stu = make_student(client)

    # the student sees the approved job, applies, and the recruiter is told
    listing = client.get(f"{S}/jobs", headers=stu).json()
    assert [j["id"] for j in listing] == [job] and listing[0]["eligible"] is True
    app_id = apply(client, stu, job)
    assert any("New application" in t or "applied" in t.lower() for t in _titles(client, rec))
    assert client.get(f"{R}/applications", headers=rec).json()[0]["student"]["full_name"] == "Asha Rao"

    # recruiter moves the candidate through the pipeline; the student is told at each step
    assert client.patch(f"{R}/applications/{app_id}/status", json={"status": "SHORTLISTED"}, headers=rec).status_code == 200
    r = client.post(f"{R}/applications/{app_id}/interviews", headers=rec,
                    json={"scheduled_at": future(3), "mode": "Online", "location": "https://meet.example/x"})
    assert r.status_code == 201 and r.json()["status"] == "INTERVIEW_SCHEDULED"
    assert client.get(f"{S}/interviews", headers=stu).json()[0]["mode"] == "Online"
    for step in ("INTERVIEWED", "SELECTED"):
        assert client.patch(f"{R}/applications/{app_id}/status", json={"status": step}, headers=rec).status_code == 200
    assert client.get(f"{S}/applications", headers=stu).json()[0]["status"] == "SELECTED"

    # offer letter, acceptance, and the placement cell's view of the outcome
    offer = client.post(f"{R}/applications/{app_id}/offer", headers=rec, data={"package": "12 LPA"},
                        files={"file": ("offer.pdf", OFFER, "application/pdf")})
    assert offer.status_code == 200
    assert client.get(f"{S}/offers/{app_id}/file", headers=stu).content == OFFER
    assert client.post(f"{S}/offers/{app_id}/respond", json={"decision": "ACCEPT"}, headers=stu).json()["status"] == "ACCEPTED"
    assert client.get(f"{S}/profile", headers=stu).json()["placement_status"] == "PLACED"

    stats = client.get(f"{A}/reports/placement-stats", headers=ad).json()
    assert stats["placed"] == 1 and stats["students"] == 1
    companies = client.get(f"{A}/reports/companies", headers=ad).json()
    assert companies[0]["company_name"] == "Acme Corp" and companies[0]["selected"] == 1
    student_row = client.get(f"{A}/students/{student_id()}", headers=ad).json()
    assert student_row["placement_status"] == "PLACED" and student_row["applications"][0]["status"] == "SELECTED"

    # every actor was kept informed and the timeline is complete and ordered
    assert "Interview scheduled: Backend Engineer" in _titles(client, stu)
    assert any("Offer accepted" in t for t in _titles(client, rec))
    with SessionLocal() as db:
        events = [e.to_status.value for e in db.scalars(
            select(ApplicationEvent).where(ApplicationEvent.application_id == app_id).order_by(ApplicationEvent.id))]
    assert events == ["APPLIED", "SHORTLISTED", "INTERVIEW_SCHEDULED", "INTERVIEWED", "SELECTED"]


def test_rejected_and_declined_paths_do_not_place_the_student(client):
    ctx = pipeline(client)
    client.post(f"{R}/applications/{ctx['app']}/offer", headers=ctx["rec"], data={"package": "9 LPA"},
                files={"file": ("o.pdf", OFFER, "application/pdf")})
    assert client.post(f"{S}/offers/{ctx['app']}/respond", json={"decision": "DECLINE"},
                       headers=ctx["stu"]).json()["status"] == "DECLINED"
    assert client.get(f"{S}/profile", headers=ctx["stu"]).json()["placement_status"] == "NOT_PLACED"
    assert client.post(f"{S}/offers/{ctx['app']}/respond", json={"decision": "ACCEPT"},
                       headers=ctx["stu"]).status_code == 409  # a decided offer cannot be flipped


def test_application_rules_hold_across_modules(client):
    rec = make_recruiter(client)
    job = make_job(client, rec)
    other = make_student(client, resume=False, **STUDENT2)
    assert client.post(f"{S}/applications", json={"job_id": job}, headers=other).status_code == 409  # no resume
    stu = make_student(client)
    app_id = apply(client, stu, job)
    assert client.post(f"{S}/applications", json={"job_id": job}, headers=stu).status_code == 409  # duplicate
    # closing the job stops new applications but keeps the existing one
    assert client.post(f"{R}/jobs/{job}/close", headers=rec).status_code == 200
    late = make_student(client, email="cy@college.edu", college_id="cs2026003", mobile="9876500003")
    assert client.post(f"{S}/applications", json={"job_id": job}, headers=late).status_code in (404, 409)
    assert client.get(f"{S}/applications", headers=stu).json()[0]["id"] == app_id
    # invalid transitions are refused, not applied
    assert client.patch(f"{R}/applications/{app_id}/status", json={"status": "SELECTED"}, headers=rec).status_code == 409
    assert client.post(f"{R}/applications/{app_id}/offer", headers=rec, data={"package": "9 LPA"},
                       files={"file": ("o.pdf", OFFER, "application/pdf")}).status_code == 409


def test_unapproved_content_and_accounts_are_invisible_and_inert(client):
    pending = make_recruiter(client, email="new@x.com", approve=False)
    assert pending is None
    rec = make_recruiter(client)
    hidden = make_job(client, rec, publish=False)
    stu = make_student(client)
    assert client.get(f"{S}/jobs", headers=stu).json() == []
    assert client.post(f"{S}/applications", json={"job_id": hidden}, headers=stu).status_code in (404, 409)
    assert client.post(f"{A}/jobs/{hidden}/reject", json={"reason": "Incomplete description"},
                       headers=admin(client)).status_code == 200
    assert client.get(f"{S}/jobs", headers=stu).json() == []


def test_deactivated_student_loses_access_everywhere_but_keeps_history(client):
    ctx = pipeline(client)
    sid = student_id()
    client.patch(f"{A}/students/{sid}/active", json={"is_active": False}, headers=admin(client))
    assert client.get(f"{S}/applications", headers=ctx["stu"]).status_code == 401
    assert client.get(f"{R}/applications", headers=ctx["rec"]).json()[0]["status"] == "SELECTED"


def test_reports_stay_consistent_with_the_data(client):
    ctx = pipeline(client)
    make_student(client, resume=False, **STUDENT2)
    stats = client.get(f"{A}/reports/placement-stats", headers=admin(client)).json()
    assert stats["students"] == 2 and stats["placed"] == 0 and stats["unplaced"] == 2
    assert 0 <= stats["placement_percent"] <= 100
    csv = client.get(f"{A}/reports/companies/export", headers=admin(client))
    assert csv.headers["content-type"].startswith("text/csv") and "Acme Corp" in csv.text


# ---------- database relationships ----------

def _count(model, **where):
    with SessionLocal() as db:
        return db.query(model).filter_by(**where).count()


def test_no_orphan_rows_after_a_full_workflow(client):
    ctx = pipeline(client)
    client.post(f"{R}/applications/{ctx['app']}/offer", headers=ctx["rec"], data={"package": "9 LPA"},
                files={"file": ("o.pdf", OFFER, "application/pdf")})
    client.post(f"{S}/certificates", data={"title": "AWS"}, files={"file": ("a.pdf", PDF, "application/pdf")},
                headers=ctx["stu"])
    client.post(f"{A}/drives", json={"title": "Drive", "company_name": "Globex", "description": "Written test.",
                                     "venue": "Hall", "drive_date": future(4)}, headers=admin(client))
    checked = 0
    with SessionLocal() as db:
        for table in Base.metadata.sorted_tables:
            for fk in table.foreign_keys:
                child, col = table.name, fk.parent.name
                parent, pcol = fk.column.table.name, fk.column.name
                orphans = db.scalar(text(
                    f'SELECT count(*) FROM "{child}" c LEFT JOIN "{parent}" p ON c."{col}" = p."{pcol}" '
                    f'WHERE c."{col}" IS NOT NULL AND p."{pcol}" IS NULL'))
                assert orphans == 0, f"{child}.{col} has {orphans} orphan row(s)"
                checked += 1
    assert checked >= 15


def test_deleting_a_student_removes_everything_that_belongs_to_them(client):
    ctx = pipeline(client)
    client.post(f"{S}/certificates", data={"title": "AWS"}, files={"file": ("a.pdf", PDF, "application/pdf")},
                headers=ctx["stu"])
    drive = client.post(f"{A}/drives", json={"title": "Drive", "company_name": "Globex", "description": "Test round.",
                                             "venue": "Hall", "drive_date": future(4)}, headers=admin(client)).json()
    client.post(f"{S}/drives/{drive['id']}/register", headers=ctx["stu"])
    with SessionLocal() as db:
        db.delete(db.query(User).filter_by(email="asha@college.edu").one())
        db.commit()
    assert _count(Student) == 0 and _count(Application) == 0 and _count(StudentDocument) == 0
    assert _count(DriveRegistration) == 0 and _count(Interview) == 0 and _count(ApplicationEvent) == 0
    assert _count(Notification, kind=NotificationKind.INTERVIEW) == 0
    assert _count(Job) == 1 and _count(Recruiter) == 1 and _count(PlacementDrive) == 1  # others untouched


def test_deleting_a_recruiter_cascades_through_jobs_to_applications(client):
    ctx = pipeline(client)
    client.post(f"{R}/applications/{ctx['app']}/offer", headers=ctx["rec"], data={"package": "9 LPA"},
                files={"file": ("o.pdf", OFFER, "application/pdf")})
    assert _count(OfferLetter) == 1
    with SessionLocal() as db:
        db.delete(db.query(User).filter_by(email="hr@acme.com").one())
        db.commit()
    assert _count(Recruiter) == 0 and _count(Job) == 0 and _count(Application) == 0
    assert _count(OfferLetter) == 0 and _count(Interview) == 0
    assert _count(Student) == 1  # the student account survives


def test_deleting_a_job_removes_its_applications_only(client):
    ctx = pipeline(client)
    second = make_job(client, ctx["rec"], title="Data Engineer")
    apply(client, ctx["stu"], second)
    with SessionLocal() as db:
        db.delete(db.get(Job, ctx["job"]))
        db.commit()
    assert _count(Application) == 1 and _count(Interview) == 0


def test_database_rejects_bad_references_duplicates_and_out_of_range_values(client):
    ctx = pipeline(client)
    with SessionLocal() as db:
        sid = db.query(Student).one().id

    def attempt(fn, error=IntegrityError):
        with SessionLocal() as db:
            with pytest.raises(error):
                fn(db)
                db.commit()

    attempt(lambda db: db.add(Application(student_id=sid, job_id=999999)))                       # missing job
    attempt(lambda db: db.add(Application(student_id=999999, job_id=ctx["job"])))                # missing student
    attempt(lambda db: db.add(Application(student_id=sid, job_id=ctx["job"])))                   # duplicate application
    attempt(lambda db: db.add(OfferLetter(application_id=ctx["app"])) or db.add(OfferLetter(application_id=ctx["app"])))
    attempt(lambda db: db.add(User(email="ASHA@college.edu".lower(), password_hash="x", role="STUDENT")))  # duplicate email
    attempt(lambda db: db.add(Notification(user_id=999999, kind=NotificationKind.JOB_REVIEW, title="t", message="m")))
    attempt(lambda db: setattr(db.get(Student, sid), "degree_cgpa", 11))                          # CHECK: 0-10
    attempt(lambda db: setattr(db.get(Student, sid), "tenth_percent", -1))
    attempt(lambda db: setattr(db.get(Job, ctx["job"]), "min_cgpa", 10.5))
    attempt(lambda db: db.execute(text("UPDATE applications SET status = 'NOT_A_STATUS'")), DataError)
    attempt(lambda db: db.add(User(email=None, password_hash="x", role="STUDENT")))              # NOT NULL


def test_duplicate_college_id_and_notification_dedupe_are_enforced(client):
    make_student(client)
    other = client.post("/api/v1/auth/otp/send", json={"mobile": "9876500000"}).json()["dev_otp"]
    client.post("/api/v1/auth/otp/verify", json={"mobile": "9876500000", "code": other})
    dup = client.post("/api/v1/auth/register/student", json={
        "college_id": "CS2026001", "full_name": "Copy Cat", "email": "copy@college.edu", "mobile": "9876500000",
        "password": "Passw0rdOK", "department": "IT", "tenth_percent": 80, "twelfth_percent": 80, "degree_cgpa": 7,
        "skills": [], "certifications": ""})
    assert dup.status_code == 409
    with SessionLocal() as db:
        uid = db.query(User).filter_by(email="asha@college.edu").one().id
        for _ in range(2):
            db.add(Notification(user_id=uid, kind=NotificationKind.INTERVIEW_REMINDER, title="t", message="m",
                                dedupe_key="same"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_relationship_loading_matches_foreign_keys(client):
    ctx = pipeline(client)
    with SessionLocal() as db:
        a = db.get(Application, ctx["app"])
        assert a.student.college_id == "CS2026001" and a.job.recruiter.company_name == "Acme Corp"
        assert len(a.interviews) == 1 and [e.to_status.value for e in a.events][-1] == "SELECTED"
        assert a.job.recruiter.user.email == "hr@acme.com" and a.student.user.email == "asha@college.edu"
