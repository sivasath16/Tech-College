from datetime import datetime, timedelta, timezone

import pytest

from app import notifications
from app.core.config import settings
from app.core.database import SessionLocal
from app.models import DriveRegistration, Notification, PlacementDrive, User
from tests.conftest import auth
from tests.test_phase6 import _apply, _drive, _interview, _move, _offer, _select, SECOND
from tests.test_recruiter import ADMIN, JOB, _job, _recruiter, _student

A = "/api/v1/admin"
S = "/api/v1/student"
R = "/api/v1/recruiter"
N = "/api/v1/notifications"
THIRD = {"email": "eli@college.edu", "college_id": "ee2026003", "mobile": "9876500001", "department": "Electronics",
         "degree_cgpa": 7.2}
SECOND_CS = {**SECOND, "degree_cgpa": 9.0}


def _inbox(client, h, **params):
    return client.get(N, params=params, headers=h).json()


def _titles(client, h):
    return [n["title"] for n in _inbox(client, h)]


def _admin(client):
    return auth(client, *ADMIN)


# ---------- placement statistics and application summaries ----------

def _scenario(client):
    """Asha (CS) and Ben (CS) and Eli (Electronics). Asha is placed at Acme; Ben is rejected; Eli never applies."""
    hr = _recruiter(client)
    asha, ben, eli = _student(client), _student(client, **SECOND_CS), _student(client, **THIRD)
    job_id = _job(client, hr, eligible_departments=[], min_cgpa=7)
    asha_app = _select(client, hr, asha, job_id)
    _offer(client, hr, asha_app)
    client.post(f"{S}/offers/{asha_app}/respond", json={"decision": "ACCEPT"}, headers=asha)
    ben_app = _apply(client, ben, job_id)
    _move(client, hr, ben_app, "SHORTLISTED")
    _move(client, hr, ben_app, "REJECTED")
    return hr, asha, ben, eli, job_id


def test_placement_stats(client):
    _scenario(client)
    s = client.get(f"{A}/reports/placement-stats", headers=_admin(client)).json()
    assert (s["students"], s["placed"], s["unplaced"], s["placement_percent"]) == (3, 1, 2, 33.3)
    assert (s["applications"], s["students_applied"], s["avg_applications_per_student"]) == (2, 2, 0.67)
    assert s["applications_by_status"]["SELECTED"] == 1 and s["applications_by_status"]["REJECTED"] == 1
    assert s["selection_rate"] == 50 and s["offers_by_status"]["ACCEPTED"] == 1 and s["offer_acceptance_rate"] == 100


def test_stats_with_no_data_do_not_divide_by_zero(client):
    s = client.get(f"{A}/reports/placement-stats", headers=_admin(client)).json()
    assert s["students"] == 0 and s["placement_percent"] == 0 and s["selection_rate"] == 0
    for name in ("departments", "companies", "drives", "applications"):
        assert client.get(f"{A}/reports/{name}", headers=_admin(client)).json() == []


def test_department_report(client):
    _scenario(client)
    rows = {r["department"]: r for r in client.get(f"{A}/reports/departments", headers=_admin(client)).json()}
    cs, ec = rows["Computer Science"], rows["Electronics"]
    assert (cs["students"], cs["placed"], cs["placement_percent"], cs["applications"], cs["selected"]) == (2, 1, 50, 2, 1)
    assert cs["avg_cgpa"] == 8.7  # (8.4 + 9.0) / 2
    assert (ec["students"], ec["placed"], ec["placement_percent"], ec["applications"]) == (1, 0, 0, 0)


def test_department_names_are_grouped_case_insensitively(client):
    _student(client)
    _student(client, **SECOND, department="computer science")
    rows = client.get(f"{A}/reports/departments", headers=_admin(client)).json()
    assert len(rows) == 1 and rows[0]["students"] == 2


def test_company_report_counts_stages_from_history(client):
    _scenario(client)
    [row] = client.get(f"{A}/reports/companies", headers=_admin(client)).json()
    assert row["company_name"] == "Acme Corp"
    # Ben was shortlisted and then rejected: he still counts as having reached the shortlist stage
    assert (row["jobs"], row["applications"], row["shortlisted"], row["interviewed"], row["selected"]) == (1, 2, 2, 1, 1)
    assert (row["offers_issued"], row["offers_accepted"], row["selection_rate"]) == (1, 1, 50)


def test_application_summary_by_job(client):
    _, _, _, _, job_id = _scenario(client)
    [row] = client.get(f"{A}/reports/applications", headers=_admin(client)).json()
    assert row["job_id"] == job_id and (row["applicants"], row["selected"], row["rejected"]) == (2, 1, 1)


