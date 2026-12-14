# Project handover summary

College Placement Management Portal · version 1.0.0 · handed over 12 December 2026 by Siva Sathwik Kommi, Techmentee INC.

## 1. What is delivered

A working web application for a college placement cell with three roles.

| Role | Can do |
|---|---|
| **Student** | register with OTP-verified mobile; manage profile, resume and certificates; browse eligible jobs and internships; apply and track status; see interviews, drives and offers; accept or decline an offer; receive notifications |
| **Recruiter** | register and wait for approval; manage company profile and logo; post jobs and internships with eligibility rules; search candidates; review applicants; shortlist, schedule interviews, select; issue offer letters |
| **Admin (placement cell)** | approve recruiters and job postings; manage students; run placement drives and attendance; publish announcements; track all applications and confirm placements; reports and CSV export; import analytics outputs; send reminders; read the audit log |

Stack: React 19 + Vite · FastAPI 0.161 · SQLAlchemy 2.1 · PostgreSQL 17 · 85 API operations · 16 tables · 7 migrations.

## 2. Package contents

| Item | Location |
|---|---|
| Source code | `backend/`, `frontend/`, `e2e/` (repository root `placement-portal/`) |
| Quick start | `README.md` |
| Configuration and deployment (env variables, SMTP, cron, Docker, systemd + nginx, checklist) | `docs/DEPLOYMENT.md`, `docker-compose.yml`, `deploy.env.example` |
| Database setup, backup, restore | `docs/DATABASE.md`, schema reference `docs/DATABASE_SCHEMA.md` |
| Technical documentation | `docs/ARCHITECTURE.md` |
| API documentation | `docs/API.md`, `docs/openapi.json`, live at `/docs` and `/redoc` |
| Security controls | `docs/SECURITY.md` |
| Test reports | `docs/FINAL_TEST_REPORT.md` (Phase 9), `docs/SYSTEM_TEST_REPORT.md` (Phase 8) |
| Demonstration script | `docs/DEMO.md` |
| Weekly status reports | one `.docx` per phase, in the phase folders |

## 3. Run it (development, 5 minutes)

```bash
createdb placement_portal
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && cp .env.example .env
.venv/bin/alembic upgrade head && .venv/bin/python -m scripts.seed && .venv/bin/python -m scripts.seed_demo
.venv/bin/uvicorn app.main:app --port 8000                      # API and /docs
cd ../frontend && cp .env.example .env && npm install && npm run dev   # http://localhost:5173
```

Sign-ins after `seed` and `seed_demo`: `admin@college.edu` / `Admin@12345`, `hr@acme.com` and `asha@college.edu` / `Passw0rdOK`.

## 4. Put it in production

Follow `docs/DEPLOYMENT.md`. The short version:

1. Choose Docker Compose (section 6) or systemd + nginx (section 7).
2. Set `ENVIRONMENT=production`, a random `SECRET_KEY` (32+ characters), a unique `ADMIN_PASSWORD`, the real public address in
   `CORS_ORIGINS`. The API refuses to start if any of these is unsafe.
3. Put HTTPS in front. Create the database roles (section 5). Do **not** run `seed_demo`.
4. Fill the `SMTP_*` variables and test them (section 2). Install the hourly reminders job (section 3).
5. Work through the go-live checklist (section 8).

## 5. Operating it

| Task | How |
|---|---|
| Daily health | `GET /health`; reminders log shows a run in the last hour |
| Backup | `pg_dump -Fc` plus a copy of the upload folder, together, nightly (`docs/DATABASE.md` section 5; restore tested) |
| Update | pull the new version, `alembic upgrade head`, restart the API, rebuild the frontend |
| Who did what | Admin **Audit Log** (filters by action, entity, admin, dates); entries cannot be edited or deleted |
| A user is locked out | wait 15 minutes, or clear `failed_logins` / `locked_until` on the user row |
| Reminder emails not arriving | `python -m scripts.send_reminders`, check `SMTP_*`; a failed email is marked `FAILED` on the notification and is not retried automatically |
| Change a document after changing code | `python -m scripts.export_api_docs` and `python -m scripts.export_db_docs` (tests fail until you do) |

## 6. Quality evidence

267 automated tests pass at 99% coverage; an 11-step browser run covers registration to placement; 78 screens pass the
layout check at phone, tablet and desktop widths; list and report endpoints answer in under 80 ms on 12,000 applications.
Details and the defects found along the way: `docs/FINAL_TEST_REPORT.md`.

## 7. Decisions and open items for the owner

| # | Item | Why it matters | Suggested owner |
|---|---|---|---|
| 1 | **SMS gateway.** The OTP is mocked (shown in the browser outside production, logged on the server). | Public registration is not safe until a real gateway sends the code. | College IT |
| 2 | **SMTP account.** Email works against a test server only. | Needed for reminder and notification emails. | College IT |
| 3 | **Data Scientist analytics file.** No schema or sample was received; the import screen works with the documented fields and the placeholder entry is removed. | The Analytics section stays empty until real outputs are imported. | Data Science team |
| 4 | **Forgot-password flow** is not built. An Admin cannot reset a password in the UI. | Users who forget a password need a database change today. | Next release |
| 5 | **Antivirus scanning** of uploads is not built (content checks for scripts and macros are). | Recommended if students upload from unmanaged devices. | College IT |
| 6 | **Docker images were not built** on the development machine. | Build once on the server and check `docker compose ps`. | Deployer |
| 7 | A third party can lock a known email address by failing five sign-ins. | Low impact (15 minutes); every lock-out is audited. | Accept or add CAPTCHA |

## 8. Phase history

| Phase | Dates (2026) | Delivered |
|---|---|---|
| 1 | 12-18 Oct | requirement analysis and project setup |
| 2 | 19-25 Oct | landing page, authentication, user management |
| 3 | 26 Oct-1 Nov | student dashboard and profile management |
| 4 | 2-8 Nov | recruiter dashboard and job management |
| 5 | 9-15 Nov | admin and placement cell panel |
| 6 | 16-22 Nov | job application and placement drive workflows |
| 7 | 23-29 Nov | reports, analytics, notifications |
| 8 | 30 Nov-6 Dec | security hardening, audit log, integration and system testing |
| 9 | 7-12 Dec | end-to-end validation, performance, responsive UI, documentation, deployment package, handover |
