"""Document text extraction (lot 04 — point 2).

Best-effort, dependency-light extraction so the agent can read uploaded
files and cite them as sources:
  - .csv / .txt        -> decoded text
  - .pdf               -> pypdf page text
  - .docx              -> word/document.xml text (zip + tag strip)
  - .xlsx / .xlsm      -> xl/sharedStrings.xml text (zip + tag strip)

Extraction failures never break the upload — the file is still stored and
the agent gets an empty excerpt (reported honestly in the tool result).
"""

import io
import re
import zipfile

MAX_CHARS = 100_000
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t]+")

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".xlsm", ".csv", ".txt"}


def _xml_text(xml: str) -> str:
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", xml)).strip()


def _zip_member_text(data: bytes, member: str) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return z.read(member).decode("utf-8", errors="replace")
    except (KeyError, zipfile.BadZipFile):
        return ""


def extract_text(filename: str, data: bytes) -> str:
    """Return extracted plain text (capped). Never raises."""
    try:
        ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext in (".csv", ".txt"):
            text = data.decode("utf-8", errors="replace")
        elif ext == ".pdf":
            try:
                from pypdf import PdfReader  # lazy import

                reader = PdfReader(io.BytesIO(data))
                text = "\n".join(
                    (page.extract_text() or "") for page in reader.pages
                )
            except Exception:
                text = ""
        elif ext == ".docx":
            text = _xml_text(_zip_member_text(data, "word/document.xml"))
        elif ext in (".xlsx", ".xlsm"):
            parts = []
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    names = [n for n in z.namelist() if n.endswith(".xml")]
                    # shared strings first (human-readable cell text)
                    for n in sorted(names):
                        if "sharedStrings" in n:
                            parts.append(_xml_text(z.read(n).decode("utf-8", errors="replace")))
            except zipfile.BadZipFile:
                pass
            text = "\n".join(parts)
        else:
            text = ""
        return text[:MAX_CHARS]
    except Exception:
        return ""