def test_drive_report_participation(client):
    asha, ben, _ = _student(client), _student(client, **SECOND_CS), _student(client, **THIRD)
    drive_id = _drive(min_cgpa=8, days=3)  # Eli (7.2) is not eligible
    for h in (asha, ben):
        client.post(f"{S}/drives/{drive_id}/register", headers=h)
    with SessionLocal() as db:
        db.get(PlacementDrive, drive_id).drive_date = datetime.now(timezone.utc) - timedelta(hours=1)
        regs = [r.id for r in db.query(DriveRegistration).order_by(DriveRegistration.id)]
        db.commit()
    for reg, st in zip(regs, ("PRESENT", "ABSENT")):
        client.patch(f"{A}/drives/{drive_id}/registrations/{reg}/attendance", json={"status": st}, headers=_admin(client))
    [row] = client.get(f"{A}/reports/drives", headers=_admin(client)).json()
    assert (row["eligible_students"], row["registered"], row["registration_rate"]) == (2, 2, 100)
    assert (row["present"], row["absent"], row["attendance_percent"], row["started"]) == (1, 1, 50, True)


def test_csv_export(client):
    _scenario(client)
    r = client.get(f"{A}/reports/departments/export", headers=_admin(client))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "departments_report.csv" in r.headers["content-disposition"]
    lines = r.text.strip().splitlines()
    assert lines[0] == "department,students,placed,placement_percent,applications,selected,avg_cgpa"
    assert any(line.startswith("Computer Science,2,1,50.0") for line in lines)
    assert client.get(f"{A}/reports/secrets/export", headers=_admin(client)).status_code == 404


def test_csv_export_neutralises_spreadsheet_formulas(client):
    _student(client, department="=HYPERLINK(\"http://evil\")")
    text = client.get(f"{A}/reports/departments/export", headers=_admin(client)).text
    assert "\n'=HYPERLINK" in text or "\n\"'=HYPERLINK" in text


def test_reports_require_admin(client):
    hr, asha = _recruiter(client), _student(client)
    paths = ["reports/placement-stats", "reports/departments", "reports/companies", "reports/drives",
             "reports/applications", "reports/departments/export", "analytics"]
    for path in paths:
        assert client.get(f"{A}/{path}").status_code == 401
        for h in (hr, asha):
            assert client.get(f"{A}/{path}", headers=h).status_code == 403
    assert client.post(f"{A}/reminders/run", headers=asha).status_code == 403


# ---------- approved analytics outputs ----------

OUTPUT = {"title": "Placement likelihood model", "description": "Model validated on 2025 batch",
          "source": "Data Science team", "approved_by": "Dr. Mehta",
          "metrics": [{"label": "Model accuracy", "value": 0.87}, {"label": "Top skill gap", "value": "SQL"},
                      {"label": "Predicted placement rate", "value": 78, "unit": "%"}]}


def test_analytics_import_list_delete(client):
    admin = _admin(client)
    created = client.post(f"{A}/analytics", json=OUTPUT, headers=admin)
    assert created.status_code == 201 and created.json()["approved_by"] == "Dr. Mehta"
    assert [m["label"] for m in created.json()["metrics"]][0] == "Model accuracy"
    assert len(client.get(f"{A}/analytics", headers=admin).json()) == 1
    assert client.delete(f"{A}/analytics/{created.json()['id']}", headers=admin).status_code == 204
    assert client.delete(f"{A}/analytics/{created.json()['id']}", headers=admin).status_code == 404
    actions = {e["action"] for e in client.get(f"{A}/audit-logs", headers=admin).json()}
    assert {"ANALYTICS_IMPORTED", "ANALYTICS_REMOVED"} <= actions


@pytest.mark.parametrize("change", [
    {"approved_by": ""}, {"approved_by": None}, {"metrics": []}, {"title": "ab"},
    {"metrics": [{"label": "", "value": 1}]}, {"metrics": [{"label": "x", "value": "  "}]},
    {"metrics": [{"label": "x", "value": {"nested": 1}}]},
])
def test_analytics_validation(client, change):
    body = {**OUTPUT, **change}
    body = {k: v for k, v in body.items() if v is not None}
    assert client.post(f"{A}/analytics", json=body, headers=_admin(client)).status_code == 422


# ---------- in-app notifications ----------

def test_new_job_notifies_only_eligible_students_and_the_recruiter(client):
    hr = _recruiter(client)
    asha, ben, eli = _student(client), _student(client, **SECOND_CS), _student(client, **THIRD)
    _job(client, hr, min_cgpa=8, eligible_departments=["Computer Science"])
    assert _titles(client, asha) == ["New job: Backend Engineer"]
    assert _titles(client, ben) == ["New job: Backend Engineer"]
    assert _titles(client, eli) == []  # Electronics, CGPA 7.2: not eligible
    assert _titles(client, hr) == ["Posting approved: Backend Engineer"]


