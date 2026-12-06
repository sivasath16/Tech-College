"""Phase 8: audit logging of administrative and security-relevant actions."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import AuditLog, DriveRegistration, PlacementDrive, Recruiter
from tests.conftest import auth, login, register_recruiter
from tests.helpers import A, ADMIN, S, admin, future, make_job, make_recruiter, make_student, pipeline, student_id

ANALYTICS = {"title": "Placement forecast", "source": "Data Science team", "approved_by": "Dr. Rao",
             "metrics": [{"label": "Predicted placement rate", "value": 82.5, "unit": "%"}]}
DRIVE = {"title": "Campus drive", "company_name": "Globex", "description": "Written test and interviews.",
         "venue": "Main hall", "drive_date": future(5), "min_cgpa": 0, "departments": [], "announce": False}


def _log(action=None):
    with SessionLocal() as db:
        q = db.query(AuditLog).order_by(AuditLog.id)
        rows = q.filter(AuditLog.action == action).all() if action else q.all()
        return [(r.action, r.entity_type, r.entity_id, r.admin_id, r.ip_address, r.details) for r in rows]


def _actions():
    return [r[0] for r in _log()]


def test_every_admin_mutation_is_audited(client):
    ctx = pipeline(client)
    ad = admin(client)
    pending = register_recruiter(client, email="hr@initech.com", company_name="Initech").json()["recruiter"]["id"]
    rejected = register_recruiter(client, email="hr@umbrella.com", company_name="Umbrella").json()["recruiter"]["id"]
    assert client.post(f"{A}/recruiters/{pending}/approve", headers=ad).status_code == 200
    assert client.post(f"{A}/recruiters/{rejected}/reject", json={"reason": "Unverifiable company"},
                       headers=ad).status_code == 200
    job2 = make_job(client, ctx["rec"], publish=False)
    job3 = make_job(client, ctx["rec"], publish=False)
    assert client.post(f"{A}/jobs/{job2}/approve", headers=ad).status_code == 200
    assert client.post(f"{A}/jobs/{job3}/reject", json={"reason": "Salary missing"}, headers=ad).status_code == 200
    sid = student_id()
    assert client.patch(f"{A}/students/{sid}/active", json={"is_active": False}, headers=ad).status_code == 200
    assert client.patch(f"{A}/students/{sid}/active", json={"is_active": True}, headers=ad).status_code == 200
    assert client.put(f"{A}/students/{sid}/placement-status", json={"placement_status": "NOT_PLACED"},
                      headers=ad).status_code == 200
    assert client.get(f"{A}/students/{sid}/resume", headers=ad).status_code == 200
    drive = client.post(f"{A}/drives", json=DRIVE, headers=ad).json()["id"]
    assert client.put(f"{A}/drives/{drive}", json={**DRIVE, "venue": "Hall B"}, headers=ad).status_code == 200
    # attendance is only possible after the drive starts
    assert client.post(f"{S}/drives/{drive}/register", headers=ctx["stu"]).status_code == 201
    with SessionLocal() as db:
        db.get(PlacementDrive, drive).drive_date = datetime.now(timezone.utc) - timedelta(hours=1)
        reg = db.query(DriveRegistration).one().id
        db.commit()
    assert client.patch(f"{A}/drives/{drive}/registrations/{reg}/attendance", json={"status": "PRESENT"},
                        headers=ad).status_code == 200
    assert client.delete(f"{A}/drives/{drive}", headers=ad).status_code == 204
    note = client.post("/api/v1/announcements", json={"title": "Welcome", "body": "Placement season starts"},
                       headers=ad).json()["id"]
    assert client.put(f"{A}/announcements/{note}", json={"title": "Welcome!", "body": "Placement season starts"},
                      headers=ad).status_code == 200
    assert client.delete(f"{A}/announcements/{note}", headers=ad).status_code == 204
    assert client.post(f"{A}/applications/{ctx['app']}/confirm-placement", headers=ad).status_code == 200
    item = client.post(f"{A}/analytics", json=ANALYTICS, headers=ad).json()["id"]
    assert client.delete(f"{A}/analytics/{item}", headers=ad).status_code == 204
    assert client.post(f"{A}/reminders/run?hours=48", headers=ad).status_code == 200
    assert client.get(f"{A}/reports/departments/export", headers=ad).status_code == 200

    expected = {"LOGIN", "RECRUITER_APPROVED", "RECRUITER_REJECTED", "JOB_APPROVED", "JOB_REJECTED",
                "STUDENT_DEACTIVATED", "STUDENT_ACTIVATED", "PLACEMENT_STATUS_CHANGED", "STUDENT_RESUME_VIEWED",
                "DRIVE_CREATED", "DRIVE_UPDATED", "ATTENDANCE_PRESENT", "DRIVE_DELETED", "ANNOUNCEMENT_CREATED",
                "ANNOUNCEMENT_UPDATED", "ANNOUNCEMENT_DELETED", "PLACEMENT_CONFIRMED", "ANALYTICS_IMPORTED",
                "ANALYTICS_REMOVED", "REMINDERS_RUN", "REPORT_EXPORTED"}
    assert expected <= set(_actions()), expected - set(_actions())
    with SessionLocal() as db:
        admin_id = db.query(AuditLog).filter_by(action="LOGIN").first().admin_id
    for action, _, _, actor, ip, _ in _log():
        assert actor == admin_id and ip, action  # every entry names the actor and the client address


def test_audit_details_are_useful_and_free_of_secrets(client):
    ad = admin(client)
    client.post(f"{A}/analytics", json=ANALYTICS, headers=ad)
    client.get(f"{A}/reports/departments/export", headers=ad)
    client.post(f"{A}/reminders/run?hours=12", headers=ad)
    (_, _, _, _, _, imported), = _log("ANALYTICS_IMPORTED")
    assert imported == {"title": "Placement forecast", "approved_by": "Dr. Rao"}
    (_, _, _, _, _, exported), = _log("REPORT_EXPORTED")
    assert exported["report"] == "departments"
    (_, _, _, _, _, reminders), = _log("REMINDERS_RUN")
    assert reminders["hours"] == 12 and {"interviews", "drives"} <= reminders.keys()
    assert "Admin@12345" not in str(_log()) and "$2b$" not in str(_log())


def test_failed_actions_leave_no_audit_entry(client):
    ad = admin(client)
    before = len(_log())
    assert client.post(f"{A}/recruiters/999/approve", headers=ad).status_code == 404
    assert client.post(f"{A}/applications/999/confirm-placement", headers=ad).status_code == 404
    assert client.post(f"{A}/analytics", json={"title": "x"}, headers=ad).status_code == 422
    assert client.post(f"{A}/reminders/run?hours=0", headers=ad).status_code == 422
    assert len(_log()) == before


def test_non_admins_cannot_cause_or_read_audit_entries(client):
    stu, rec = make_student(client), make_recruiter(client)
    before = len(_log())
    for h in (stu, rec):
        assert client.get(f"{A}/audit-logs", headers=h).status_code == 403
        assert client.post(f"{A}/analytics", json=ANALYTICS, headers=h).status_code == 403
    assert client.get(f"{A}/audit-logs").status_code == 401
    assert len([e for e in _log() if e[0] != "LOGIN"]) == len([e for e in _log()[:before] if e[0] != "LOGIN"])


# ---------- security events ----------

def test_admin_sign_in_failures_and_lockout_are_audited(client):
    for _ in range(settings.login_max_attempts):
        assert login(client, ADMIN[0], "WrongPass1").status_code == 401
    assert _actions().count("LOGIN_FAILED") == settings.login_max_attempts
    assert _actions().count("ACCOUNT_LOCKED") == 1
    assert login(client, *ADMIN).status_code == 429
    assert "LOGIN" not in _actions()  # the locked attempt is not a success


def test_student_login_failures_are_not_in_the_admin_audit_trail(client):
    make_student(client)
    for _ in range(settings.login_max_attempts):
        login(client, "asha@college.edu", "WrongPass1")
    assert _actions() == []


# ---------- tamper resistance ----------

@pytest.mark.parametrize("sql", ["UPDATE audit_logs SET action = 'FORGED'", "DELETE FROM audit_logs",
                                 "TRUNCATE audit_logs"])
def test_audit_rows_cannot_be_changed_or_removed(client, sql):
    admin(client)  # writes a LOGIN row
    with SessionLocal() as db:
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text(sql))
            db.commit()
    assert "LOGIN" in _actions()


def test_audit_log_can_still_be_appended_after_a_rejected_change(client):
    admin(client)
    with SessionLocal() as db:
        with pytest.raises(DBAPIError):
            db.execute(text("DELETE FROM audit_logs"))
    client.post("/api/v1/announcements", json={"title": "Hello", "body": "World body"}, headers=admin(client))
    assert "ANNOUNCEMENT_CREATED" in _actions()


# ---------- viewing the trail ----------

def test_audit_log_filters_and_pagination(client):
    ad = admin(client)
    for i in range(5):
        client.post("/api/v1/announcements", json={"title": f"News {i}", "body": "Placement update"}, headers=ad)
    client.post(f"{A}/analytics", json=ANALYTICS, headers=ad)
    get = lambda q="": client.get(f"{A}/audit-logs{q}", headers=ad).json()
    assert len(get("?action=ANNOUNCEMENT_CREATED")) == 5
    assert [r["action"] for r in get("?entity_type=analytics")] == ["ANALYTICS_IMPORTED"]
    assert len(get("?limit=2")) == 2
    page1, page2 = get("?limit=3"), get("?limit=3&offset=3")
    assert {r["id"] for r in page1}.isdisjoint({r["id"] for r in page2})
    assert get("?admin_email=ADMIN@college")[0]["admin_email"] == "admin@college.edu"
    assert get("?admin_email=nobody") == []
    assert get("?since=2999-01-01T00:00:00Z") == []
    assert len(get("?until=2999-01-01T00:00:00Z&limit=200")) >= 7
    assert get("?admin_email=%25") == []  # LIKE wildcards are neutralised, not treated as match-all
    assert "ANNOUNCEMENT_CREATED" in client.get(f"{A}/audit-logs/actions", headers=ad).json()
    assert get()[0]["ip_address"]


@pytest.mark.parametrize("query", ["limit=0", "limit=201", "limit=-5", "limit=abc", "offset=-1", "since=yesterday"])
def test_audit_log_rejects_bad_query_parameters(client, query):
    assert client.get(f"{A}/audit-logs?{query}", headers=admin(client)).status_code == 422
