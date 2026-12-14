import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DataError, IntegrityError

from app import audit  # noqa: F401  (registers the append-only trigger on audit_logs)
from app.core.config import production_config_problems, settings
from app.middleware import SecurityMiddleware
from app.routers import admin, announcements, auth, notifications, reports, recruiter, student

log = logging.getLogger("placement")

if problems := production_config_problems():
    raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))

app = FastAPI(title="College Placement Management Portal API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Total-Count", "Content-Disposition", "Retry-After"],
)
app.add_middleware(SecurityMiddleware)  # added last so it wraps everything, including CORS preflight responses


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    """Report what is wrong, never the submitted values: they can hold passwords, and non-finite numbers
    such as `1e400` cannot be serialised back to JSON (which used to crash with a 500)."""
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse({"detail": errors}, status_code=422)


@app.exception_handler(IntegrityError)
async def integrity_error(_: Request, exc: IntegrityError):
    log.warning("integrity error: %s", exc.orig)
    return JSONResponse({"detail": "The request conflicts with existing data"}, status_code=409)


@app.exception_handler(DataError)
async def data_error(_: Request, exc: DataError):
    log.warning("data error: %s", exc.orig)
    return JSONResponse({"detail": "A value in the request is out of range or not allowed"}, status_code=422)


@app.exception_handler(Exception)
async def unhandled_error(_: Request, exc: Exception):
    log.exception("unhandled error")
    return JSONResponse({"detail": "Internal server error"}, status_code=500)


API = "/api/v1"
app.include_router(auth.router, prefix=API)
app.include_router(admin.router, prefix=API)
app.include_router(announcements.router, prefix=API)
app.include_router(reports.router, prefix=API)
app.include_router(notifications.router, prefix=API)
app.include_router(student.router, prefix=API)
app.include_router(recruiter.router, prefix=API)

(settings.upload_dir / "logos").mkdir(parents=True, exist_ok=True)
app.mount("/media/logos", StaticFiles(directory=settings.upload_dir / "logos"), name="logos")


@app.get("/health", tags=["System"])
def health():
    return {"status": "ok"}
