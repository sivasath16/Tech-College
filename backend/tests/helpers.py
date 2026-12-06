"""Scenario builders that drive the real API (no direct DB inserts), shared by the Phase 8 tests."""
from datetime import date, datetime, timedelta, timezone

from app.core.database import SessionLocal
from app.models import Application, Recruiter, Student
from tests.conftest import PDF, auth, register_recruiter, register_student

ADMIN = ("admin@college.edu", "Admin@12345")
A, S, R = "/api/v1/admin", "/api/v1/student", "/api/v1/recruiter"
JOB = {"title": "Backend Engineer", "job_type": "JOB", "description": "Build and run REST APIs at scale.",
       "location": "Pune", "salary": "8 LPA", "required_skills": ["Python"], "min_cgpa": 6.0,
       "eligible_departments": [], "deadline": str(date.today() + timedelta(days=14))}
STUDENT2 = {"email": "ben@college.edu", "college_id": "cs2026002", "mobile": "9876500000", "full_name": "Ben Joseph"}


def admin(client):
    return auth(client, *ADMIN)


def make_student(client, resume=True, **over):
    register_student(client, **over)
    h = auth(client, over.get("email", "asha@college.edu"))
    if resume:
        r = client.post(f"{S}/resume", files={"file": ("cv.pdf", PDF, "application/pdf")}, headers=h)
        assert r.status_code == 200, r.text
    return h


def make_recruiter(client, email="hr@acme.com", approve=True, **over):
    register_recruiter(client, email=email, **over)
    with SessionLocal() as db:
        rid = db.query(Recruiter).filter(Recruiter.user.has(email=email)).one().id
    if approve:
        assert client.post(f"{A}/recruiters/{rid}/approve", headers=admin(client)).status_code == 200
    return auth(client, email) if approve else None


def make_job(client, recruiter_h, publish=True, **over):
    r = client.post(f"{R}/jobs", json={**JOB, **over}, headers=recruiter_h)
    assert r.status_code == 201, r.text
    if publish:
        assert client.post(f"{A}/jobs/{r.json()['id']}/approve", headers=admin(client)).status_code == 200
    return r.json()["id"]


def apply(client, student_h, job_id):
    r = client.post(f"{S}/applications", json={"job_id": job_id}, headers=student_h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def future(days=2):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def application_count() -> int:
    with SessionLocal() as db:
        return db.query(Application).count()


def student_id(email="asha@college.edu") -> int:
    with SessionLocal() as db:
        return db.query(Student).filter(Student.user.has(email=email)).one().id


def pipeline(client):
    """Student applies; recruiter shortlists, interviews and selects; returns handles for follow-up assertions."""
    rec = make_recruiter(client)
    job = make_job(client, rec)
    stu = make_student(client)
    app_id = apply(client, stu, job)
    assert client.patch(f"{R}/applications/{app_id}/status", json={"status": "SHORTLISTED"}, headers=rec).status_code == 200
    r = client.post(f"{R}/applications/{app_id}/interviews", headers=rec,
                    json={"scheduled_at": future(3), "mode": "Online", "location": "https://meet.example/abc"})
    assert r.status_code == 201, r.text
    for target in ("INTERVIEWED", "SELECTED"):
        assert client.patch(f"{R}/applications/{app_id}/status", json={"status": target}, headers=rec).status_code == 200
    return {"rec": rec, "stu": stu, "job": job, "app": app_id}
