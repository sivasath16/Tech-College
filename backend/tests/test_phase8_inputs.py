"""Phase 8: error handling and invalid-input behaviour. No input may produce a 5xx or leak internals."""
import json

import pytest

from app.core.config import settings
from app.main import app
from tests.conftest import PASSWORD, auth, login, register_recruiter, register_student, student_payload, verify_mobile
from tests.helpers import A, JOB, R, S, STUDENT2, admin, make_job, make_recruiter, make_student, pipeline

NUL = "bad\u0000value"
BAD_IDS = ["0", "-1", "99999999999999999999", "abc", "1.5", "%00", "1;DROP TABLE users", "٣"]
BAD_BODIES = [None, {}, [], "text", 42, {"x": NUL}, {"status": NUL, "title": NUL, "reason": NUL}]


def _ops():
    app.openapi_schema = None
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            yield method.upper(), path


def _owner(path):
    for prefix, who in (("/api/v1/admin", "admin"), ("/api/v1/student", "student"), ("/api/v1/recruiter", "recruiter")):
        if path.startswith(prefix):
            return who
    return "admin" if path == "/api/v1/announcements" else "any"


# ---------- sweep: nothing crashes ----------

def test_no_endpoint_returns_a_server_error_for_hostile_input(client):
    pipeline(client)
    tokens = {"admin": admin(client), "student": auth(client, "asha@college.edu"), "recruiter": auth(client, "hr@acme.com")}
    tokens["any"] = tokens["student"]
    attempts = 0
    for method, path in _ops():
        if method == "GET" and path in ("/openapi.json",):
            continue
        headers = tokens[_owner(path)]
        for ident in BAD_IDS:
            url = path.replace("{name}", "departments")
            for part in [p[1:-1] for p in path.split("/") if p.startswith("{") and p != "{name}"]:
                url = url.replace("{" + part + "}", ident)
            bodies = BAD_BODIES if method in ("POST", "PUT", "PATCH") else [None]
            for body in bodies:
                res = client.request(method, url, json=body, headers=headers)
                assert res.status_code < 500, f"{method} {url} body={body!r} -> {res.status_code}: {res.text[:200]}"
                assert "Traceback" not in res.text and "psycopg" not in res.text
                attempts += 1
    assert attempts > 1500


def test_malformed_and_wrongly_typed_bodies_are_422(client):
    ad = admin(client)
    for raw in (b"{not json", b"", b"\xff\xfe\x00", b'{"title": ', b"[" * 2000):
        res = client.post("/api/v1/announcements", content=raw, headers={**ad, "content-type": "application/json"})
        assert res.status_code in (400, 422), (raw, res.status_code)
    for body in ({"title": 5, "body": "x" * 10}, {"title": None, "body": "ok body here"}, {"title": ["a"], "body": "b"}):
        assert client.post("/api/v1/announcements", json=body, headers=ad).status_code == 422
    assert client.post("/api/v1/announcements", content="title=a&body=b", headers={**ad, "content-type": "application/x-www-form-urlencoded"}).status_code == 422
    assert client.post("/api/v1/auth/login", content=b"email=a&password=b",
                       headers={"content-type": "text/plain"}).status_code == 422


def test_error_bodies_never_echo_secrets_or_stack_traces(client):
    res = client.post("/api/v1/auth/login", json={"email": "a@b.co", "password": "x" * 5000})
    assert res.status_code in (401, 422)
    assert "Traceback" not in res.text and settings.secret_key not in res.text


# ---------- NUL bytes, huge numbers, oversize payloads ----------

@pytest.mark.parametrize("path,key", [("/api/v1/announcements", "title"), ("/api/v1/announcements", "body")])
def test_nul_characters_are_rejected_cleanly(client, path, key):
    body = {"title": "Valid title", "body": "Valid body text", key: NUL}
    assert client.post(path, json=body, headers=admin(client)).status_code in (422, 400)


