# System test report: Phase 8 (30 Nov - 6 Dec 2026)

**Result: 257 of 257 automated tests pass; line coverage of `backend/app` is 99% (1,875 statements, 10 not executed).**
The Phase 1-7 regression suite (123 tests) passes unchanged except for helper updates listed in section 6.

## 1. Scope and environment

| Item | Value |
|---|---|
| Application | FastAPI 0.161 + SQLAlchemy 2.1 + PostgreSQL 17 backend, React 19 + Vite frontend, version 0.8.0 |
| Test runner | pytest 9.1, `fastapi.testclient` (real HTTP stack, real PostgreSQL database `placement_portal_test`, schema rebuilt for every test) |
| Coverage tool | `coverage run --source=app -m pytest` |
| Browser checks | Google Chrome, driven with Playwright, against the running API and frontend |
| Run time | about 38 seconds (was 134 seconds in Phase 7: bcrypt cost is 4 in tests, 12 in production) |

Run it yourself:

```bash
cd backend
createdb placement_portal_test        # once
.venv/bin/python -m pytest -q         # 257 passed
.venv/bin/pip install coverage && .venv/bin/python -m coverage run --source=app -m pytest -q && .venv/bin/python -m coverage report
```

## 2. Results by suite

| Suite (`backend/tests/`) | Tests | Passed | Focus |
|---|---:|---:|---|
| `test_auth.py`, `test_rbac.py` | 18 | 18 | Registration, OTP, login, role guard (Phase 2) |
| `test_student.py` | 18 | 18 | Profile, uploads, jobs, applications (Phase 3) |
| `test_recruiter.py` | 23 | 23 | Postings, candidates, interviews (Phase 4) |
| `test_admin.py` | 20 | 20 | Admin dashboard, verification, audit (Phase 5) |
| `test_phase6.py` | 13 | 13 | Status workflow, drives, offers |
| `test_phase7.py` | 31 | 31 | Reports, analytics import, notifications, email |
| `test_phase8_security.py` | 40 | 40 | Authentication, authorisation matrix, tokens, headers, CORS, config guard, password change |
| `test_phase8_files.py` | 34 | 34 | Resume / certificate / offer-letter / logo handling |
| `test_phase8_audit.py` | 17 | 17 | Audit coverage, tamper resistance, filters |
| `test_phase8_integration.py` | 13 | 13 | Cross-module workflows, database relationships |
| `test_phase8_inputs.py` | 30 | 30 | Error handling and invalid input |
| **Total** | **257** | **257** | |

## 3. What was verified, by task

### 30 Nov: Authentication, authorisation, role-based access
- **Route matrix.** The test reads the OpenAPI document and calls all 85 operations anonymously (78 require a login: all
  must return 401) and with each of the three roles (wrong role must return 403, correct role must not be refused).
- Account lock-out after 5 failed sign-ins, lock expiry, counter reset, identical answers for unknown email and wrong password.
- OTP throttling (5 per hour per number), OTP guess cap, one-time use.
- Forged tokens: expired, wrong key, `alg: none`, missing `exp`/`sub`/`role`, escalated role, non-numeric subject, unknown user, malformed header.
- Tokens die when the account is deactivated, the role changes, or the password changes.
- Ownership: student-to-student and recruiter-to-recruiter access to applications, offers, files and notifications returns 404.
- Mass assignment: role, approval state, placement status, file path cannot be set by the client.
- Production start-up guard (default secrets refuse to start, checked in a real subprocess).

### 1 Dec: Secure file handling
- Every download is an attachment, `no-store`, `nosniff`, and only reachable with the right login (6 download routes tested).
- Uploads: executable renamed to `.pdf`, HTML payload, wrong declared type, empty file, 5 MB boundary (accepted) and 5 MB + 1 byte (413),
  PDFs with `/JavaScript`, `/Launch`, `/EmbeddedFile`, `/OpenAction`, `.docx` with macros or ActiveX, a plain zip, truncated zip, zip bomb, fake WebP, SVG logo.
- File-name header injection (`"`, CR/LF, `../`), path traversal through `/media`, stored path escaping the upload folder, file missing from disk.
- Offer letters: only the selected candidate's recruiter issues them and only that student opens them.

### 2 Dec: Audit logging
- Every administrative mutation (21 distinct actions) writes one entry with admin id, entity, details and client IP.
- Failed or rejected actions leave no entry; non-admins cannot read or create entries; no secrets appear in details.
- `UPDATE`, `DELETE` and `TRUNCATE` on `audit_logs` are rejected by the database.
- Filtering (action, entity, admin, date), pagination and invalid parameters.

### 3 Dec: API integration testing across Student, Recruiter and Admin
- Full lifecycle in one test: recruiter approved, job verified, student applies, shortlisted, interview, interviewed, selected, offer uploaded and downloaded,
  offer accepted, student PLACED, reports and notifications agree, status history is complete and ordered.
- Decline path, closed job, invalid transitions, unapproved content, deactivated account.

### 4 Dec: Functional testing and database relationships
- Generic orphan check: for **every** foreign key in the schema (17), a SQL query proves no child row points at a missing parent after a full workflow.
- Cascades: deleting a student, a recruiter or a job removes exactly the dependent rows (applications, interviews, events, offers, documents, registrations, notifications) and nothing else.
- Constraints rejected by PostgreSQL: missing parent rows, duplicate application, duplicate offer, duplicate e-mail, duplicate notification key, CGPA outside 0-10, percentages outside 0-100, unknown enum value, NULL in a required column.

