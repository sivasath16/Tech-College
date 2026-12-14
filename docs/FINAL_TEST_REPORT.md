# Final validation report (Phase 9)

Date: 7-12 December 2026 · Application version 1.0.0 · Builds on [SYSTEM_TEST_REPORT.md](SYSTEM_TEST_REPORT.md) (Phase 8).

## 1. Result

| Check | Result |
|---|---|
| Automated tests (`pytest`, real PostgreSQL) | **267 passed**, 0 failed (257 from Phases 1-8 plus 10 new) |
| Line coverage of `app/` | **99%** (1,857 statements, 10 not run) |
| Browser end-to-end (`e2e/full_flow.mjs`, Chrome) | **passed**: 11 steps, 3 roles, no browser console errors |
| Responsive layout (`e2e/responsive.mjs`) | **78 screens, 0 problems** at 375, 768 and 1280 px (22 problems found and fixed first) |
| Performance, 2,000 students / 12,000 applications | slowest list endpoint **79 ms** (was 343 ms); no endpoint issues more than 9 SQL statements |
| Generated documents match the code | enforced by two tests |
| Frontend build / lint | builds; lint shows only the 3 pre-existing `set-state-in-effect` warnings |

## 2. End-to-end test (7 Dec)

`e2e/full_flow.mjs` drives the real UI, against an empty database, through the whole placement workflow:

| # | Step | Verified |
|---|---|---|
| 1 | Student registers with mobile OTP | form blocked until OTP verified; account created |
| 2 | Recruiter registers | success screen; **login refused while pending** |
| 3 | Admin approves the recruiter | confirmation shown |
| 4 | Recruiter publishes a posting | posting listed as pending |
| 5 | Student looks for the posting | **not visible before admin verification** |
| 6 | Admin verifies the posting | published |
| 7 | Student uploads a resume and applies | application listed |
| 8 | Recruiter shortlists, schedules an interview, marks interviewed, selects, issues an offer (PDF) | each step confirmed |
| 9 | Student sees the interview and the offer, accepts | status becomes placed |
| 10 | Admin sees the student as placed; placement report, company report and audit log checked through the API | 1 placed, 1 accepted offer, company row selected=1; `RECRUITER_APPROVED`, `JOB_APPROVED` present |
| 11 | Student dashboard shows **Placed** | yes |

The same flows, plus every rejection path (wrong role, ineligible student, invalid status jump, expired deadline, duplicate
application, second offer), are covered by the API tests `test_phase8_integration.py`, `test_phase6.py` and
`test_recruiter.py`.

## 3. Performance (8 Dec)

Data set: `scripts/seed_load.py` (2,000 students, 60 companies, 300 postings, 12,000 applications, 40 drives, 20,000
notifications, 5,000 audit rows). `scripts/perf_check.py` takes the median of 5 calls per endpoint through the real
application and counts SQL statements. Same machine, same data, before and after the changes.

| Endpoint | Before: ms / SQL / KB | After: ms / SQL / KB |
|---|---|---|
| `GET /admin/students` | 343 / **2,002** / 674 | 79 / **2** / 674 |
| `GET /admin/jobs` | 43 / **302** / 127 | 7 / **3** / 127 |
| `GET /admin/recruiters` | 14 / **62** / 14 | 6 / **2** / 14 |
| `GET /admin/applications` | 302 / 2 / **4,166** | 56 / 4 / **174** (paged: 500 rows by default, the screen asks for 100) |
| `GET /admin/reports/placement-stats` | 304 / 3 / 0 | 12 / 5 / 0 |
| `GET /admin/reports/departments` | 325 / 3 / 1 | 8 / 3 / 1 |
| `GET /admin/reports/companies` | 352 / 4 / 11 | 9 / 4 / 11 |
| `GET /admin/reports/applications` | 306 / 3 / 40 | 6 / 2 / 40 |
| every other endpoint | under 50 ms | under 50 ms |

What was wrong and how it was fixed:

1. **One query per row** on the Admin student, job and recruiter lists (the related user or applicant count was fetched
   inside a loop). Now loaded with the list query or one grouped query.
