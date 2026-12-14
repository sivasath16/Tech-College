"""Time every list/report endpoint and count its SQL statements, against a `_perf` database (see seed_load.py).

    DATABASE_URL=postgresql+psycopg://localhost/placement_portal_perf .venv/bin/python -m scripts.perf_check [--json out.json]

Prints one line per endpoint: median time of 5 calls, SQL statements per call, response size.
"""
import json
import statistics
import sys
import time

from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.core.database import SessionLocal, engine
from app.core.security import create_access_token
from app.main import app
from app.models import Role, User

counter = {"n": 0}


@event.listens_for(engine, "before_cursor_execute")
def _count(conn, cursor, statement, params, context, executemany):
    counter["n"] += 1


def token(db, email: str) -> dict:
    user = db.scalar(select(User).where(User.email == email))
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role.value, user.token_version)}"}


def main() -> None:
    if not engine.url.database.endswith("_perf"):
        sys.exit("Run against a *_perf database only")
    client = TestClient(app)
    with SessionLocal() as db:
        who = {"admin": token(db, "admin@college.edu"), "student": token(db, "s5@college.edu"),
               "recruiter": token(db, "hr3@company3.com")}
    ops = []
    for path, methods in app.openapi()["paths"].items():
        if "get" in methods and "{" not in path and path != "/health":
            role = next((r for r in who if path.startswith(f"/api/v1/{r}")), "student")
            if path.startswith("/api/v1/notifications") or path.startswith("/api/v1/auth/me"):
                role = "student"
            if path.startswith("/api/v1/announcements"):
                continue
            ops.append((role, path))
    results = []
    print(f"{'endpoint':<48}{'role':<10}{'ms':>8}{'SQL':>6}{'KB':>8}")
    for role, path in sorted(ops, key=lambda o: o[1]):
        times, sql, size = [], 0, 0
        for _ in range(5):
            counter["n"] = 0
            t = time.perf_counter()
            r = client.get(path, headers=who[role])
            times.append((time.perf_counter() - t) * 1000)
            sql, size = counter["n"], len(r.content) / 1024
            if r.status_code == 404 and path.endswith("/resume"):
                break  # file download: nothing uploaded for this account
            assert r.status_code == 200, (path, r.status_code)
        if r.status_code != 200:
            continue
        ms = statistics.median(times)
        results.append({"endpoint": path.replace("/api/v1", ""), "role": role, "ms": round(ms), "sql": sql, "kb": round(size)})
        print(f"{path.replace('/api/v1', ''):<48}{role:<10}{ms:>8.0f}{sql:>6}{size:>8.0f}")
    if "--json" in sys.argv:
        json.dump(results, open(sys.argv[sys.argv.index("--json") + 1], "w"), indent=1)


if __name__ == "__main__":
    main()
