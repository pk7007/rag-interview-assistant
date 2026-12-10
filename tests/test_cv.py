"""CV checks: content sniffing, filename cleaning, safe storage paths. Dummy bytes only."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from app.cv import MAX_CV_BYTES, check_cv, clean_filename, cv_path, save_cv, sniff
from app.errors import CvNotFoundError, CvTooLargeError, CvTypeError

PDF = b"%PDF-1.4\n% dummy\n%%EOF\n"
SID = "a" * 32


def _zip(names: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name in names:
            z.writestr(name, "dummy")
    return buf.getvalue()


def test_sniff_by_content() -> None:
    assert sniff(PDF) == "pdf"
    assert sniff(_zip(["word/document.xml"])) == "docx"
    assert sniff(_zip(["xl/workbook.xml"])) is None  # a zip, but not a Word file
    assert sniff(b"PK\x03\x04broken") is None
    assert sniff(b"hello") is None
    assert sniff(b"") is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("My CV.pdf", "My CV.pdf"),
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\Users\\x\\cv.pdf", "cv.pdf"),
        ('a<b>:"|?*.pdf', "ab.pdf"),
        ("bad\x00name\n.pdf", "badname.pdf"),
        ("", "cv.pdf"),
        (None, "cv.pdf"),
        ("...", "cv.pdf"),
    ],
)
def test_clean_filename(raw: str | None, expected: str) -> None:
    assert clean_filename(raw, "pdf") == expected


def test_clean_filename_caps_length_and_keeps_extension() -> None:
    name = clean_filename("x" * 300 + ".pdf", "pdf")
    assert len(name) == 100 and name.endswith(".pdf")


def test_check_cv_accepts_matching_files() -> None:
    cv = check_cv(PDF, "cv.PDF")
    assert (cv.kind, cv.size, cv.media_type) == ("pdf", len(PDF), "application/pdf")
    assert len(cv.sha256) == 64
    assert check_cv(_zip(["word/document.xml"]), "cv.docx").kind == "docx"


def test_check_cv_size_limit() -> None:
    assert check_cv(PDF + b"x" * (MAX_CV_BYTES - len(PDF)), "cv.pdf").size == MAX_CV_BYTES
    with pytest.raises(CvTooLargeError):
        check_cv(PDF + b"x" * (MAX_CV_BYTES - len(PDF) + 1), "cv.pdf")


@pytest.mark.parametrize(
    ("data", "name"),
    [
        (b"plain text", "cv.pdf"),  # renamed text file
        (PDF, "cv.docx"),  # extension disagrees with content
        (PDF, "cv"),  # no extension
        (PDF, None),
        (_zip(["word/document.xml"]), "cv.zip"),
    ],
)
def test_check_cv_type(data: bytes, name: str | None) -> None:
    with pytest.raises(CvTypeError):
        check_cv(data, name)


@pytest.mark.parametrize("sid", ["../x", "A" * 32, "a" * 31, "a" * 32 + "\n", ""])
def test_cv_path_rejects_bad_session_ids(tmp_path: Path, sid: str) -> None:
    with pytest.raises(CvNotFoundError):
        cv_path(tmp_path, sid, "pdf")


def test_cv_path_rejects_unknown_kind(tmp_path: Path) -> None:
    with pytest.raises(CvNotFoundError):
        cv_path(tmp_path, SID, "exe")


def test_save_cv_writes_under_session_id_and_never_overwrites(tmp_path: Path) -> None:
    cv = check_cv(PDF, "../../evil.pdf")
    path = save_cv(tmp_path / "cvs", SID, cv)
    assert path == tmp_path / "cvs" / f"{SID}.pdf"
    assert path.read_bytes() == PDF
    with pytest.raises(FileExistsError):
        save_cv(tmp_path / "cvs", SID, cv)
