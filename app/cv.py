"""The candidate's CV upload: check it, store it, find it again. Panel-only.

A CV is a file full of personal data, so it is handled narrowly:
- only PDF or Word (.docx), up to MAX_CV_BYTES, decided by the file's CONTENT (its first
  bytes), not only by its name, and the name's extension must agree;
- it is stored under the session id, never under the name the browser sent;
- upload does not parse the document. Panel discovery can extract local text separately
  with app.cv_extract. Treat all extracted content as untrusted personal data.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from app.errors import CvNotFoundError, CvTooLargeError, CvTypeError

MAX_CV_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_FILENAME = 100
MEDIA_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_SESSION_ID = re.compile(r"[0-9a-f]{32}")  # uuid4().hex, as InterviewSession makes them
_UNSAFE = re.compile(r'[\x00-\x1f\x7f<>:"|?*]')


@dataclass(frozen=True)
class CvFile:
    data: bytes
    kind: str  # "pdf" or "docx"
    filename: str  # cleaned, for display only; never used as a path
    sha256: str

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def media_type(self) -> str:
        return MEDIA_TYPES[self.kind]


def sniff(data: bytes) -> str | None:
    """ "pdf" or "docx" from the file's content, else None.

    A .docx is a zip file containing word/document.xml. Listing a zip's names reads only its
    directory; nothing is decompressed, so a "zip bomb" cannot blow up here.
    """
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                return "docx" if "word/document.xml" in z.namelist() else None
        except zipfile.BadZipFile:
            return None
    return None


def clean_filename(raw: str | None, kind: str) -> str:
    """A safe display name: no folders, no control or reserved characters, at most 100 chars."""
    name = PureWindowsPath(PurePosixPath(raw or "").name).name  # drop "a/b/" and "a\\b\\"
    name = _UNSAFE.sub("", name).strip(" .")
    if not name:
        return f"cv.{kind}"
    if len(name) > MAX_FILENAME:
        name = name[: MAX_FILENAME - len(kind) - 1] + "." + kind
    return name


def check_cv(data: bytes, filename: str | None) -> CvFile:
    """Raise CvTooLargeError / CvTypeError, or return the checked file."""
    if len(data) > MAX_CV_BYTES:
        raise CvTooLargeError(f"the CV must be {MAX_CV_BYTES // (1024 * 1024)} MB or smaller")
    kind = sniff(data)
    ext = PurePosixPath((filename or "").lower()).suffix.lstrip(".")
    if kind is None or ext != kind:
        raise CvTypeError("the CV must be a PDF or a Word (.docx) file")
    return CvFile(
        data=data,
        kind=kind,
        filename=clean_filename(filename, kind),
        sha256=hashlib.sha256(data).hexdigest(),
    )


def cv_path(cv_dir: Path, session_id: str, kind: str) -> Path:
    """Where a session's CV lives. The session id is checked, so no path can escape cv_dir."""
    # fullmatch, not match: "$" would also accept a trailing newline
    if not _SESSION_ID.fullmatch(session_id) or kind not in MEDIA_TYPES:
        raise CvNotFoundError("no CV for this session")
    return cv_dir / f"{session_id}.{kind}"


def save_cv(cv_dir: Path, session_id: str, cv: CvFile) -> Path:
    """Write the CV; "xb" refuses to overwrite an existing file."""
    cv_dir.mkdir(parents=True, exist_ok=True)
    path = cv_path(cv_dir, session_id, cv.kind)
    with path.open("xb") as f:  # "xb": fails if the file exists, so nothing is overwritten
        try:
            f.write(cv.data)
        except BaseException:  # e.g. disk full: do not leave half a file behind
            f.close()
            path.unlink(missing_ok=True)
            raise
    return path
