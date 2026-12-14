# Deployment guide: configuration, email, reminders and release steps

This guide covers what has to be configured before the portal runs in production. All settings are environment
variables, read from `backend/.env` (never commit that file) or from the process environment.

## 1. Environment variables

| Variable | Default | Production value |
|---|---|---|
| `ENVIRONMENT` | `development` | `production`. Turns on the start-up safety check, HSTS, and hides the development OTP from API responses. |
| `DATABASE_URL` | `postgresql+psycopg://localhost/placement_portal` | A dedicated database user with a strong password. |
| `SECRET_KEY` | placeholder | Random, at least 32 characters. Signs login tokens and OTP hashes. Rotating it signs everyone out. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | `60` or less. |
| `CORS_ORIGINS` | `http://localhost:5173` | The real frontend origin(s), comma separated, e.g. `https://placement.college.edu`. No `localhost`. |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | `admin@college.edu` / `Admin@12345` | Used once by `scripts.seed` to create the first admin. Set a unique password **before** seeding; afterwards the admin can change it in the portal (**Account → Change password**). |
| `UPLOAD_DIR` | `backend/uploads` | An absolute path on persistent storage that is backed up. Not served by the web server. |
| `LOGIN_MAX_ATTEMPTS` / `LOGIN_LOCKOUT_MINUTES` | `5` / `15` | Failed sign-ins before an account is locked, and for how long. |
| `OTP_MAX_SENDS_PER_HOUR` | `5` | OTP requests allowed per mobile number per hour. |
| `MAX_REQUEST_BYTES` | `8388608` | Largest accepted request body. Individual documents are limited to 5 MB. |
| `BCRYPT_ROUNDS` | `12` | Leave at 12 or higher. |
| `SMTP_HOST` | empty | Mail server. **Empty = email off** (see section 2). |
| `SMTP_PORT` | `587` | `587` (STARTTLS) or `465` (implicit TLS). |
| `SMTP_USER` / `SMTP_PASSWORD` | empty | Mail account credentials (use an app password or API key, not a personal password). |
| `SMTP_FROM` | `Placement Portal <no-reply@college.edu>` | Sender shown to students and recruiters. Must be allowed by your mail provider. |
| `SMTP_STARTTLS` | `true` | Keep `true` on port 587. Ignored on port 465, which is always encrypted. |
| `REMINDER_HOURS` | `24` | How far ahead reminders look (interviews and drives starting within this many hours). |

### Start-up safety check

With `ENVIRONMENT=production` the API **refuses to start** (and prints why) if any of these is true:

- `SECRET_KEY` is the placeholder, starts with `change-me`, or is shorter than 32 characters
- `ADMIN_PASSWORD` is still `Admin@12345`
- `CORS_ORIGINS` contains `localhost` or `127.0.0.1`
- `SMTP_HOST` is set, `SMTP_STARTTLS` is `false` and the port is not 465 (unencrypted mail)

Generate a key with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

### Example production `backend/.env`

```ini
ENVIRONMENT=production
DATABASE_URL=postgresql+psycopg://portal_app:STRONG_DB_PASSWORD@db.internal/placement_portal
SECRET_KEY=PASTE_THE_GENERATED_VALUE
CORS_ORIGINS=https://placement.college.edu
ADMIN_EMAIL=placement-cell@college.edu
ADMIN_PASSWORD=A-Unique-Strong-Passw0rd
UPLOAD_DIR=/var/lib/placement-portal/uploads

SMTP_HOST=smtp.office365.com
SMTP_PORT=587
SMTP_USER=placement-portal@college.edu
SMTP_PASSWORD=APP_PASSWORD
SMTP_FROM=Placement Cell <placement-portal@college.edu>
SMTP_STARTTLS=true
REMINDER_HOURS=24
```

Protect the file: `chmod 600 backend/.env`.

## 2. Email notifications (SMTP)

Every notification is always stored in the portal (bell icon and Notifications page). Email is an optional extra:

- `SMTP_HOST` empty: each notification's email status is `SKIPPED`. Nothing is sent and nothing fails.
- `SMTP_HOST` set: the email is queued as `PENDING` in the same database transaction as the event, and a background
  thread sends it right after the transaction commits. A slow or failing mail server never delays or breaks a request.
  Each message ends as `SENT` or `FAILED`; failed messages are **not** retried automatically.
- Connections verify the server certificate and host name. Port 587 uses STARTTLS; port 465 uses implicit TLS.

