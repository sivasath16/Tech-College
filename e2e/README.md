# End-to-end browser test

`full_flow.mjs` drives the real application in Chrome: student and recruiter registration, admin approvals, a job
posting, an application, the interview pipeline, an offer, acceptance and the placement confirmation. It fails with a
clear message if any step does not show the expected result.

Run it against an empty database (it creates its own users):

```bash
createdb placement_portal_e2e
cd backend && DATABASE_URL=postgresql+psycopg://localhost/placement_portal_e2e .venv/bin/alembic upgrade head && DATABASE_URL=postgresql+psycopg://localhost/placement_portal_e2e .venv/bin/python -m scripts.seed
DATABASE_URL=postgresql+psycopg://localhost/placement_portal_e2e UPLOAD_DIR=/tmp/pp_e2e_uploads \
  .venv/bin/uvicorn app.main:app --port 8000 &
cd ../frontend && npm run dev &
cd ../e2e && npm install playwright-core && node full_flow.mjs        # SHOTS=/some/dir to keep screenshots
dropdb placement_portal_e2e
```

Environment: `UI` (default http://localhost:5173), `API` (default http://localhost:8000), `SHOTS` (screenshot folder,
optional), `CHROME_CHANNEL` (default `chrome`).