def test_expired_or_closed_job_is_not_announced_and_rejection_reaches_recruiter(client):
    hr = _recruiter(client)
    asha = _student(client)
    r = client.post(f"{R}/jobs", json={**JOB, "eligible_departments": []}, headers=hr)
    reject = client.post(f"{A}/jobs/{r.json()['id']}/reject", json={"reason": "Salary missing"}, headers=_admin(client))
    assert reject.status_code == 200
    assert _titles(client, asha) == []
    [n] = _inbox(client, hr)
    assert n["title"] == "Posting rejected: Backend Engineer" and "Salary missing" in n["message"]
    closed = client.post(f"{R}/jobs", json={**JOB, "eligible_departments": []}, headers=hr).json()["id"]
    client.post(f"{R}/jobs/{closed}/close", headers=hr)
    client.post(f"{A}/jobs/{closed}/approve", headers=_admin(client))
    assert _titles(client, asha) == []


def test_new_drive_notifies_eligible_students(client):
    asha, eli = _student(client), _student(client, **THIRD)
    body = {"title": "Acme Drive", "company_name": "Acme", "description": "Aptitude and interviews",
            "venue": "Hall 1", "drive_date": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat(),
            "min_cgpa": 8, "departments": ["Computer Science"]}
    assert client.post(f"{A}/drives", json=body, headers=_admin(client)).status_code == 201
    assert _titles(client, asha) == ["New placement drive: Acme Drive"]
    assert _titles(client, eli) == []


def test_application_lifecycle_notifications(client):
    hr = _recruiter(client)
    asha = _student(client)
    job_id = _job(client, hr)
    app_id = _apply(client, asha, job_id)
    assert "New application: Backend Engineer" in _titles(client, hr)
    _move(client, hr, app_id, "SHORTLISTED")
    assert _interview(client, hr, app_id).status_code == 201
    _move(client, hr, app_id, "INTERVIEWED")
    _move(client, hr, app_id, "SELECTED")
    _offer(client, hr, app_id)
    titles = _titles(client, asha)
    assert titles[:5] == ["Offer letter: Backend Engineer", "Application update: Backend Engineer",
                          "Application update: Backend Engineer", "Interview scheduled: Backend Engineer",
                          "Application update: Backend Engineer"]
    messages = [n["message"] for n in _inbox(client, asha)]
    assert any("Selected" in m for m in messages) and any("Interview Scheduled" not in m for m in messages)
    client.post(f"{S}/offers/{app_id}/respond", json={"decision": "DECLINE"}, headers=asha)
    assert _titles(client, hr)[0] == "Offer declined: Backend Engineer"


def test_failed_transition_sends_no_notification(client):
    hr = _recruiter(client)
    asha = _student(client)
    app_id = _apply(client, asha, _job(client, hr))
    before = len(_inbox(client, asha))
    assert _move(client, hr, app_id, "SELECTED").status_code == 409
    assert len(_inbox(client, asha)) == before


def test_inbox_read_state_and_privacy(client):
    hr = _recruiter(client)
    asha, ben = _student(client), _student(client, **SECOND_CS)
    _job(client, hr)
    assert client.get(f"{N}/unread-count", headers=asha).json() == {"unread": 1}
    [n] = _inbox(client, asha)
    assert n["is_read"] is False and n["email_status"] == "SKIPPED"
    assert client.post(f"{N}/{n['id']}/read", headers=ben).status_code == 404  # someone else's
    assert client.post(f"{N}/{n['id']}/read", headers=asha).json()["is_read"] is True
    assert client.get(f"{N}/unread-count", headers=asha).json() == {"unread": 0}
    assert _inbox(client, asha, unread_only=True) == []
    assert client.get(f"{N}/unread-count", headers=ben).json() == {"unread": 1}
    assert client.post(f"{N}/read-all", headers=ben).json() == {"marked": 1}
    assert client.get(f"{N}/unread-count", headers=ben).json() == {"unread": 0}
    assert client.get(N).status_code == 401 and client.post(f"{N}/read-all").status_code == 401


def test_deactivated_student_is_not_notified(client):
    hr = _recruiter(client)
    _student(client)
    with SessionLocal() as db:
        db.query(User).filter(User.email == "asha@college.edu").update({"is_active": False})
        db.commit()
    _job(client, hr)
    with SessionLocal() as db:
        assert db.query(Notification).count() == 1  # only the recruiter's approval notice


# ---------- reminders ----------

def _interview_at(client, hr, app_id, hours):
    when = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()
    return client.post(f"{R}/applications/{app_id}/interviews", headers=hr,
                       json={"scheduled_at": when, "mode": "Online", "location": "https://meet.example.com/x"})


