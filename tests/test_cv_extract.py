"""Tests exercise the real restricted child process with synthetic documents."""

import io
import subprocess
import zipfile

import pytest

from app.cv import MAX_CV_BYTES
from app.cv_extract import MAX_CHARS, MAX_XML, extract_cv


def _docx(body: str, prefix: str = "") -> bytes:
    document = (
        prefix
        + '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        + "<w:body>"
        + body
        + "</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document)
        archive.writestr("word/comments.xml", "This note is private.")
    return buffer.getvalue()


def _pdf() -> bytes:
    content = b"BT /F1 12 Tf 20 100 Td (Python and SQL) Tj ET"
    items = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
    ]
    data = b"%PDF-1.4\n"
    offsets = []
    for number, item in enumerate(items, 1):
        offsets.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (number, item)
    xref = len(data)
    data += b"xref\n0 6\n0000000000 65535 f \n"
    for offset in offsets:
        data += b"%010d 00000 n \n" % offset
    return data + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % xref


def test_pdf() -> None:
    assert extract_cv(_pdf(), "pdf") == "Python and SQL"


def test_docx_paragraphs_and_runs() -> None:
    doc = _docx(
        "<w:p><w:r><w:t>Py</w:t></w:r><w:r><w:t>thon</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>SQL</w:t><w:tab/><w:t>résumé</w:t></w:r></w:p>"
    )
    assert extract_cv(doc, "docx") == "Python\nSQL résumé"


def test_docx_bounds_and_dtd() -> None:
    doc = _docx("<w:t>" + "A" * (MAX_CHARS + 1) + "</w:t>")
    assert extract_cv(doc, "docx") == "A" * MAX_CHARS
    huge = _docx("<w:t>" + "B" * MAX_XML + "</w:t>")
    assert extract_cv(huge, "docx") == ""
    assert extract_cv(_docx("<w:t>test</w:t>", "<!DOCTYPE document>"), "docx") == ""


def test_unsupported_and_corrupt() -> None:
    assert extract_cv(b"%PDF-incomplete", "pdf") == ""
    assert extract_cv(b"PK\x03\x04broken", "docx") == ""
    assert extract_cv(b"%PDF-" + b"A" * MAX_CV_BYTES, "pdf") == ""
    assert extract_cv(_pdf(), "txt") == ""
    assert extract_cv(_pdf(), "docx") == ""


def test_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("parser", 4)

    monkeypatch.setattr(subprocess, "run", timeout)
    assert extract_cv(_pdf(), "pdf") == ""