Typical settings (check your provider's current documentation and create an app password / SMTP credential):

| Provider | `SMTP_HOST` | `SMTP_PORT` | Notes |
|---|---|---|---|
| Microsoft 365 | `smtp.office365.com` | `587` | SMTP AUTH must be enabled for the mailbox. |
| Gmail / Google Workspace | `smtp.gmail.com` | `587` | Use an app password. |
| Amazon SES | `email-smtp.<region>.amazonaws.com` | `587` | Use the SES SMTP credentials; verify the `SMTP_FROM` domain. |
| College mail relay | as provided by IT | `587` or `465` | Ask IT to allow the server's IP. |

### Check the configuration

After editing `.env`, send a test message from the server (replace the address):

```bash
cd backend
.venv/bin/python -c "from app.notifications import send_email; send_email('you@college.edu', 'Portal test', 'SMTP works.')"
```

No output means the message was accepted. An exception names the problem (wrong password, blocked port, certificate error).
Then trigger a real notification (for example approve a job) and open **Notifications**: the email status badge shows
`SENT`, `FAILED` or `SKIPPED`. Failures are logged by the `placement` logger with the reason.

## 3. Scheduled reminders (cron)

Interview and placement-drive reminders are created by `backend/scripts/send_reminders.py`. The script:

1. creates an in-app reminder for every student who has an interview, or is registered for a drive, starting within the next
   `REMINDER_HOURS` hours,
2. then delivers any emails still waiting in the queue.

It is **idempotent**: a unique `(user, reminder)` key means running it every hour never sends the same reminder twice,
and several copies running at once are safe.

### crontab (recommended)

```bash
crontab -e
```

```cron
# Placement portal reminders: every hour, on the hour
0 * * * *  cd /opt/placement-portal/backend && .venv/bin/python -m scripts.send_reminders >> /var/log/placement-reminders.log 2>&1
```

- Use absolute paths, and `cd` into `backend` so `.env` and the `scripts` package are found.
- Run it as the same user that owns the application and can read `backend/.env`.
- Optional argument: hours ahead for that run, e.g. `... -m scripts.send_reminders 48`.
- Cron uses the server's time zone; reminders themselves are computed in UTC, so the schedule only controls how often the check runs.
- Create the log file first and rotate it (for example with `logrotate`): `sudo touch /var/log/placement-reminders.log && sudo chown <app-user> /var/log/placement-reminders.log`.

Each run prints a line such as `Reminders created: 3 interview, 1 drive` (and `Emails sent: 4, failed: 0` when email is on).

### systemd timer (alternative)

`/etc/systemd/system/placement-reminders.service`

```ini
[Unit]
Description=Placement portal reminders

[Service]
Type=oneshot
User=placement
WorkingDirectory=/opt/placement-portal/backend
ExecStart=/opt/placement-portal/backend/.venv/bin/python -m scripts.send_reminders
```

`/etc/systemd/system/placement-reminders.timer`

```ini
[Unit]
Description=Run placement reminders hourly

[Timer]
OnCalendar=hourly
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now placement-reminders.timer
systemctl list-timers placement-reminders.timer      # next / last run
journalctl -u placement-reminders.service -n 20       # output of the last runs
```

### Manual run

An Admin can also press **Send reminders now** in Reports & Analytics, or call `POST /api/v1/admin/reminders/run?hours=24`.
Each manual run is written to the audit log (`REMINDERS_RUN`).

## 4. Running the application

```bash
cd backend
.venv/bin/pip install -r requirements.txt
.venv/bin/alembic upgrade head          # also installs the append-only audit trigger
.venv/bin/python -m scripts.seed        # creates the admin from ADMIN_EMAIL / ADMIN_PASSWORD
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2 --proxy-headers --forwarded-allow-ips=127.0.0.1
cd ../frontend && npm ci && VITE_API_URL=https://placement.college.edu npm run build   # serve dist/ as static files
```

- Put the API and the built frontend behind a reverse proxy (nginx, Caddy) that terminates **HTTPS**. The API sends
  `Strict-Transport-Security` in production.
- `--proxy-headers --forwarded-allow-ips` lets the audit log record the real client IP instead of the proxy's.
- Do not expose `UPLOAD_DIR` through the web server. Resumes, certificates and offer letters are only available through
  authenticated API endpoints. Only `/media/logos` (company logos) is public.
- The mock SMS OTP is written to the server log. Connect a real SMS gateway before accepting public registrations.

## 5. Database and backups

- Create a dedicated login role for the application, not the database owner/superuser. The audit table is protected by a
  trigger that rejects `UPDATE`, `DELETE` and `TRUNCATE`; a role that owns the table could still drop the trigger, so keep
  the application role separate:

  ```sql
  CREATE ROLE portal_app LOGIN PASSWORD '...';
  GRANT CONNECT ON DATABASE placement_portal TO portal_app;
  GRANT USAGE ON SCHEMA public TO portal_app;
  GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO portal_app;
  GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO portal_app;
  REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM portal_app;
  ```

  Run `alembic upgrade head` as the owner role, and the API as `portal_app`.
- Back up both the database (`pg_dump`) and `UPLOAD_DIR` together; they refer to each other.

## 6. Option A: Docker Compose (one machine)

`docker-compose.yml` at the repository root starts PostgreSQL, the API and an nginx web container that serves the built
frontend and forwards `/api` and `/media` to the API. The browser talks to a single address, so no CORS or API URL
needs to be configured in the frontend.

```bash
cp deploy.env.example .env       # replace every value: passwords, SECRET_KEY, PUBLIC_URL (your https address)
docker compose up -d --build     # builds both images, runs `alembic upgrade head`, starts the API
docker compose exec api python -m scripts.seed          # creates the admin from ADMIN_EMAIL / ADMIN_PASSWORD
docker compose ps                # db and api should be "healthy"
curl -s http://localhost:8080/health
```

- The stack runs with `ENVIRONMENT=production`, so the start-up guard applies: `PUBLIC_URL` must be a real address (not
  `localhost`) and the secrets must not be the defaults. Put HTTPS in front of port 8080 (load balancer, Caddy, certbot).
- Data lives in two volumes, `pgdata` and `uploads`. Back up both (section 5).
- Reminders: run the script inside the API container from the host's crontab:
  `0 * * * * cd /srv/placement-portal && docker compose exec -T api python -m scripts.send_reminders >> /var/log/placement-reminders.log 2>&1`
- The compose file uses one database role for migrations and the API. For the stricter two-role setup of section 5, create
  `portal_app` as shown there and put its credentials in `DATABASE_URL`.
- Update: `git pull && docker compose up -d --build` (migrations run on start). Roll back by checking out the previous tag and rebuilding.
- The images could not be built on the development machine used for this project because the Docker daemon there stopped
  during the build, so run the commands above once on the target server and check `docker compose ps` before go-live. The
  pieces were verified separately: the API starts in production mode against a fresh database with `alembic upgrade head`
  and `scripts.seed`, and the frontend builds with relative API URLs (`VITE_API_URL` empty).

## 7. Option B: without Docker (systemd + nginx)

1. Install Python 3.14, Node 22, PostgreSQL 17 and nginx. Create the database and roles (section 5).
2. `cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`, write `backend/.env` (section 1), then
   `alembic upgrade head` and `python -m scripts.seed`.
3. API service, `/etc/systemd/system/placement-api.service`:

   ```ini
   [Unit]
   Description=Placement portal API
   After=network.target postgresql.service

   [Service]
   User=portal
   WorkingDirectory=/srv/placement-portal/backend
   EnvironmentFile=/srv/placement-portal/backend/.env
   ExecStart=/srv/placement-portal/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2 --proxy-headers --forwarded-allow-ips=127.0.0.1
   Restart=on-failure

   [Install]
   WantedBy=multi-user.target
   ```

   `sudo systemctl enable --now placement-api`
4. Frontend: `cd frontend && npm ci && VITE_API_URL= npm run build`, copy `dist/` to `/var/www/placement`.
5. nginx: use `frontend/deploy/nginx.conf` as the site file, change `root` to `/var/www/placement`, replace `http://api:8000`
   with `http://127.0.0.1:8000`, and copy `frontend/deploy/proxy.inc` to `/etc/nginx/conf.d/proxy.inc`. Add HTTPS with certbot.
6. Install the reminders cron line or timer (section 3).

## 8. Go-live checklist

- [ ] `ENVIRONMENT=production`, unique `SECRET_KEY` and `ADMIN_PASSWORD`, real `CORS_ORIGINS`; the API starts without the safety-check error
- [ ] `alembic upgrade head` completed; `alembic current` shows `c7e4a9d21f10` (head) or later
- [ ] `GET /health` returns `{"status":"ok"}` through the public address, and the response carries `Strict-Transport-Security`
- [ ] HTTPS in front of the API and the frontend
- [ ] SMTP test message received; a real notification shows `SENT`
- [ ] Cron line or systemd timer installed; the log shows a run in the last hour
- [ ] Application database role separated from the owner; backups scheduled for the database and `UPLOAD_DIR`; one restore tested
- [ ] Admin signs in, changes the initial password (**Account → Change password**), opens **Audit Log** and sees the `LOGIN` entry with the expected IP address
- [ ] `seed_demo` was **not** run; no account uses the password `Passw0rdOK`
- [ ] SMS gateway connected, or registration kept private (the mock OTP is logged on the server)
