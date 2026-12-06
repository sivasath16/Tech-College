import io
import logging
import re
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app.core.config import settings

log = logging.getLogger("placement")

LOGO_TYPES = {
    "image/png": (".png", b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": (".jpg", b"\xff\xd8\xff"),
    "image/webp": (".webp", b"RIFF"),
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def otp_expiry() -> datetime:
    return utcnow() + timedelta(minutes=settings.otp_expire_minutes)


async def save_logo(file: UploadFile) -> str:
    """Validate type, size and magic bytes of a company logo and store it. Returns relative path."""
    if file.content_type not in LOGO_TYPES:
        raise HTTPException(422, "Logo must be a PNG, JPEG or WebP image")
    data = await file.read(settings.max_logo_bytes + 1)
    if len(data) > settings.max_logo_bytes:
        raise HTTPException(413, "Logo must be 2 MB or smaller")
    ext, magic = LOGO_TYPES[file.content_type]
    if not data.startswith(magic) or (ext == ".webp" and data[8:12] != b"WEBP"):
        raise HTTPException(422, "File content does not match image type")
    folder = Path(settings.upload_dir) / "logos"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"
    (folder / name).write_bytes(data)
    return f"logos/{name}"


DOC_MAGIC = {
    ".pdf": b"%PDF-",
    ".docx": b"PK\x03\x04",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
}
DOC_CONTENT_TYPES = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "image/png": ".png",
    "image/jpeg": ".jpg",
}
RESUME_EXTS = {".pdf", ".docx"}
CERTIFICATE_EXTS = {".pdf", ".png", ".jpg"}


PDF_ACTIVE = re.compile(rb"/(JavaScript|Launch|EmbeddedFile|OpenAction|RichMedia)\b")


def reject_active_content(ext: str, data: bytes) -> None:
    """Best-effort scan: refuse PDFs that run code or embed files, and Word files with macros or zip bombs.

    Names are at least 6 letters so random bytes inside compressed streams do not trigger false positives.
    Scripts hidden in compressed object streams are not detected; this complements, not replaces, virus scanning."""
    if ext == ".pdf":
        if PDF_ACTIVE.search(data):
            raise HTTPException(422, "PDF contains scripts or embedded files; export a plain PDF and retry")
    elif ext == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = {n.lower() for n in z.namelist()}
                if "word/document.xml" not in names or "[content_types].xml" not in names:
                    raise HTTPException(422, "File is not a valid Word document")
                if any(n.endswith("vbaproject.bin") or n.startswith("word/activex") for n in names):
                    raise HTTPException(422, "Word document contains macros")
                if sum(i.file_size for i in z.infolist()) > settings.max_zip_uncompressed_bytes:
                    raise HTTPException(422, "Word document expands to an unsafe size")
        except zipfile.BadZipFile:
            raise HTTPException(422, "File is not a valid Word document")


async def save_document(file: UploadFile, folder_name: str, allowed: set[str]) -> str:
    """Validate type, size and magic bytes of a private student document. Returns relative path."""
    ext = DOC_CONTENT_TYPES.get(file.content_type or "")
    if ext is None or ext not in allowed:
        names = ", ".join(sorted(e.lstrip(".").upper() for e in allowed))
        raise HTTPException(422, f"File must be one of: {names}")
    data = await file.read(settings.max_document_bytes + 1)
    if not data:
        raise HTTPException(422, "File is empty")
    if len(data) > settings.max_document_bytes:
        raise HTTPException(413, f"File must be {settings.max_document_bytes // (1024 * 1024)} MB or smaller")
    if not data.startswith(DOC_MAGIC[ext]):
        raise HTTPException(422, "File content does not match its type")
    reject_active_content(ext, data)
    folder = Path(settings.upload_dir) / folder_name
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"
    (folder / name).write_bytes(data)
    return f"{folder_name}/{name}"


def safe_filename(name: str | None, fallback: str = "file") -> str:
    """A download name with no path parts, quotes, control characters or leading dots, at most 120 chars."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = re.sub(r"[^\w.\- ()]", "_", base, flags=re.ASCII).strip(" .")
    return base[-120:] or fallback


def private_file(relative_path: str, download_name: str) -> FileResponse:
    """Stream a stored upload to an already-authorised caller: always an attachment, never cached or sniffed."""
    root = Path(settings.upload_dir).resolve()
    path = (root / relative_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        log.error("stored file missing or outside upload dir: %s", relative_path)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    return FileResponse(path, filename=safe_filename(download_name), content_disposition_type="attachment",
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


def delete_file(relative_path: str | None) -> None:
    if relative_path:
        (Path(settings.upload_dir) / relative_path).unlink(missing_ok=True)


def record_event(db, application, from_status, to_status, actor: str, note: str | None = None) -> None:
    """Append a transition to the application's timeline (`from_status` is None for the first entry)."""
    from app.models import ApplicationEvent

    db.add(ApplicationEvent(application_id=application.id, from_status=from_status, to_status=to_status,
                            actor=actor, note=note))