### 5 Dec: Bug fixing, error handling and invalid input
- **Hostile-input sweep:** every operation is called with 8 invalid IDs (0, -1, 2^66, text, decimal, NUL, SQL text, non-ASCII digit) and 7 invalid bodies (none, `{}`, list, string, number, NUL characters): **about 2,450 requests, none returns a 5xx or leaks a stack trace.**
- Registration, recruiter, job and interview validation tables; numeric overflow, `NaN`, `Infinity`, `1e400`; NUL characters; oversize bodies (declared and streamed); search wildcards; Unicode; whitespace-only text; duplicate submissions; a duplicate-registration race.

### 6 Dec: Regression and system test report
- Full suite repeated three times after the last change (257/257 each time, no flaky test) plus a frontend production build and lint pass; this report.

## 4. Defects found and fixed in Phase 8

| # | Defect | Severity | Fix |
|---|---|---|---|
| 1 | A JSON number such as `1e400` (infinity) in a bounded field made the validation error impossible to serialise: **HTTP 500** | High | Own validation handler that returns field, message and type only |
| 2 | Validation (422) responses echoed the submitted value, so a rejected password came back in the response | Medium | Same handler: values are never echoed |
| 3 | Unlimited password guesses; OTP re-sending also reset the OTP guess counter | High | Account lock-out; OTP send limit |
| 4 | No way to end existing sessions: there was no password change, and a token kept working for its whole lifetime | Medium | `token_version` claim; change-password endpoint signs out every other session; role claim must match the account |
| 5 | SMTP STARTTLS did not verify the server certificate | Medium | `ssl.create_default_context()`; port 465 supported |
| 6 | Admin actions missing from the audit log: creating announcements, running reminders, exporting reports, viewing a student's resume; admin sign-ins | Medium | All now audited, with client IP |
| 7 | Audit rows could be edited or deleted by anyone with database access through the app role | Medium | Append-only trigger (UPDATE/DELETE/TRUNCATE) |
| 8 | Uploaded file names were stored raw and used in `Content-Disposition` (header injection risk) | Medium | `safe_filename`, attachment disposition, strict path check |
| 9 | No content inspection of uploads beyond the first bytes (script-bearing PDFs, macro `.docx`, zip bombs) | Medium | `reject_active_content` |
| 10 | WebP logo accepted with only the `RIFF` marker | Low | `WEBP` marker also checked |
| 11 | CSV export: empty cells were written as `'` (an empty string passes `"" in "=+-@"`), and cells starting with TAB or CR were not neutralised | Low | Explicit non-empty check, TAB/CR added |
| 12 | Search terms containing `%` or `_` matched everything | Low | `icontains(..., autoescape=True)` everywhere |
| 13 | A name of only spaces satisfied the minimum-length rule | Low | Request strings trimmed before validation (`InputModel`) |
| 14 | NUL characters reached PostgreSQL and failed there | Low | Rejected at validation (422); a database `DataError` backstop returns 422 |
| 15 | Deleting a user through the ORM crashed with a NOT NULL violation (the ORM tried to blank `user_id` instead of using `ON DELETE CASCADE`) | Medium | `passive_deletes` + cascade on `User` relationships |
| 16 | Value ranges (CGPA 0-10, percentages 0-100) were enforced only in the API layer | Low (hardening) | Database CHECK constraints |
| 17 | A stored file missing from disk surfaced as an unhandled error instead of "not found" | Low | Clean 404 and an error log line |
| 18 | Duplicate-registration race returned a raw database error | Low | Integrity errors map to 409 |
| 19 | No limit on request size | Low | 8 MB cap, also for streamed bodies |
| 20 | Production could start with the default secret and admin password | High | Start-up guard |

## 5. Coverage

`app/` overall: **99%** (1,865 of 1,875 statements). Files below 100%: `main.py` 98%, `middleware.py` 96% (non-HTTP lifespan scope),
`routers/auth.py` 98%, `routers/recruiter.py` 98%, `routers/student.py` 99% (a few defensive branches). The production start-up refusal is
exercised in a separate process (`test_application_refuses_to_start_with_default_secrets_in_production`).

## 6. Changes to existing tests (regression notes)
- `DOCX` fixture is now a real minimal `.docx` (the old four-byte stub is correctly rejected by the new content check).
- Admin audit listing tests filter by action because sign-ins are now audited too.
- Test fixture clears uploads between tests and disposes pooled connections after the schema is rebuilt (PostgreSQL otherwise
  reported `cache lookup failed for type` when prepared statements outlived dropped enum types).

## 7. Open items and residual risk
- **Data Scientist outputs:** still not received. The import path is tested; no placeholder data exists in the database (0 rows in `analytics_outputs`).
- Email delivery was verified against a local SMTP sink and mocked TLS handshakes, not a real mail provider. Complete the SMTP test in `docs/DEPLOYMENT.md` section 2 on the production server.
- Antivirus scanning, SMS gateway and "forgot password" e-mail flow are not implemented (see `docs/SECURITY.md`).
- Load and concurrency testing beyond the email-delivery race test was not part of this phase.