def test_nul_characters_in_profile_search_and_registration(client):
    h = make_student(client)
    profile = {"full_name": NUL, "department": "IT", "tenth_percent": 90, "twelfth_percent": 85, "degree_cgpa": 9,
               "skills": ["Python"], "certifications": ""}
    assert client.put(f"{S}/profile", json=profile, headers=h).status_code == 422
    assert client.put(f"{S}/profile", json={**profile, "full_name": "Asha", "skills": [NUL]}, headers=h).status_code == 422
    assert client.get(f"{S}/jobs", params={"q": NUL}, headers=h).status_code in (200, 422)
    assert client.get(f"{A}/students", params={"q": NUL}, headers=admin(client)).status_code in (200, 422)
    verify_mobile(client, "9876500009")
    reg = client.post("/api/v1/auth/register/student", json=student_payload(
        mobile="9876500009", email="n@college.edu", college_id="cs9", full_name=NUL))
    assert reg.status_code == 422
    assert register_recruiter(client, company_name=NUL).status_code == 422


@pytest.mark.parametrize("bad", ["99999999999999999999", "-99999999999999999999", "1e400", "NaN", "Infinity"])
def test_numeric_overflow_and_non_finite_numbers_are_rejected(client, bad):
    h = make_student(client)
    body = '{"full_name":"Asha R","department":"IT","tenth_percent":90,"twelfth_percent":85,"degree_cgpa":%s,' \
           '"skills":[],"certifications":""}' % bad
    res = client.put(f"{S}/profile", content=body, headers={**h, "content-type": "application/json"})
    assert res.status_code == 422
    assert client.get(f"{S}/jobs?min_cgpa={bad}", headers=h).status_code in (200, 422)


def test_huge_ids_are_not_found_not_server_errors(client):
    ad = admin(client)
    big = 2 ** 63
    for url in (f"{A}/students/{big}", f"{A}/jobs/{big}/approve", f"{A}/recruiters/{big}/approve",
                f"{A}/drives/{big}/participation", f"{A}/applications/{big}/confirm-placement"):
        res = client.request("POST" if url.endswith(("approve", "confirm-placement")) else "GET", url, headers=ad)
        assert res.status_code in (404, 422), (url, res.status_code)
    assert client.post(f"{S}/applications", json={"job_id": big}, headers=make_student(client)).status_code in (404, 422)


def test_oversized_request_bodies_are_cut_off(client):
    ad = admin(client)
    huge = {"title": "Valid title", "body": "x" * (settings.max_request_bytes + 10)}
    res = client.post("/api/v1/announcements", json=huge, headers=ad)
    assert res.status_code == 413 and res.json() == {"detail": "Request body is too large"}
    # still works afterwards
    assert client.post("/api/v1/announcements", json={"title": "Fine", "body": "Normal body"}, headers=ad).status_code == 201


def test_oversized_text_fields_are_validated(client):
    ad = admin(client)
    assert client.post("/api/v1/announcements", json={"title": "t" * 10_000, "body": "ok body"}, headers=ad).status_code == 422
    rec = make_recruiter(client)
    assert client.post(f"{R}/jobs", json={**JOB, "description": "d" * 6000}, headers=rec).status_code == 422
    assert client.post(f"{R}/jobs", json={**JOB, "required_skills": ["s"] * 500}, headers=rec).status_code in (201, 422)


# ---------- business-rule validation ----------

