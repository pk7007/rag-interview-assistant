"""Local text extraction for verified CVs. The caller must mask text before model use.

The parsing process has a deadline and a memory ceiling. It receives bytes via stdin
and writes only bounded text. This limits resource use, but is not a malware sandbox.
No OCR, embedded attachments, external references or macros are processed.
"""

import io
import logging
import subprocess
import sys
import zipfile
from contextlib import closing
from threading import BoundedSemaphore

MAX_CHARS = 16_000
MAX_PAGES = 8
MAX_XML = 2 * 1024 * 1024
MEMORY = 256 * 1024 * 1024
_slots = BoundedSemaphore(2)
log = logging.getLogger(__name__)


class ExtractionTimeout(Exception):
    """The parser hit its time limit before it could return a result."""


def extract_cv(data: bytes, kind: str, *, report_timeout: bool = False) -> str:
    """Return local plain text, or an empty string for unsupported or unreadable files."""
    from app.cv import MAX_CV_BYTES

    if not data or len(data) > MAX_CV_BYTES or kind not in ("pdf", "docx"):
        return ""
    if not data.startswith(b"%PDF-" if kind == "pdf" else b"PK\x03\x04"):
        return ""
    try:
        with _slots:
            result = subprocess.run(
                [sys.executable, "-I", __file__, kind],
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=4,
                check=True,
            )
        return result.stdout.decode("utf-8")[:MAX_CHARS].strip()
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        # Type and exit code only, never file content: a timeout or a broken install should
        # not look like a batch of corrupt CVs.
        code = getattr(exc, "returncode", None)
        log.warning("CV text extraction failed: %s (exit %s)", type(exc).__name__, code)
        if report_timeout and isinstance(exc, subprocess.TimeoutExpired):
            raise ExtractionTimeout from None
        return ""


def _limit_memory() -> object:
    if sys.platform == "win32":
        import win32api
        import win32job

        job = win32job.CreateJobObject(None, "")
        info = win32job.JobObjectExtendedLimitInformation
        limits = win32job.QueryInformationJobObject(job, info)
        limits["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
        limits["ProcessMemoryLimit"] = MEMORY
        win32job.SetInformationJobObject(job, info, limits)
        win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
        return job
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    return None


def _pdf(data: bytes) -> str:
    import pypdfium2 as pdf

    pages = []
    remaining = MAX_CHARS
    with pdf.PdfDocument(data) as document:
        for index in range(min(len(document), MAX_PAGES)):
            with closing(document[index]) as page, closing(page.get_textpage()) as text:
                count = min(text.count_chars(), remaining)
                if count > 0:
                    pages.append(text.get_text_range(0, count))
                    remaining -= count
                    if remaining <= 0:
                        break
    return "\n".join(pages)


def _docx(data: bytes) -> str:
    from defusedxml.ElementTree import fromstring

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        item = archive.getinfo("word/document.xml")
        if item.file_size > MAX_XML or item.compress_type not in (
            zipfile.ZIP_STORED,
            zipfile.ZIP_DEFLATED,
        ):
            return ""
        root = fromstring(archive.read(item), forbid_dtd=True)
    for ns in (
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}",
        "{http://purl.oclc.org/ooxml/wordprocessingml/main}",
    ):
        if root.tag == ns + "document":
            parts = []
            for node in root.iter():
                if node.tag == ns + "t":
                    parts.append(node.text or "")
                elif node.tag in (ns + "p", ns + "br", ns + "cr"):
                    parts.append("\n")
                elif node.tag == ns + "tab":
                    parts.append(" ")
            return "".join(parts)
    return ""


if __name__ == "__main__":
    _job = _limit_memory()
    raw = sys.stdin.buffer.read()
    content = _pdf(raw) if sys.argv[1] == "pdf" else _docx(raw)
    lines = (" ".join(line.split()) for line in content.replace("\0", " ").splitlines())
    sys.stdout.buffer.write("\n".join(line for line in lines if line)[:MAX_CHARS].encode("utf-8"))