def test_interview_reminders_are_sent_once_and_only_inside_the_window(client):
    hr = _recruiter(client)
    asha, ben = _student(client), _student(client, **SECOND_CS)
    job_id = _job(client, hr)
    soon, later = _apply(client, asha, job_id), _apply(client, ben, job_id)
    for app_id, hours in ((soon, 5), (later, 60)):
        _move(client, hr, app_id, "SHORTLISTED")
        assert _interview_at(client, hr, app_id, hours).status_code == 201
    admin = _admin(client)
    assert client.post(f"{A}/reminders/run", headers=admin).json() == {"interviews": 1, "drives": 0}
    assert client.post(f"{A}/reminders/run", headers=admin).json() == {"interviews": 0, "drives": 0}  # idempotent
    assert "Interview reminder" in _titles(client, asha)
    assert "Interview reminder" not in _titles(client, ben)
    assert client.post(f"{A}/reminders/run?hours=72", headers=admin).json()["interviews"] == 1  # now Ben's too
    assert "Interview reminder" in _titles(client, ben)


def test_drive_reminders_go_to_registered_students_only(client):
    asha, ben = _student(client), _student(client, **SECOND_CS)
    drive_id = _drive(days=2)  # registration is open now; the drive is moved to 3 hours from now below
    client.post(f"{S}/drives/{drive_id}/register", headers=asha)
    with SessionLocal() as db:
        db.get(PlacementDrive, drive_id).drive_date = datetime.now(timezone.utc) + timedelta(hours=3)
        db.commit()
    assert client.post(f"{A}/reminders/run", headers=_admin(client)).json() == {"interviews": 0, "drives": 1}
    assert "Placement drive reminder" in _titles(client, asha)
    assert "Placement drive reminder" not in _titles(client, ben)


def test_reminder_hours_validation(client):
    admin = _admin(client)
    for hours in (0, 169, -1):
        assert client.post(f"{A}/reminders/run?hours={hours}", headers=admin).status_code == 422


# ---------- email delivery ----------

@pytest.fixture()
def smtp(monkeypatch):
    """Pretend an SMTP server is configured; capture sent mail and stop the background thread from racing the test."""
    sent = []
    monkeypatch.setattr(settings, "smtp_host", "smtp.test")
    monkeypatch.setattr(notifications, "send_email", lambda to, subject, body: sent.append((to, subject, body)))
    real = notifications.deliver_pending_emails
    monkeypatch.setattr(notifications, "deliver_pending_emails", lambda: None)
    return sent, real


def test_emails_are_queued_then_delivered(client, smtp):
    sent, deliver = smtp
    hr = _recruiter(client)
    _student(client)
    _job(client, hr)
    with SessionLocal() as db:
        assert {n.email_status.value for n in db.query(Notification)} == {"PENDING"}
    assert deliver() == {"sent": 2, "failed": 0}
    assert sorted(to for to, _, _ in sent) == ["asha@college.edu", "hr@acme.com"]
    assert all(body.endswith("-- Placement Portal") for _, _, body in sent)
    with SessionLocal() as db:
        assert {n.email_status.value for n in db.query(Notification)} == {"SENT"}
    assert deliver() == {"sent": 0, "failed": 0}  # nothing left to send


def test_email_failure_is_recorded_and_does_not_break_the_request(client, smtp, monkeypatch):
    _, deliver = smtp

    def boom(*_):
        raise OSError("connection refused")

    monkeypatch.setattr(notifications, "send_email", boom)
    hr = _recruiter(client)
    _student(client)
    assert _job(client, hr)  # the approval request itself succeeded
    assert deliver() == {"sent": 0, "failed": 2}
    with SessionLocal() as db:
        assert {n.email_status.value for n in db.query(Notification)} == {"FAILED"}
    assert len(_inbox(client, hr)) == 1  # the in-app notification is unaffected


def test_concurrent_delivery_never_sends_an_email_twice(client, smtp, monkeypatch):
    import threading
    import time

    sent, deliver = smtp
    hr = _recruiter(client)
    _student(client)
    _student(client, **SECOND_CS)
    _job(client, hr)  # 3 queued emails
    lock = threading.Lock()

    def slow_send(to, subject, body):
        time.sleep(0.2)  # long enough for both workers to be inside the loop at the same time
        with lock:
            sent.append(to)

    monkeypatch.setattr(notifications, "send_email", slow_send)
    sent.clear()
    results = []
    workers = [threading.Thread(target=lambda: results.append(deliver())) for _ in range(3)]
    [w.start() for w in workers]
    [w.join() for w in workers]
    assert sorted(sent) == ["asha@college.edu", "ben@college.edu", "hr@acme.com"]
    assert sum(r["sent"] for r in results) == 3