def test_registration_input_validation(client):
    verify_mobile(client)
    bad = [
        {"email": "not-an-email"}, {"email": "a@b"}, {"email": ""}, {"mobile": "12345"}, {"mobile": "98765abcde"},
        {"mobile": "5876543210"}, {"password": "short1A"}, {"password": "alllowercase1"}, {"password": "NoDigitsHere"},
        {"password": "A1a" * 30}, {"college_id": ""}, {"college_id": "x" * 80}, {"full_name": "A"},
        {"degree_cgpa": 10.01}, {"degree_cgpa": -0.1}, {"tenth_percent": 100.5}, {"twelfth_percent": -5},
        {"department": ""}, {"skills": "Python"}, {"degree_cgpa": "high"},
    ]
    for change in bad:
        res = client.post("/api/v1/auth/register/student", json=student_payload(**change))
        assert res.status_code == 422, (change, res.status_code, res.text[:120])
    assert client.post("/api/v1/auth/register/student", json=student_payload()).status_code == 201


def test_email_and_college_id_uniqueness_is_case_insensitive(client):
    register_student(client)
    verify_mobile(client, "9876500000")
    for change in ({"email": "ASHA@College.EDU"}, {"college_id": "CS2026001"}, {"college_id": "cs2026001"}):
        res = client.post("/api/v1/auth/register/student", json=student_payload(mobile="9876500000", **{
            "email": "x@college.edu", "college_id": "cs9999", **change}))
        assert res.status_code == 409, (change, res.status_code)
    assert login(client, "ASHA@COLLEGE.EDU").status_code == 200  # sign-in ignores case too


def test_recruiter_registration_validation(client):
    bad = [{"phone": "123"}, {"phone": "5123456789"}, {"company_name": "A"}, {"company_profile": "short"},
           {"password": "weak"}, {"email": "nope"}]
    for change in bad:
        assert register_recruiter(client, email=change.pop("email", "ok@x.com"), **change).status_code == 422, change
    assert client.post("/api/v1/auth/register/recruiter", data={"company_name": "Acme"}).status_code == 422


def test_job_validation(client):
    rec = make_recruiter(client)
    bad = [{"title": "ab"}, {"job_type": "FREELANCE"}, {"min_cgpa": 10.1}, {"min_cgpa": -1}, {"deadline": "2020-01-01"},
           {"deadline": "tomorrow"}, {"description": "short"}, {"location": ""}, {"required_skills": "Python"}]
    for change in bad:
        assert client.post(f"{R}/jobs", json={**JOB, **change}, headers=rec).status_code == 422, change
    assert client.post(f"{R}/jobs", json={k: v for k, v in JOB.items() if k != "title"}, headers=rec).status_code == 422


def test_state_machine_violations_are_conflicts(client):
    ctx = pipeline(client)
    rec, app_id = ctx["rec"], ctx["app"]
    for target in ("SHORTLISTED", "INTERVIEWED", "REJECTED"):
        assert client.patch(f"{R}/applications/{app_id}/status", json={"status": target}, headers=rec).status_code == 409
    for bad in ({"status": "HIRED"}, {"status": ""}, {}, {"status": None}):
        assert client.patch(f"{R}/applications/{app_id}/status", json=bad, headers=rec).status_code == 422
    assert client.post(f"{A}/jobs/{ctx['job']}/approve", headers=admin(client)).status_code == 409  # already decided
    assert client.post(f"{A}/applications/{app_id}/confirm-placement", headers=admin(client)).status_code == 200
    assert client.post(f"{A}/applications/{app_id}/confirm-placement", headers=admin(client)).status_code == 409


def test_interview_and_drive_dates_must_be_in_the_future(client):
    ctx = pipeline(client)
    past = "2020-01-01T10:00:00+00:00"
    other = make_job(client, ctx["rec"], title="Second role")
    app2 = client.post(f"{S}/applications", json={"job_id": other}, headers=ctx["stu"]).json()["id"]
    client.patch(f"{R}/applications/{app2}/status", json={"status": "SHORTLISTED"}, headers=ctx["rec"])
    for body in ({"scheduled_at": past, "mode": "Online", "location": "link"},
                 {"scheduled_at": "not-a-date", "mode": "Online", "location": "link"},
                 {"scheduled_at": past, "mode": "Telepathy", "location": "link"}):
        assert client.post(f"{R}/applications/{app2}/interviews", json=body, headers=ctx["rec"]).status_code == 422
    drive = {"title": "Old drive", "company_name": "Globex", "description": "Written test.", "venue": "Hall",
             "drive_date": past}
    assert client.post(f"{A}/drives", json=drive, headers=admin(client)).status_code == 422