2. **Reports loaded every application and its history into Python.** Now computed by PostgreSQL (`GROUP BY`, `FILTER`,
   `EXISTS`). The output of all five reports was compared with the old output on the 12,000-application data set and is
   identical; the "furthest stage reached" rule for rejected candidates is covered by a regression test.
3. **The Admin application list returned all 12,000 rows (4 MB).** It is now paged: `limit` (1-1000, default 500), `offset`,
   total in the `X-Total-Count` header; the UI shows 100 per page with Previous / Next.
4. `EXPLAIN` on the hot student, notification and job queries shows index scans; no new index was needed.

Guard against regression: `test_list_endpoints_use_a_constant_number_of_queries` counts SQL statements for eight Admin
endpoints, adds rows, and fails if the count changes.

Remaining slowest call: `GET /admin/reports/drives`, 47 ms, because eligibility is counted per drive in Python. Acceptable at
this size; move it into SQL if the student count passes about 10,000.

## 4. Responsive layout (9 Dec)

`e2e/responsive.mjs` signs in as each role and opens every screen and dashboard tab at phone (375 px), tablet (768 px)
and desktop (1280 px). It fails on sideways page scrolling, content wider than the screen outside a scrollable table, or a
control under 28 px tall. Screenshots are taken at every size.

| Found on phone | Cause | Fix |
|---|---|---|
| Header 413 px wide, page scrolled sideways (22 screens) | logo and four links in one non-wrapping row | header and links wrap below 600 px |
| Recruiter "Find candidates" 510 px wide | table not inside a scroll container | wrapped in `card scroll` |
| Job cards unreadable: text squeezed into a 100 px column | logo, text and button in one row | button drops under the text, full width |
| Tab pills ran past the card edge | no wrapping | `flex-wrap` |

Tablet and desktop had no problems. After the fixes: 78 screens checked, 0 problems.

## 5. Defects found in Phase 9

| # | Found by | Defect | Status |
|---|---|---|---|
| 1 | performance run | N+1 queries on Admin students, jobs, recruiters | fixed |
| 2 | performance run | reports scale with row count (300 ms at 12,000 applications) | fixed |
| 3 | performance run | unbounded 4 MB Admin application list | fixed (paging) |
| 4-6 | responsive run | header overflow, candidate table overflow, cramped job cards on phones | fixed |
| 7 | responsive run | tab pills overflowing on narrow cards | fixed |
| 8 | deployment check | `VITE_API_URL=` (empty, same-origin) silently fell back to `http://localhost:8000` | fixed (`??` instead of `||`) |
| 9 | test run | generated schema document differed between runs (unordered sets) | fixed (sorted output) |

No functional defect was found by the end-to-end run itself: the workflow, the permission rules and the audit trail behaved as specified.

## 6. Not verified, and risks

- **Docker images:** `docker-compose.yml` and both Dockerfiles are written but were **not built**: the Docker daemon on the
  development machine stopped during the build. Verified instead: production-mode start of the API on a fresh database
  (migration, seed, `/health`, `Strict-Transport-Security`), the frontend build with relative API URLs, and a
  `pg_dump` / `pg_restore` round trip that keeps the audit triggers. Build and start the stack once on the target server.
- **nginx configuration** was not run (nginx is not installed here); it is a short standard file.
- **Email** was verified against a local SMTP sink only; no live provider.
- **SMS:** mock OTP only.
- **Data Scientist outputs** have not been received; the import endpoint and screen are tested with sample data and the placeholder entry is removed.
- Open limits (no forgot-password flow, no antivirus scan, lock-out can be triggered by a third party) are listed in [ARCHITECTURE.md](ARCHITECTURE.md) section 9.

## 7. How to repeat these checks

```bash
cd backend && .venv/bin/python -m pytest -q                               # 267 tests
cd backend && .venv/bin/coverage run --source=app -m pytest -q && .venv/bin/coverage report
# performance: see DATABASE.md section 7
# browser: see e2e/README.md  (full_flow.mjs, responsive.mjs)
```
