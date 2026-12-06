"""Phase 8: private file handling for resumes, certificates, offer letters and logos."""
import io
import zipfile
from pathlib import Path

import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import OfferLetter, Student
from app.services import safe_filename
from tests.conftest import PDF, PNG, make_docx, register_recruiter
from tests.helpers import A, R, S, STUDENT2, admin, make_recruiter, make_student, pipeline, student_id

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
OFFER = b"%PDF-1.7\n" + b"offer letter " * 20


def _upload(client, h, content, ctype="application/pdf", name="cv.pdf"):
    return client.post(f"{S}/resume", files={"file": (name, content, ctype)}, headers=h)


def _issue_offer(client, ctx, content=OFFER):
    return client.post(f"{R}/applications/{ctx['app']}/offer", headers=ctx["rec"], data={"package": "9 LPA"},
                       files={"file": ("offer.pdf", content, "application/pdf")})


# ---------- downloads are protected and safe to open ----------

def test_downloads_are_attachments_never_cached_or_sniffed(client):
    ctx = pipeline(client)
    assert _issue_offer(client, ctx).status_code == 200
    sid = student_id()
    cert = client.post(f"{S}/certificates", data={"title": "AWS"}, files={"file": ("a.png", PNG, "image/png")},
                       headers=ctx["stu"]).json()["certificates"][0]
    urls = [(ctx["stu"], f"{S}/resume"), (ctx["stu"], f"{S}/certificates/{cert['id']}"),
            (ctx["stu"], f"{S}/offers/{ctx['app']}/file"), (ctx["rec"], f"{R}/applications/{ctx['app']}/resume"),
            (ctx["rec"], f"{R}/applications/{ctx['app']}/offer/file"), (admin(client), f"{A}/students/{sid}/resume")]
    for headers, url in urls:
        res = client.get(url, headers=headers)
        assert res.status_code == 200, url
        assert res.headers["content-disposition"].startswith("attachment;"), url
        assert res.headers["cache-control"] == "private, no-store", url
        assert res.headers["x-content-type-options"] == "nosniff", url


def test_no_file_is_reachable_without_a_login(client):
    ctx = pipeline(client)
    _issue_offer(client, ctx)
    for url in (f"{S}/resume", f"{S}/offers/{ctx['app']}/file", f"{R}/applications/{ctx['app']}/resume",
                f"{R}/applications/{ctx['app']}/offer/file", f"{A}/students/1/resume"):
        assert client.get(url).status_code == 401


def test_uploads_folder_is_not_served_except_logos(client):
    make_student(client)
    on_disk = next((Path(settings.upload_dir) / "resumes").iterdir()).name
    for url in (f"/media/resumes/{on_disk}", f"/media/{on_disk}", f"/uploads/resumes/{on_disk}",
                f"/media/logos/../resumes/{on_disk}", f"/media/logos/%2e%2e/resumes/{on_disk}",
                "/media/logos/..%2f..%2f.env"):
        assert client.get(url).status_code in (400, 404), url


def test_logo_is_publicly_served_with_nosniff(client):
    register_recruiter(client)
    with SessionLocal() as db:
        from app.models import Recruiter
        logo = db.query(Recruiter).one().logo_path
    res = client.get(f"/media/{logo}")
    assert res.status_code == 200 and res.content.startswith(b"\x89PNG")
    assert res.headers["x-content-type-options"] == "nosniff"


def test_only_the_right_parties_can_open_an_offer_letter(client):
    ctx = pipeline(client)
    assert _issue_offer(client, ctx).status_code == 200
    assert client.get(f"{S}/offers/{ctx['app']}/file", headers=ctx["stu"]).content == OFFER
    outsider = make_student(client, **STUDENT2)
    other_rec = make_recruiter(client, email="hr@globex.com", company_name="Globex")
    assert client.get(f"{S}/offers/{ctx['app']}/file", headers=outsider).status_code == 404
    assert client.get(f"{R}/applications/{ctx['app']}/offer/file", headers=other_rec).status_code == 404
    assert client.get(f"{R}/applications/{ctx['app']}/resume", headers=other_rec).status_code == 404


def test_offer_letter_must_be_a_real_pdf_and_only_for_selected_candidates(client):
    ctx = pipeline(client)
    assert _issue_offer(client, ctx, b"MZ\x90\x00 not a pdf").status_code == 422
    assert client.post(f"{R}/applications/{ctx['app']}/offer", headers=ctx["rec"], data={"package": "9 LPA"},
                       files={"file": ("offer.docx", make_docx(), DOCX_TYPE)}).status_code == 422
    assert _issue_offer(client, ctx, b"%PDF-1.4 /OpenAction << /S /JavaScript >>").status_code == 422
    with SessionLocal() as db:
        assert db.query(OfferLetter).count() == 0  # nothing stored for rejected files


def test_replacing_a_file_removes_the_old_one_from_disk(client):
    h = make_student(client)
    folder = Path(settings.upload_dir) / "resumes"
    before = {p.name for p in folder.iterdir()}
    assert _upload(client, h, PDF + b"v2").status_code == 200
    after = {p.name for p in folder.iterdir()}
    assert len(after) == 1 and after != before


def test_missing_file_on_disk_is_a_404_not_a_crash(client):
    h = make_student(client)
    for p in (Path(settings.upload_dir) / "resumes").iterdir():
        p.unlink()
    assert client.get(f"{S}/resume", headers=h).status_code == 404


