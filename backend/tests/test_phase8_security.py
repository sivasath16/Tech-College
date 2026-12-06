"""Phase 8: authentication, authorisation and transport-level security checks."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, production_config_problems, settings
from app.core.database import SessionLocal
from app.core.security import ALGORITHM, create_access_token
from app.main import app
from app.models import Notification, NotificationKind, Role, User
from tests.conftest import PASSWORD, auth, login, register_recruiter, register_student, verify_mobile
from tests.helpers import A, ADMIN, STUDENT2, admin, make_recruiter, make_student, pipeline

PUBLIC = {("GET", "/health"), ("GET", "/api/v1/announcements"), ("POST", "/api/v1/auth/login"),
          ("POST", "/api/v1/auth/otp/send"), ("POST", "/api/v1/auth/otp/verify"),
          ("POST", "/api/v1/auth/register/student"), ("POST", "/api/v1/auth/register/recruiter")}
ANY_ROLE = ("/api/v1/auth/me", "/api/v1/notifications")
ROLE_PREFIX = {"/api/v1/admin": Role.ADMIN, "/api/v1/student": Role.STUDENT, "/api/v1/recruiter": Role.RECRUITER}


def _routes():
    """Every (method, path) the API publishes, read from the OpenAPI document so nested routers are included."""
    app.openapi_schema = None
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            yield method.upper(), path


def _owner_role(method, path):
    for prefix, role in ROLE_PREFIX.items():
        if path.startswith(prefix):
            return role
    if (method, path) == ("POST", "/api/v1/announcements"):
        return Role.ADMIN
    return None


def _fill(path):
    return path.replace("{name}", "departments").format_map(type("D", (dict,), {"__missing__": lambda s, k: "1"})())


def _user(email):
    with SessionLocal() as db:
        return db.query(User).filter_by(email=email).one()


# ---------- authorisation matrix over every route ----------

def test_every_route_enforces_authentication_and_role(client):
    tokens = {Role.ADMIN: admin(client), Role.STUDENT: make_student(client), Role.RECRUITER: make_recruiter(client)}
    checked = 0
    for method, path in _routes():
        if (method, path) in PUBLIC or path in ("/openapi.json", "/redoc"):
            continue
        url = _fill(path)
        anon = client.request(method, url)
        assert anon.status_code == 401, f"{method} {path} reachable without a token ({anon.status_code})"
        owner = _owner_role(method, path)
        for role, headers in tokens.items():
            res = client.request(method, url, headers=headers)
            if owner is not None and role != owner:
                assert res.status_code == 403, f"{method} {path} allowed {role.value} ({res.status_code})"
            else:
                assert res.status_code not in (401, 403), f"{method} {path} refused {role.value} ({res.status_code})"
        checked += 1
    assert checked >= 70  # guards against the route walk silently covering nothing


def test_route_table_has_no_unclassified_public_endpoint():
    """A new route must either require a login or be added to PUBLIC on purpose."""
    seen = {(m, p) for m, p in _routes()}
    assert PUBLIC <= seen


# ---------- login lockout and OTP throttling ----------

def test_account_locks_after_repeated_failures(client):
    make_student(client)
    for _ in range(settings.login_max_attempts - 1):
        assert login(client, "asha@college.edu", "WrongPass1").status_code == 401
    assert _user("asha@college.edu").failed_logins == settings.login_max_attempts - 1
    assert login(client, "asha@college.edu", "WrongPass1").status_code == 401  # fifth failure triggers the lock
    locked = login(client, "asha@college.edu")  # the right password no longer works
    assert locked.status_code == 429 and "Try again in" in locked.json()["detail"]
    assert int(locked.headers["Retry-After"]) > 0
    assert login(client, "ben@college.edu").status_code == 401  # other accounts are unaffected


def test_lock_expires_and_success_resets_the_counter(client):
    make_student(client)
    for _ in range(settings.login_max_attempts):
        login(client, "asha@college.edu", "WrongPass1")
    with SessionLocal() as db:
        u = db.query(User).filter_by(email="asha@college.edu").one()
        u.locked_until = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    assert login(client, "asha@college.edu").status_code == 200
    user = _user("asha@college.edu")
    assert user.failed_logins == 0 and user.locked_until is None
    login(client, "asha@college.edu", "WrongPass1")
    assert login(client, "asha@college.edu").status_code == 200
    assert _user("asha@college.edu").failed_logins == 0


def test_unknown_email_and_wrong_password_look_identical(client):
    make_student(client)
    a = login(client, "nobody@college.edu", "WrongPass1")
    b = login(client, "asha@college.edu", "WrongPass1")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_otp_requests_are_limited_per_mobile(client):
    for _ in range(settings.otp_max_sends_per_hour):
        assert client.post("/api/v1/auth/otp/send", json={"mobile": "9876543210"}).status_code == 200
    blocked = client.post("/api/v1/auth/otp/send", json={"mobile": "9876543210"})
    assert blocked.status_code == 429 and blocked.headers["Retry-After"] == "3600"
    assert client.post("/api/v1/auth/otp/send", json={"mobile": "9876500001"}).status_code == 200


def test_otp_guessing_is_capped(client):
    client.post("/api/v1/auth/otp/send", json={"mobile": "9876543210"})
    codes = [client.post("/api/v1/auth/otp/verify", json={"mobile": "9876543210", "code": "000000"}).status_code
             for _ in range(settings.otp_max_attempts + 2)]
    assert codes[: settings.otp_max_attempts] == [400] * settings.otp_max_attempts
    assert codes[-1] == 429


def test_otp_cannot_be_reused_for_a_second_registration(client):
    verify_mobile(client)
    assert client.post("/api/v1/auth/register/student", json={
        "college_id": "cs2026001", "full_name": "Asha Rao", "email": "asha@college.edu", "mobile": "9876543210",
        "password": PASSWORD, "department": "IT", "tenth_percent": 90, "twelfth_percent": 90, "degree_cgpa": 8,
        "skills": [], "certifications": ""}).status_code == 201
    second = client.post("/api/v1/auth/register/student", json={
        "college_id": "cs2026009", "full_name": "Eve Evil", "email": "eve@college.edu", "mobile": "9876543210",
        "password": PASSWORD, "department": "IT", "tenth_percent": 90, "twelfth_percent": 90, "degree_cgpa": 8,
        "skills": [], "certifications": ""})
    assert second.status_code == 400


# ---------- tokens ----------

def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _forge(payload, key=None, alg=ALGORITHM):
    return jwt.encode(payload, key or settings.secret_key, algorithm=alg)


def test_token_claims_and_expiry(client):
    make_student(client)
    token = login(client, "asha@college.edu").json()["access_token"]
    claims = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    assert {"sub", "role", "iat", "exp"} <= claims.keys() and claims["role"] == "STUDENT"
    assert claims["exp"] - claims["iat"] == settings.access_token_expire_minutes * 60


def test_forged_expired_and_malformed_tokens_are_rejected(client):
    make_student(client)
    uid = _user("asha@college.edu").id
    now = datetime.now(timezone.utc)
    good = {"sub": str(uid), "role": "STUDENT", "exp": now + timedelta(minutes=5)}
    assert client.get("/api/v1/student/profile", headers=_bearer(_forge(good))).status_code == 200
    bad_tokens = {
        "expired": _forge({**good, "exp": now - timedelta(seconds=5)}),
        "wrong secret": _forge(good, key="x" * 40),
        "alg none": jwt.encode(good, key=None, algorithm="none"),
        "no exp": _forge({"sub": str(uid), "role": "STUDENT"}),
        "no sub": _forge({"role": "STUDENT", "exp": good["exp"]}),
        "no role": _forge({"sub": str(uid), "exp": good["exp"]}),
        "role escalated": _forge({**good, "role": "ADMIN"}),
        "non-numeric sub": _forge({**good, "sub": "1 OR 1=1"}),
        "unknown user": _forge({**good, "sub": "999999"}),
        "garbage": "not.a.jwt",
        "empty": "",
    }
    for name, token in bad_tokens.items():
        res = client.get("/api/v1/student/profile", headers=_bearer(token))
        assert res.status_code == 401, f"{name}: {res.status_code}"
    assert client.get("/api/v1/student/profile", headers={"Authorization": f"Basic {_forge(good)}"}).status_code == 401
    assert client.get("/api/v1/student/profile", headers={"Authorization": "Bearer"}).status_code == 401


def test_token_stops_working_when_account_is_deactivated_or_role_changes(client):
    h = make_student(client)
    with SessionLocal() as db:
        db.query(User).filter_by(email="asha@college.edu").one().role = Role.RECRUITER
        db.commit()
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401  # token role no longer matches the account
    with SessionLocal() as db:
        u = db.query(User).filter_by(email="asha@college.edu").one()
        u.role, u.is_active = Role.STUDENT, False
        db.commit()
    assert client.get("/api/v1/student/profile", headers=h).status_code == 401


def test_secrets_never_leave_the_api(client):
    make_student(client)
    make_recruiter(client)
    blobs = [client.get("/api/v1/auth/me", headers=auth(client, "asha@college.edu")).text,
             client.get(f"{A}/students", headers=admin(client)).text,
             client.get(f"{A}/recruiters", headers=admin(client)).text,
             client.get(f"{A}/audit-logs", headers=admin(client)).text,
             client.get("/api/v1/student/profile", headers=auth(client, "asha@college.edu")).text]
    for blob in blobs:
        assert "$2b$" not in blob and "password" not in blob.lower() and "code_hash" not in blob
    dev_otp = client.post("/api/v1/auth/otp/send", json={"mobile": "9000000001"}).json()
    assert dev_otp["dev_otp"]  # development only; hidden when ENVIRONMENT=production (see test below)


def test_otp_is_not_returned_in_production(client, monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    assert client.post("/api/v1/auth/otp/send", json={"mobile": "9000000002"}).json()["dev_otp"] is None


# ---------- mass assignment and injection ----------

def test_registration_cannot_choose_role_or_approval(client):
    verify_mobile(client)
    res = client.post("/api/v1/auth/register/student", json={
        "college_id": "cs2026001", "full_name": "Asha Rao", "email": "asha@college.edu", "mobile": "9876543210",
        "password": PASSWORD, "department": "IT", "tenth_percent": 90, "twelfth_percent": 90, "degree_cgpa": 8,
        "skills": [], "certifications": "", "role": "ADMIN", "is_active": False, "placement_status": "PLACED"})
    assert res.status_code == 201 and res.json()["role"] == "STUDENT"
    assert client.get("/api/v1/student/profile", headers=auth(client, "asha@college.edu")).json()[
        "placement_status"] == "NOT_PLACED"
    rec = register_recruiter(client, verification_status="APPROVED", role="ADMIN")
    assert rec.status_code == 201 and rec.json()["role"] == "RECRUITER"
    assert login(client, "hr@acme.com").status_code == 403  # still pending the admin's decision


def test_profile_update_ignores_privileged_fields(client):
    h = make_student(client)
    body = {"full_name": "Asha R", "department": "IT", "tenth_percent": 90, "twelfth_percent": 85,
            "degree_cgpa": 9.1, "skills": ["Python"], "certifications": "", "placement_status": "PLACED",
            "is_verified": False, "college_id": "HACKED", "user_id": 1, "resume_path": "../../etc/passwd"}
    res = client.put("/api/v1/student/profile", json=body, headers=h)
    assert res.status_code == 200
    profile = client.get("/api/v1/student/profile", headers=h).json()
    assert profile["placement_status"] == "NOT_PLACED" and profile["college_id"] == "CS2026001"
    assert client.get("/api/v1/student/resume", headers=h).status_code == 200  # path untouched


@pytest.mark.parametrize("email", ["' OR '1'='1", "admin@college.edu' --", "a@b.c; DROP TABLE users;--"])
def test_sql_injection_in_login_is_inert(client, email):
    assert login(client, email, "x").status_code in (401, 422)
    assert login(client, "admin@college.edu", ADMIN[1]).status_code == 200  # users table intact


def test_stored_markup_is_returned_as_data_not_html(client):
    h = make_student(client)
    payload = "<script>alert(1)</script>"
    client.put("/api/v1/student/profile", headers=h, json={
        "full_name": payload + " Asha", "department": "IT", "tenth_percent": 90, "twelfth_percent": 85,
        "degree_cgpa": 9, "skills": [payload], "certifications": payload})
    res = client.get("/api/v1/student/profile", headers=h)
    assert res.headers["content-type"].startswith("application/json")
    assert payload in res.json()["certifications"]  # stored verbatim; React escapes it on render


# ---------- cross-account access (IDOR) ----------

def test_students_cannot_read_or_modify_each_others_notifications(client):
    one = make_student(client)
    two = make_student(client, **STUDENT2)
    with SessionLocal() as db:
        n = Notification(user_id=_user("asha@college.edu").id, kind=NotificationKind.APPLICATION,
                         title="private", message="for Asha only")
        db.add(n)
        db.commit()
        nid = n.id
    assert [x["id"] for x in client.get("/api/v1/notifications", headers=one).json()] == [nid]
    assert client.get("/api/v1/notifications", headers=two).json() == []
    assert client.post(f"/api/v1/notifications/{nid}/read", headers=two).status_code == 404
    assert client.post(f"/api/v1/notifications/{nid}/read", headers=one).json()["is_read"] is True


def test_recruiters_are_isolated_from_each_other(client):
    ctx = pipeline(client)
    other = make_recruiter(client, email="hr@globex.com", company_name="Globex")
    app_id = ctx["app"]
    base = "/api/v1/recruiter"
    assert client.get(f"{base}/applications", headers=other).json() == []
    for method, url, body in [
        ("PATCH", f"{base}/applications/{app_id}/status", {"status": "REJECTED"}),
        ("POST", f"{base}/applications/{app_id}/interviews",
         {"scheduled_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(), "mode": "Online",
          "location": "somewhere"}),
        ("GET", f"{base}/applications/{app_id}/resume", None),
        ("GET", f"{base}/applications/{app_id}/offer/file", None),
        ("GET", f"{base}/jobs/{ctx['job']}", None),
        ("PUT", f"{base}/jobs/{ctx['job']}", {}),
        ("POST", f"{base}/jobs/{ctx['job']}/close", None),
    ]:
        res = client.request(method, url, json=body, headers=other)
        assert res.status_code in (404, 422), f"{method} {url} -> {res.status_code}"
    assert client.get(f"{base}/applications", headers=ctx["rec"]).json()[0]["status"] == "SELECTED"


def test_students_cannot_touch_each_others_applications_or_offers(client):
    ctx = pipeline(client)
    other = make_student(client, **STUDENT2)
    assert client.get("/api/v1/student/applications", headers=other).json() == []
    assert client.get("/api/v1/student/offers", headers=other).json() == []
    assert client.get(f"/api/v1/student/offers/{ctx['app']}/file", headers=other).status_code == 404
    assert client.post(f"/api/v1/student/offers/{ctx['app']}/respond", json={"decision": "ACCEPT"},
                       headers=other).status_code == 404


# ---------- transport headers, CORS, error handling ----------

def test_security_headers_on_api_responses(client):
    res = client.get("/api/v1/announcements")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'none'" in res.headers["content-security-policy"]
    assert res.headers["cache-control"] == "no-store"
    assert "strict-transport-security" not in res.headers  # only sent in production


def test_hsts_only_in_production(client, monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    assert "max-age" in client.get("/health").headers["strict-transport-security"]


def test_cors_allows_only_configured_origin_and_methods(client):
    ok = client.options("/api/v1/auth/login", headers={"Origin": "http://localhost:5173",
                                                      "Access-Control-Request-Method": "POST",
                                                      "Access-Control-Request-Headers": "authorization"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    evil = client.options("/api/v1/auth/login", headers={"Origin": "https://evil.example",
                                                        "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in evil.headers and evil.status_code == 400
    trace = client.options("/api/v1/auth/login", headers={"Origin": "http://localhost:5173",
                                                         "Access-Control-Request-Method": "TRACE"})
    assert trace.status_code == 400
    simple = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in simple.headers


def test_unhandled_errors_return_generic_json_without_internals():
    @app.get("/__boom", include_in_schema=False)
    def boom():
        raise RuntimeError("secret internals: postgresql://user:pw@host/db")

    try:
        res = TestClient(app, raise_server_exceptions=False).get("/__boom")
    finally:
        app.router.routes = [r for r in app.router.routes if getattr(r, "path", "") != "/__boom"]
    assert res.status_code == 500 and res.json() == {"detail": "Internal server error"}
    assert "secret" not in res.text and "Traceback" not in res.text


def test_unknown_routes_and_methods(client):
    assert client.get("/api/v1/nope").status_code == 404
    assert client.delete("/api/v1/auth/login").status_code == 405
    assert client.get("/media/logos/../../.env").status_code == 404
    assert client.get("/media/resumes/anything.pdf").status_code == 404


# ---------- production configuration guard ----------

def test_production_configuration_guard():
    unsafe = Settings(environment="production", secret_key="change-me-in-production", admin_password="Admin@12345",
                      cors_origins="http://localhost:5173", smtp_host="mail.example", smtp_starttls=False,
                      _env_file=None)
    problems = production_config_problems(unsafe)
    assert len(problems) == 4
    safe = Settings(environment="production", secret_key="k" * 48, admin_password="Str0ng&Unique#Pass",
                    cors_origins="https://placement.college.edu", smtp_host="mail.example", _env_file=None)
    assert production_config_problems(safe) == []
    assert production_config_problems(Settings(environment="development", _env_file=None)) == []
    short = Settings(environment="production", secret_key="short", admin_password="x" * 12,
                     cors_origins="https://a.edu", _env_file=None)
    assert any("SECRET_KEY" in p for p in production_config_problems(short))


# ---------- email transport ----------

class _FakeSMTP:
    instances = []

    def __init__(self, host, port, **kwargs):
        self.kwargs, self.port, self.calls = kwargs, port, []
        _FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.calls.append(("starttls", context))

    def login(self, user, password):
        self.calls.append(("login", user))

    def send_message(self, msg):
        self.calls.append(("send", msg["To"]))


def test_email_uses_verified_tls_for_starttls_and_implicit_ssl(monkeypatch):
    import ssl

    from app import notifications

    monkeypatch.setattr(notifications.smtplib, "SMTP", _FakeSMTP)
    monkeypatch.setattr(notifications.smtplib, "SMTP_SSL", type("S", (_FakeSMTP,), {}))
    monkeypatch.setattr(settings, "smtp_host", "mail.example")
    monkeypatch.setattr(settings, "smtp_user", "mailer")
    _FakeSMTP.instances.clear()

    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_starttls", True)
    notifications.send_email("a@b.co", "Hi", "Body")
    starttls = _FakeSMTP.instances[-1]
    ctx = dict(starttls.calls)["starttls"]
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname  # certificates are checked
    assert [c[0] for c in starttls.calls] == ["starttls", "login", "send"]

    monkeypatch.setattr(settings, "smtp_port", 465)
    notifications.send_email("a@b.co", "Hi", "Body")
    implicit = _FakeSMTP.instances[-1]
    assert type(implicit).__name__ == "S" and implicit.kwargs["context"].verify_mode == ssl.CERT_REQUIRED
    assert "starttls" not in [c[0] for c in implicit.calls]  # already encrypted


# ---------- start-up guard and request size ----------

def test_application_refuses_to_start_with_default_secrets_in_production():
    import os
    import subprocess
    import sys

    env = {**os.environ, "ENVIRONMENT": "production", "SECRET_KEY": "change-me-in-production",
           "DATABASE_URL": os.environ["DATABASE_URL"]}
    proc = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, '.'); import app.main"],
                          env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode != 0 and "Unsafe production configuration" in proc.stderr
    env.update(SECRET_KEY="k" * 48, ADMIN_PASSWORD="Str0ng&Unique#Pass", CORS_ORIGINS="https://placement.college.edu")
    ok = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, '.'); import app.main"],
                        env=env, capture_output=True, text=True, timeout=60)
    assert ok.returncode == 0, ok.stderr[-400:]


def test_streamed_bodies_without_content_length_are_also_limited(client, monkeypatch):
    monkeypatch.setattr(settings, "max_request_bytes", 50_000)

    def chunks():
        for _ in range(20):
            yield b"x" * 10_000

    res = client.post("/api/v1/auth/login", content=chunks(), headers={"content-type": "application/json"})
    assert res.status_code == 413


# ---------- password change ----------

CP = "/api/v1/auth/change-password"


def test_change_password_signs_out_other_sessions_and_returns_a_fresh_token(client):
    make_student(client)
    old = auth(client, "asha@college.edu")
    other_device = auth(client, "asha@college.edu")
    res = client.post(CP, json={"current_password": PASSWORD, "new_password": "NewPassw0rd!"}, headers=old)
    assert res.status_code == 200
    fresh = _bearer(res.json()["access_token"])
    assert client.get("/api/v1/student/profile", headers=fresh).status_code == 200
    assert client.get("/api/v1/student/profile", headers=old).status_code == 401  # every earlier token is dead
    assert client.get("/api/v1/student/profile", headers=other_device).status_code == 401
    assert login(client, "asha@college.edu").status_code == 401
    assert login(client, "asha@college.edu", "NewPassw0rd!").status_code == 200


@pytest.mark.parametrize("current,new,code", [
    ("WrongPass1", "NewPassw0rd!", 400), (PASSWORD, "short1A", 422), (PASSWORD, "alllowercase1", 422),
    (PASSWORD, "NODIGITSHERE", 422), (PASSWORD, PASSWORD, 422), (PASSWORD, "", 422),
])
def test_change_password_validation(client, current, new, code):
    h = make_student(client)
    assert client.post(CP, json={"current_password": current, "new_password": new}, headers=h).status_code == code
    assert login(client, "asha@college.edu").status_code == 200  # unchanged


def test_change_password_cannot_be_used_to_guess_the_current_password(client):
    h = make_student(client)
    for _ in range(settings.login_max_attempts):
        client.post(CP, json={"current_password": "WrongPass1", "new_password": "NewPassw0rd!"}, headers=h)
    res = client.post(CP, json={"current_password": PASSWORD, "new_password": "NewPassw0rd!"}, headers=h)
    assert res.status_code == 429
    assert login(client, "asha@college.edu").status_code == 429  # the account is locked, not just this endpoint


def test_admin_password_change_is_audited(client):
    h = admin(client)
    assert client.post(CP, json={"current_password": ADMIN[1], "new_password": "Br4ndNewAdmin"}, headers=h).status_code == 200
    with SessionLocal() as db:
        from app.models import AuditLog
        assert db.query(AuditLog).filter_by(action="PASSWORD_CHANGED").count() == 1
