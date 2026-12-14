# College Placement Management Portal

React (Vite) + FastAPI + PostgreSQL. Version 1.0.0. Students, recruiters and the placement cell manage registration, postings, applications, interviews, offers, drives and reports in one application.

**Start here:** [handover summary](docs/HANDOVER.md) · [technical documentation](docs/ARCHITECTURE.md) · [API reference](docs/API.md) · [database setup](docs/DATABASE.md) · [deployment](docs/DEPLOYMENT.md) · [demo script](docs/DEMO.md) · [final test report](docs/FINAL_TEST_REPORT.md)

## Backend
```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # set SECRET_KEY, DATABASE_URL
createdb placement_portal
.venv/bin/alembic upgrade head
.venv/bin/python -m scripts.seed  # default admin + sample announcements
.venv/bin/python -m scripts.seed_demo  # Phase 3 demo recruiters, jobs, drives, student asha@college.edu / Passw0rdOK
.venv/bin/uvicorn app.main:app --reload --port 8000   # Swagger: http://localhost:8000/docs
```
Tests (needs a `placement_portal_test` database): `createdb placement_portal_test && .venv/bin/python -m pytest -q` (267 tests, about 40 seconds)

## Frontend
```bash
cd frontend && npm install && cp .env.example .env && npm run dev   # http://localhost:5173
```

## Key behaviour
- Student: register with college ID, email, mobile (mock OTP, logged to server console), academic profile.
- Recruiter: register with company details and logo; account is `PENDING` until an Admin approves it.
- Recruiter (Phase 4): company profile + logo, job/internship postings (CGPA and department eligibility), candidate search, applicant review, shortlisting, interview scheduling, selection. Demo: `hr@acme.com` / `Passw0rdOK` after `scripts.seed_demo`.
- Admin (Phase 5): dashboard summary, student database (search, record view, activate/deactivate, placement status), recruiter approval, **job verification (new postings stay hidden from students until approved)**, placement drives, announcements, application tracking, placement confirmation, audit log.
- Workflows (Phase 6): enforced application status transitions with a recorded history, drive registration with eligibility checks, admin attendance and participation tracking, recruiter offer-letter upload (PDF) and student accept / decline (accepting marks the student PLACED).
- Reports & notifications (Phase 7): Admin reports (placement statistics, departments, companies, drive participation, applications by job, CSV export), import of approved analytics outputs, in-app notifications with a bell for every role, interview / drive reminders and optional email.
  - Email is off until `SMTP_HOST` is set in `.env` (see `.env.example`); without it notifications stay in-app and emails are logged and skipped.
  - Reminders: `.venv/bin/python -m scripts.send_reminders` (run hourly from cron; see `docs/DEPLOYMENT.md` for the crontab line and a systemd timer) or the Admin "Send reminders now" button.
- Security & testing (Phase 8): login lock-out and OTP throttling, change password (signs out other sessions), upload content checks and private, attachment-only downloads, security headers and request-size limit, append-only audit log (Admin **Audit Log** page, includes sign-ins, report exports and resume views), production start-up guard.
  - Docs: [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) (all `.env` settings, **SMTP setup, hourly reminders cron/systemd**, HTTPS, database roles, go-live checklist), [`docs/SECURITY.md`](docs/SECURITY.md) (controls and the tests that prove them), [`docs/SYSTEM_TEST_REPORT.md`](docs/SYSTEM_TEST_REPORT.md) (Phase 8: 257 tests, 99% coverage, defects found and fixed).
- Roles (STUDENT / RECRUITER / ADMIN) enforced by `require_roles` on the API and `ProtectedRoute` in the UI.
- Default admin (change in `.env`): `admin@college.edu` / `Admin@12345`.
- Final validation (Phase 9): browser end-to-end test and responsive-layout check in [`e2e/`](e2e/README.md), performance tuning (lists and reports 4-50x faster, Admin application list paged), generated API and schema documents (kept in step with the code by tests), Docker Compose and nginx deployment files. See [`docs/FINAL_TEST_REPORT.md`](docs/FINAL_TEST_REPORT.md).