def test_stored_path_escaping_the_upload_folder_is_refused(client):
    h = make_student(client)
    with SessionLocal() as db:
        db.query(Student).one().resume_path = "../../../../etc/hosts"
        db.commit()
    assert client.get(f"{S}/resume", headers=h).status_code == 404


# ---------- upload validation ----------

@pytest.mark.parametrize("content,ctype,name,expected", [
    (PDF, "application/pdf", "cv.pdf", 200),
    (PDF, "application/pdf", "../../etc/passwd", 200),            # name is never used for the stored path
    (b"%PDF-1.4 /JavaScript (app.alert(1))", "application/pdf", "cv.pdf", 422),
    (b"%PDF-1.4 /Launch /Win << /F (cmd.exe) >>", "application/pdf", "cv.pdf", 422),
    (b"%PDF-1.4 /EmbeddedFile", "application/pdf", "cv.pdf", 422),
    (b"%PDF-1.4 /OpenAction 5 0 R", "application/pdf", "cv.pdf", 422),
    (b"MZ\x90\x00" + b"0" * 64, "application/pdf", "cv.pdf", 422),    # executable renamed to .pdf
    (b"<html><script>alert(1)</script>", "application/pdf", "cv.pdf", 422),
    (PDF, "text/html", "cv.pdf", 422),                              # declared type decides, must be allowed
    (PDF, "application/x-msdownload", "cv.exe", 422),
    (PNG, "image/png", "cv.png", 422),                              # images are not resumes
    (b"", "application/pdf", "cv.pdf", 422),
])
def test_resume_upload_validation(client, content, ctype, name, expected):
    assert _upload(client, make_student(client, resume=False), content, ctype, name).status_code == expected


def test_docx_must_be_a_real_macro_free_word_file(client):
    h = make_student(client, resume=False)
    assert _upload(client, h, make_docx(), DOCX_TYPE, "cv.docx").status_code == 200
    macro = make_docx({"word/vbaProject.bin": b"\x00macro"})
    assert _upload(client, h, macro, DOCX_TYPE, "cv.docx").status_code == 422
    activex = make_docx({"word/activeX/activeX1.xml": b"<ax/>"})
    assert _upload(client, h, activex, DOCX_TYPE, "cv.docx").status_code == 422
    plain_zip = io.BytesIO()
    with zipfile.ZipFile(plain_zip, "w") as z:
        z.writestr("hello.txt", "hi")
    assert _upload(client, h, plain_zip.getvalue(), DOCX_TYPE, "cv.docx").status_code == 422
    assert _upload(client, h, b"PK\x03\x04 truncated", DOCX_TYPE, "cv.docx").status_code == 422


def test_zip_bomb_is_rejected(client, monkeypatch):
    monkeypatch.setattr(settings, "max_zip_uncompressed_bytes", 10_000)
    bomb = make_docx({"word/media/big.bin": b"0" * 2_000_000})  # compresses to a few KB
    assert len(bomb) < settings.max_document_bytes
    assert _upload(client, make_student(client, resume=False), bomb, DOCX_TYPE, "cv.docx").status_code == 422


def test_upload_size_limit_boundary(client):
    h = make_student(client, resume=False)
    limit = settings.max_document_bytes
    assert _upload(client, h, PDF + b"0" * (limit - len(PDF))).status_code == 200
    assert _upload(client, h, PDF + b"0" * (limit - len(PDF) + 1)).status_code == 413


def test_certificate_title_and_file_name_cannot_inject_headers(client):
    h = make_student(client)
    evil = 'a"; filename*=UTF-8\'\'x.exe\r\nSet-Cookie: pwn=1.png'
    cert = client.post(f"{S}/certificates", data={"title": "AWS"}, files={"file": (evil, PNG, "image/png")},
                       headers=h).json()["certificates"][0]
    res = client.get(f"{S}/certificates/{cert['id']}", headers=h)
    assert res.status_code == 200 and "set-cookie" not in res.headers
    assert "\r" not in res.headers["content-disposition"] and "\n" not in res.headers["content-disposition"]
    assert "/" not in cert["original_name"] and "\\" not in cert["original_name"]


@pytest.mark.parametrize("raw,clean", [
    ("../../etc/passwd", "passwd"), ("C:\\Users\\x\\cv.pdf", "cv.pdf"), ("..", "file"), ("", "file"), (None, "file"),
    ("résumé.pdf", "r_sum_.pdf"), ("cv\r\nX: y.pdf", "cv__X_ y.pdf"), ("   .hidden", "hidden"),
])
def test_safe_filename(raw, clean):
    assert safe_filename(raw) == clean


def test_logo_validation(client):
    ok = register_recruiter(client)
    assert ok.status_code == 201
    html = register_recruiter(client, email="b@x.com", logo=b"<svg onload=alert(1)>", ctype="image/svg+xml")
    assert html.status_code == 422
    fake_webp = register_recruiter(client, email="c@x.com", logo=b"RIFF\x00\x00\x00\x00JUNK" + b"0" * 20,
                                   ctype="image/webp")
    assert fake_webp.status_code == 422
    real_webp = register_recruiter(client, email="d@x.com", logo=b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"0" * 20,
                                   ctype="image/webp")
    assert real_webp.status_code == 201
