# Database setup and operations

PostgreSQL 15 or newer (developed and tested on 17). The column-by-column reference with an ER diagram is in
[DATABASE_SCHEMA.md](DATABASE_SCHEMA.md); this page covers how to create, migrate, seed, back up and reset the database.

## 1. Create the database

```bash
# as a PostgreSQL superuser (on macOS with Homebrew your own login already is one)
createdb placement_portal                 # development
createdb placement_portal_test            # only needed to run the test suite
```

Production: create the database and two roles, as described in [DEPLOYMENT.md](DEPLOYMENT.md) section 5. `portal_owner`
runs migrations; `portal_app` serves the API and cannot change or delete audit rows.

Point the application at it with `DATABASE_URL` in `backend/.env`:

```
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/placement_portal
```

## 2. Create the tables (migrations)

The schema is managed by Alembic; never create tables by hand.

```bash
cd backend
.venv/bin/alembic upgrade head      # create or update every table, index, constraint and trigger
.venv/bin/alembic current           # shows the applied revision; head is c7e4a9d21f10
.venv/bin/alembic history           # the seven revisions, newest first
```

| Revision | Adds |
|---|---|
| `c7e4a9d21f10` | Phase 8: login lock-out columns, token version, audit IP address, CHECK constraints, append-only audit trigger |
| `bc281ab34d03` | Phase 7: notifications, email queue, analytics outputs |
| `93e3d1478559` | Phase 6: application status history, drive registrations, offer file |
| `b140fb949576` | Phase 5: job verification |
| `ea655497a0ad` | Phase 4: job department eligibility |
| `5bdbd1564e27` | Phase 3: documents, jobs, applications, interviews, offers, drives |
| `21dce3e5e215` | Initial schema: users, students, recruiters, announcements, audit log, OTP |

`upgrade head` is safe to run repeatedly. Roll back one step with `alembic downgrade -1` (take a backup first).

## 3. Load the first data

```bash
.venv/bin/python -m scripts.seed          # the admin account (ADMIN_EMAIL / ADMIN_PASSWORD) and two announcements
.venv/bin/python -m scripts.seed_demo     # optional: demo recruiters, postings, drives and student asha@college.edu
```

Both scripts are idempotent. Do not run `seed_demo` on a production database: it creates accounts with the known
password `Passw0rdOK`.

## 4. Check the result

```bash
psql placement_portal -c '\dt'                                   # 16 tables plus alembic_version
psql placement_portal -c 'select email, role from users'         # the admin exists
psql placement_portal -c "select count(*) from audit_logs"       # audit table is readable
```

The integrity rules the application relies on are in the database, not only in Python:

- every foreign key has an explicit `ON DELETE` rule (deleting a user removes their profile, applications and notifications);
- CGPA is limited to 0-10, percentages to 0-100, `min_cgpa` on postings and drives to 0-10 (CHECK constraints);
- one application per student and posting; one registration per student and drive; one offer per application (unique constraints);
- `audit_logs` rejects `UPDATE`, `DELETE` and `TRUNCATE` through triggers.

## 5. Back up and restore

Back up the database **and** the upload folder together (offer letters, resumes and certificates are files referenced by rows).

```bash
pg_dump -Fc placement_portal > placement_portal_$(date +%F).dump
tar czf uploads_$(date +%F).tgz -C backend uploads            # or the directory set in UPLOAD_DIR

# restore into an empty database
createdb placement_portal_restored
pg_restore -d placement_portal_restored --no-owner placement_portal_2026-12-12.dump
```

Test a restore at least once before go-live: restore into a scratch database, set `DATABASE_URL` to it and confirm
`GET /health` and a login work. A custom-format dump (`-Fc`) is restored with `pg_restore`, not `psql`.

## 6. Reset a development database

```bash
dropdb placement_portal && createdb placement_portal
cd backend && .venv/bin/alembic upgrade head && .venv/bin/python -m scripts.seed
```

The audit trigger blocks `TRUNCATE audit_logs`; dropping the database is the supported way to start over.

## 7. Performance data set

`scripts/seed_load.py` fills a database whose name ends in `_perf` with 2,000 students, 60 companies, 300 postings,
12,000 applications and 20,000 notifications; `scripts/perf_check.py` then times every list and report endpoint and
counts its SQL statements. It refuses to run against any other database name.

```bash
createdb placement_portal_perf
export DATABASE_URL=postgresql+psycopg://localhost/placement_portal_perf
cd backend && .venv/bin/alembic upgrade head && .venv/bin/python -m scripts.seed_load && .venv/bin/python -m scripts.perf_check
```
