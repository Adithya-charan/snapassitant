"""Document parsing -> plain text/markdown. Rejects unsupported or empty input."""
from __future__ import annotations

import html
import io
import re
from pathlib import Path


class ParseError(ValueError):
    pass


def parse_bytes(name: str, data: bytes) -> str:
    ext = Path(name).suffix.lower()
    if ext in {".md", ".markdown", ".txt"}:
        text = data.decode("utf-8", errors="replace")
    elif ext == ".pdf":
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(data))
            text = "\n\n".join((pg.extract_text() or "") for pg in reader.pages)
        except Exception as e:  # noqa: BLE001 - malformed PDFs raise many types
            raise ParseError(f"Could not read PDF: {e}") from e
    elif ext in {".html", ".htm"}:
        raw = data.decode("utf-8", errors="replace")
        raw = re.sub(r"(?is)<(script|style|nav|footer)\b.*?</\1>", " ", raw)
        raw = re.sub(r"(?i)<h([1-3])[^>]*>(.*?)</h\1>", lambda m: "\n" + "#" * int(m.group(1)) + " " + m.group(2) + "\n", raw)
        raw = re.sub(r"(?i)</(p|div|li|br)>", "\n", raw)
        text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    elif ext == ".docx":
        import docx
        try:
            d = docx.Document(io.BytesIO(data))
        except Exception as e:  # noqa: BLE001
            raise ParseError(f"Could not read DOCX: {e}") from e
        lines = []
        for para in d.paragraphs:
            st = (para.style.name or "") if para.style else ""
            lines.append(("#" * int(st[-1]) + " " if st.startswith("Heading ") and st[-1].isdigit() else "") + para.text)
        text = "\n".join(lines)
    else:
        raise ParseError(f"Unsupported file type: {ext or 'unknown'}")
    text = clean(text)
    if len(text) < 20:
        raise ParseError("No extractable text (scanned PDFs are not supported; OCR is not enabled).")
    return text


def clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
