# Final demonstration script

About 20 minutes, three roles, one placement from registration to the placed student. Every step below was run in Chrome
by `e2e/full_flow.mjs` (see [FINAL_TEST_REPORT.md](FINAL_TEST_REPORT.md)), so the expected results are real.

## Before the demo (10 minutes earlier)

```bash
createdb placement_portal_demo
cd backend
export DATABASE_URL=postgresql+psycopg://localhost/placement_portal_demo
.venv/bin/alembic upgrade head
.venv/bin/python -m scripts.seed && .venv/bin/python -m scripts.seed_demo
.venv/bin/uvicorn app.main:app --port 8000 &            # API   http://localhost:8000/docs
cd ../frontend && npm run dev &                         # UI    http://localhost:5173
```

Open two browser windows (one normal, one private) so a student and an admin can stay signed in side by side.

| Role | Sign-in | Password |
|---|---|---|
| Admin (placement cell) | `admin@college.edu` | `Admin@12345` |
| Recruiter (demo company) | `hr@acme.com` | `Passw0rdOK` |
| Student (has applications at every stage) | `asha@college.edu` | `Passw0rdOK` |

The student and the new company in Part 1 are created live. Use any 10-digit mobile number; in development the OTP is
shown on the registration page.

## Part 1: new users join (4 min)

1. **Landing page** → *I'm a Student*. Fill College ID `CS2026901`, name, email, password, a mobile number. Press **Send OTP**,
   type the OTP shown under the form, **Verify**. Fill marks, CGPA `8.4`, skills `Python, SQL`. **Create account**.
   *Point out:* the form cannot be submitted until the mobile number is verified; marks and CGPA are range-checked.
2. **Register as a recruiter**: company, contact, email, logo (any PNG), profile text. *Point out:* "pending verification".
3. Try to **sign in as that recruiter**. *Expected:* refused until approved.

## Part 2: the placement cell verifies (3 min)

4. Sign in as **Admin**. **Overview** shows pending recruiters; open **Recruiters** → **Approve** the new company.
5. Sign in as the new recruiter (or `hr@acme.com`) → **Job Postings** → **+ New posting** (title, location, salary, minimum CGPA
   `7`, deadline, skills, description) → **Publish posting**.
6. As **Admin** → **Job Verification**: the posting is *pending*. As **Student** → **Jobs & Internships**: it is **not** visible yet.
7. Admin → **Approve & publish**. *Point out:* the eligible students receive a notification (bell icon); the Audit Log records the approval.

## Part 3: apply and hire (6 min)

8. **Student** → **Documents** → upload a resume (PDF or DOCX). → **Jobs & Internships** → **Apply**.
   Try a job whose CGPA limit is above the student's: **Apply** is disabled with the reason.
9. **Recruiter** → **Applications**: **Shortlist** → **Schedule interview** (date, mode, link) → **Mark interviewed** → **Select**
   → **Upload offer letter** (package, PDF) → **Issue offer letter**. *Point out:* each step is validated; an invalid jump
   (for example Select straight from Applied) is refused with a message.
10. **Student** → **Drives & Updates**: interview details and the offer are shown. **Accept** (confirm the dialog).
    *Point out:* accepting marks the student **Placed**; a second offer can no longer be accepted.
11. **Admin** → **Applications**: the student shows **Placed**. **Reports & Analytics**: placement percentage, department,
    company and drive tables; **Export CSV**. **Audit Log**: filter by action `JOB_APPROVED`, then `REPORT_EXPORTED`.

## Part 4: behind the scenes (4 min)

12. **Security** (second window): five wrong passwords on a student account → *Too many failed attempts. Try again in 15 minutes.*.
    **Account → Change password** with a weak password shows the rules.
13. **API documentation** at `http://localhost:8000/docs`: **Authorize** with a token, call `GET /api/v1/admin/reports/placement-stats`.
    A student token on an admin route returns `403`.
14. **Tests**: in a terminal, `cd backend && .venv/bin/python -m pytest -q` (267 tests, under a minute) and
    `cd e2e && node full_flow.mjs` (the Parts 1-3 flow in a real browser, with an empty database).
15. **Phone layout**: browser dev tools, 375 px wide: header wraps, cards stack their buttons, tables scroll inside their card.

## If something goes wrong

| Symptom | Fix |
|---|---|
| `Unsafe production configuration` on start | `ENVIRONMENT` is `production`; use `development` for the demo |
| Page shows a network error | API not running or `frontend/.env` `VITE_API_URL` points elsewhere (default `http://localhost:8000`) |
| Sign-in says *Too many failed attempts* | wait 15 minutes, or `psql placement_portal_demo -c "update users set failed_logins=0, locked_until=null"` |
| OTP not displayed | `ENVIRONMENT` is `production`; the OTP is then only in the server log |
| Start over | `dropdb placement_portal_demo` and repeat *Before the demo* |