@pytest.mark.parametrize("query", ["status_filter=BOGUS", "job_type=FREELANCE", "min_cgpa=abc", "placed=maybe",
                                   "limit=-1", "department=%27%20OR%201=1--"])
def test_bad_query_parameters_never_crash(client, query):
    pipeline(client)
    callers = {A: admin(client), S: auth(client, "asha@college.edu"), R: auth(client, "hr@acme.com")}
    for base, listing in ((A, "students"), (A, "applications"), (A, "jobs"), (S, "jobs"), (S, "applications"),
                          (R, "candidates"), (R, "applications")):
        res = client.get(f"{base}/{listing}?{query}", headers=callers[base])
        assert res.status_code in (200, 422), (listing, res.status_code)


def test_search_wildcards_are_literal(client):
    rec = make_recruiter(client)
    make_job(client, rec)
    stu = make_student(client)
    assert len(client.get(f"{S}/jobs", params={"q": "%"}, headers=stu).json()) == 0
    assert len(client.get(f"{S}/jobs", params={"q": "_ngineer"}, headers=stu).json()) == 0
    assert len(client.get(f"{S}/jobs", params={"q": "ngineer"}, headers=stu).json()) == 1
    assert len(client.get(f"{A}/students", params={"q": "%"}, headers=admin(client)).json()) == 0


def test_unicode_and_whitespace_input(client):
    h = make_student(client)
    profile = {"full_name": "  Ásha 阿莎 😀  ", "department": "IT", "tenth_percent": 90, "twelfth_percent": 85,
               "degree_cgpa": 9, "skills": ["  Python ", "日本語", "😀"], "certifications": "証明書"}
    res = client.put(f"{S}/profile", json=profile, headers=h)
    assert res.status_code == 200, res.text
    assert res.json()["full_name"].strip() == "Ásha 阿莎 😀"
    assert "Python" in res.json()["skills"] and "日本語" in res.json()["skills"]
    assert client.put(f"{S}/profile", json={**profile, "full_name": "   "}, headers=h).status_code == 422


def test_duplicate_requests_are_idempotent_or_conflicts(client):
    ctx = pipeline(client)
    client.post(f"{R}/applications/{ctx['app']}/offer", headers=ctx["rec"], data={"package": "9 LPA"},
                files={"file": ("o.pdf", b"%PDF-1.4 offer", "application/pdf")})
    assert client.post(f"{S}/offers/{ctx['app']}/respond", json={"decision": "ACCEPT"}, headers=ctx["stu"]).status_code == 200
    assert client.post(f"{S}/offers/{ctx['app']}/respond", json={"decision": "ACCEPT"}, headers=ctx["stu"]).status_code == 409
    assert client.post(f"{A}/reminders/run", headers=admin(client)).status_code == 200
    again = client.post(f"{A}/reminders/run", headers=admin(client)).json()
    assert again == {"interviews": 0, "drives": 0}  # nothing is sent twice


def test_a_race_that_slips_past_the_duplicate_check_is_a_409_not_a_500(client, monkeypatch):
    """Two simultaneous registrations can both pass the 'email taken?' check; the database constraint then decides."""
    from app.routers import auth

    register_student(client)
    verify_mobile(client, "9876500000")
    monkeypatch.setattr(auth, "_email_taken", lambda db, email: False)
    res = client.post("/api/v1/auth/register/student", json=student_payload(
        mobile="9876500000", college_id="cs2026777", email="asha@college.edu"))
    assert res.status_code == 409 and res.json() == {"detail": "The request conflicts with existing data"}
    assert "unique" not in res.text.lower() and "users_email" not in res.text
