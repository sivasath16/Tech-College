"""Phase 9: paging, query-count (N+1) guards and report-aggregation checks."""
from sqlalchemy import event

from app.core.database import engine
from tests.helpers import A, R, STUDENT2, admin, apply, make_job, make_recruiter, make_student


class QueryCounter:
    def __enter__(self):
        self.n = 0
        event.listen(engine, "before_cursor_execute", self._hit)
        return self

    def __exit__(self, *exc):
        event.remove(engine, "before_cursor_execute", self._hit)

    def _hit(self, *args):
        self.n += 1


def _many_applications(client, n=3):
    rec = make_recruiter(client)
    stu = make_student(client)
    ids = [apply(client, stu, make_job(client, rec, title=f"Role {i}")) for i in range(n)]
    return rec, stu, ids


def test_admin_applications_are_paged_and_report_the_total(client):
    ad = admin(client)
    _many_applications(client, 5)
    r = client.get(f"{A}/applications", params={"limit": 2}, headers=ad)
    assert r.status_code == 200 and len(r.json()) == 2 and r.headers["X-Total-Count"] == "5"
    rest = client.get(f"{A}/applications", params={"limit": 2, "offset": 2}, headers=ad).json()
    assert len(rest) == 2 and not {a["id"] for a in rest} & {a["id"] for a in r.json()}
    assert len(client.get(f"{A}/applications", params={"limit": 2, "offset": 4}, headers=ad).json()) == 1
    assert client.get(f"{A}/applications", params={"limit": 2, "offset": 99}, headers=ad).json() == []


def test_total_count_follows_the_filters_and_default_returns_everything_small(client):
    ad = admin(client)
    _many_applications(client, 3)
    assert client.get(f"{A}/applications", headers=ad).headers["X-Total-Count"] == "3"
    r = client.get(f"{A}/applications", params={"status_filter": "SELECTED"}, headers=ad)
    assert r.json() == [] and r.headers["X-Total-Count"] == "0"


def test_paging_bounds_are_validated(client):
    ad = admin(client)
    for params in ({"limit": 0}, {"limit": 1001}, {"offset": -1}, {"limit": "x"}):
        assert client.get(f"{A}/applications", params=params, headers=ad).status_code == 422


def test_total_count_header_is_visible_to_the_browser(client):
    r = client.options(f"{A}/applications", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert r.status_code == 200
    r = client.get(f"{A}/applications", headers={**admin(client), "Origin": "http://localhost:5173"})
    assert "x-total-count" in r.headers["access-control-expose-headers"].lower()


def test_list_endpoints_use_a_constant_number_of_queries(client):
    """Adding rows must not add queries: the lists used to cost one query per student, job and recruiter."""
    ad = admin(client)

    def cost(path):
        with QueryCounter() as q:
            assert client.get(f"{A}{path}", headers=ad).status_code == 200
        return q.n

    paths = ["/students", "/jobs", "/recruiters", "/applications", "/reports/companies", "/reports/departments",
             "/reports/applications", "/reports/placement-stats"]
    _many_applications(client, 1)
    before = {p: cost(p) for p in paths}
    rec2 = make_recruiter(client, email="hr2@beta.com")
    stu2 = make_student(client, **STUDENT2)
    for i in range(4):
        apply(client, stu2, make_job(client, rec2, title=f"Extra {i}"))
    after = {p: cost(p) for p in paths}
    assert after == before, (before, after)


def test_reports_count_a_rejected_candidate_at_the_furthest_stage_reached(client):
    """Regression guard for the SQL rewrite: shortlisted-then-rejected still counts as shortlisted."""
    ad = admin(client)
    rec = make_recruiter(client)
    stu = make_student(client)
    app_id = apply(client, stu, make_job(client, rec))
    for target in ("SHORTLISTED", "REJECTED"):
        assert client.patch(f"{R}/applications/{app_id}/status", json={"status": target}, headers=rec).status_code == 200
    row = next(r for r in client.get(f"{A}/reports/companies", headers=ad).json() if r["applications"])
    assert (row["shortlisted"], row["interviewed"], row["selected"]) == (1, 0, 0)
    job_row = client.get(f"{A}/reports/applications", headers=ad).json()[0]
    assert (job_row["applicants"], job_row["rejected"], job_row["shortlisted"]) == (1, 1, 0)


def test_reports_are_empty_but_valid_on_an_empty_database(client):
    ad = admin(client)
    stats = client.get(f"{A}/reports/placement-stats", headers=ad).json()
    assert stats["students"] == 0 and stats["placement_percent"] == 0 and stats["avg_applications_per_student"] == 0
    for name in ("departments", "companies", "applications", "drives"):
        assert client.get(f"{A}/reports/{name}", headers=ad).json() == []


def test_department_names_that_differ_only_by_case_or_spaces_are_one_row(client):
    ad = admin(client)
    make_student(client, department="Computer Science")
    make_student(client, **{**STUDENT2, "department": "  computer science "})
    rows = client.get(f"{A}/reports/departments", headers=ad).json()
    assert len(rows) == 1 and rows[0]["students"] == 2


def test_committed_api_docs_match_the_application():
    """docs/API.md and docs/openapi.json are generated; run `python -m scripts.export_api_docs` after changing a route."""
    from scripts.export_api_docs import main
    import sys
    argv, sys.argv = sys.argv, ["export_api_docs", "--check"]
    try:
        assert main() == 0
    finally:
        sys.argv = argv


def test_committed_schema_docs_match_the_models():
    """docs/DATABASE_SCHEMA.md is generated; run `python -m scripts.export_db_docs` after changing a model."""
    from scripts.export_db_docs import OUT, render
    assert OUT.read_text() == render()
