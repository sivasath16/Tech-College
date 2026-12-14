# Technical documentation

How the College Placement Management Portal is built, how a request travels through it, and where to change things.

## 1. Overview

```
Browser (React 19 + Vite, React Router)
   │  HTTPS, JSON, Bearer token                    nginx: serves dist/, forwards /api and /media
   ▼
FastAPI application  ──►  PostgreSQL 17           cron / systemd timer ──► scripts/send_reminders.py
 (uvicorn, 2 workers)       16 tables                                      (reminders + email queue)
   │
   └──►  UPLOAD_DIR  (resumes, certificates, offer letters, logos)        SMTP server (optional)
```

Three roles share one API and one database: **Student**, **Recruiter** and **Admin** (the placement cell).
Roles are enforced twice: by `require_roles(...)` on every API route and by `ProtectedRoute` in the UI. The API is the
authority; the UI check only decides which screens to show.

## 2. Repository layout

```
backend/
  app/
    main.py            application factory: CORS, security middleware, error handlers, routers, production guard
    middleware.py      security headers, 8 MB request cap, client IP for the audit log
    audit.py           audit() helper + append-only trigger SQL
    notifications.py   in-app notifications, email queue (SKIP LOCKED), reminders, SMTP
    services.py        uploads (content checks, safe names), private file responses, helpers
    core/              config.py (settings, production guard) · database.py · security.py (bcrypt, JWT) · deps.py
    models/            SQLAlchemy tables: user.py (users, students, recruiters, audit, OTP) · placement.py (the rest)
    schemas/           Pydantic request/response models (InputModel trims text and rejects NUL bytes)
    routers/           auth · student · recruiter · admin · reports · notifications · announcements
  alembic/             7 migrations          scripts/  seed*, send_reminders, perf and docs generators
  tests/               267 tests against a real PostgreSQL database
frontend/
  src/pages/           one file per screen (Landing, Login, registrations, three dashboards, Notifications, ChangePassword)
  src/components/      student/ recruiter/ admin/ panels, one per dashboard tab; shared Field, Navbar, bell
  src/context/         AuthContext: token in localStorage, current user from /auth/me
  src/api.js           axios instance: adds the token, signs out on 401
  deploy/              nginx.conf used by the web image
e2e/                   Chrome end-to-end and responsive-layout checks (Playwright)
docs/                  this folder
```

## 3. A request, step by step

1. `SecurityMiddleware` rejects bodies over 8 MB, records the client IP, and adds the security headers to the reply.
2. CORS allows only the configured origins and the methods and headers the frontend uses.
3. `get_current_user` decodes the JWT (`sub`, `role`, `ver`, `iat`, `exp`), loads the user and checks the account is
   active and the token version still matches (a password change invalidates older tokens).
4. `require_roles` compares the role. Missing or invalid token: `401`. Wrong role: `403`.
5. The route validates input with Pydantic, runs SQLAlchemy queries and writes notifications and audit rows in the
   **same transaction** as the change itself, then commits once.
6. Errors leave through central handlers: validation (`422`, no echo of submitted values), duplicates (`409`), bad
   database values (`422`), anything unexpected (`500` with a generic message; details go to the server log only).

## 4. Main workflows and the rules behind them

| Workflow | Rule enforced on the server |
|---|---|
| Student registration | mobile verified by OTP first; college ID and email unique; marks 0-100, CGPA 0-10 |
| Recruiter registration | account stays `PENDING`; login refused until an Admin approves |
| Job posting | new postings are `PENDING` and invisible to students until an Admin approves them |
| Applying | job approved, active, before deadline; CGPA and department eligibility; resume uploaded; one application per job |
| Application pipeline | `APPLIED → SHORTLISTED → INTERVIEW_SCHEDULED → INTERVIEWED → SELECTED` (scheduling an interview performs the `INTERVIEW_SCHEDULED` step), `REJECTED` from any open stage; every move is written to `application_events` |
| Interviews | only for shortlisted candidates, in the future |
| Offers | only for `SELECTED` candidates; PDF; student accepts or declines; accepting marks the student `PLACED` (one offer only) |
| Placement confirmation | an Admin can also confirm a `SELECTED` candidate as placed |
| Drives | eligibility check on registration; attendance can be marked once the drive has started |
| Reports | computed by PostgreSQL aggregates, so cost does not grow with the number of rows |
| Audit log | Admin actions, sign-ins, exports and resume views; append-only at database level |

## 5. Background work

`scripts/send_reminders.py` runs hourly (cron or systemd timer, see [DEPLOYMENT.md](DEPLOYMENT.md) section 3). It
creates interview and drive reminders once each (a `dedupe_key` makes repeated runs harmless) and sends queued emails. Rows
are claimed with `SELECT … FOR UPDATE SKIP LOCKED`, so two overlapping runs never send the same email twice.

## 6. Security design

The controls and the tests that prove them are listed in [SECURITY.md](SECURITY.md). In short: bcrypt passwords, account
lock-out, per-mobile OTP limit, signed tokens bound to the account, role checks on every route, private download
endpoints, upload content scanning, security headers, request-size cap, production start-up guard and the append-only audit log.

## 7. Performance design

- Lists load related rows with `joinedload` / `selectinload` or one grouped query; a test counts SQL statements so a
  per-row query cannot return unnoticed.
- The Admin application list is paged (`limit`, `offset`, `X-Total-Count`).
- Foreign keys and lookup columns are indexed; `EXPLAIN` on the hot queries shows index scans.
- Measured results are in [FINAL_TEST_REPORT.md](FINAL_TEST_REPORT.md).

## 8. Extending the system

| Change | Where |
|---|---|
| New endpoint | add the function to the router, a Pydantic schema, a test; run `python -m scripts.export_api_docs`. The route-matrix test fails until the route requires a role or is listed as public on purpose |
| New table or column | edit `app/models/`, `alembic revision --autogenerate -m "..."`, review the file, `alembic upgrade head`, then `python -m scripts.export_db_docs` |
| New dashboard tab | add a panel under `src/components/<role>/` and one entry in that role's tab list |
| New environment setting | add it to `core/config.py` and `backend/.env.example`, document it in `DEPLOYMENT.md` |

Two tests keep the generated documents honest: they fail when `docs/API.md`, `docs/openapi.json` or
`docs/DATABASE_SCHEMA.md` no longer match the code.

## 9. Known limits

- The OTP is a mock: it is returned to the browser outside production and written to the server log. Connect an SMS gateway before opening public registration.
- No forgot-password flow yet; an Admin cannot reset a password from the UI.
- Uploads are checked for active content but are not scanned by an antivirus engine.
- Five wrong passwords lock an account for 15 minutes, so a person who knows a victim's email can lock them out. Admin audit entries record every lock-out.
- Email delivery was verified against a local SMTP sink and a mocked TLS handshake, not a live provider.
- Student search uses `ILIKE`; at far more than a few thousand students add a `pg_trgm` index.
