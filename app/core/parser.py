"""Document text loading, page-aware extraction, and clause segmentation."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def _try_ocr_pdf(path: Path) -> list[dict[str, Any]]:
    """Optional OCR fallback for scanned PDFs when pytesseract and pdf2image are installed."""
    try:
        import pytesseract  # type: ignore
        from pdf2image import convert_from_path  # type: ignore

        images = convert_from_path(str(path))
        return [
            {"page": idx, "text": pytesseract.image_to_string(img) or ""}
            for idx, img in enumerate(images, start=1)
        ]
    except Exception:
        return []


def load_contract_pages(path: str) -> list[dict[str, Any]]:
    """Extract text per page from TXT, DOCX, or text-layer PDF files.

    Returns a list of ``{"page": int, "text": str}`` dicts.
    """
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".txt":
        return [{"page": 1, "text": p.read_text(encoding="utf-8", errors="ignore")}]
    if ext == ".docx":
        from docx import Document

        text = "\n".join(par.text for par in Document(str(p)).paragraphs)
        return [{"page": 1, "text": text}]
    if ext == ".pdf":
        try:
            import fitz

            doc = fitz.open(str(p))
            return [
                {"page": idx, "text": page.get_text("text", sort=True)}
                for idx, page in enumerate(doc, start=1)
            ]
        except Exception:
            from pypdf import PdfReader

            reader = PdfReader(str(p))
            pages = [
                {"page": idx, "text": page.extract_text() or ""}
                for idx, page in enumerate(reader.pages, start=1)
            ]
            if not any(pg["text"].strip() for pg in pages):
                ocr_pages = _try_ocr_pdf(p)
                if ocr_pages:
                    return ocr_pages
            return pages
    raise ValueError(f"Unsupported file type: {ext}")


def load_contract(path: str) -> str:
    """Backward-compatible single-string loader."""
    return "\n".join(page["text"] for page in load_contract_pages(path))


# Matches:
#   "4. NON-COMPETE" / "4. Non-Compete" / "Clause 4 - Non-Compete" / "Article 4: Non-Compete"
HEAD_RE = re.compile(
    r"(?m)^[ \t]*(?:(?:Clause|Article|Section)\s+)?(\d{1,2})[.):\-]?[ \t]+([A-Z][A-Za-z0-9 ,&/'\-]{2,80})[ \t]*$"
)


def normalise(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"[ \t]+\n", "\n", text)


def segment_clauses(text: str, pages: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Segment contract text into preamble and numbered clauses with optional page ranges."""
    text = normalise(text)
    heads = []
    expected = 1
    for m in HEAD_RE.finditer(text):
        num = int(m.group(1))
        if num == expected:
            heads.append(m)
            expected += 1

    # Build character-offset -> page map when page list is supplied.
    page_spans: list[tuple[int, int, int]] = []
    if pages:
        offset = 0
        for p in pages:
            norm_p = normalise(p.get("text", ""))
            start = offset
            end = start + len(norm_p)
            page_spans.append((start, end, int(p.get("page", 1))))
            offset = end + 1  # +1 for '\n' joiner

    def _page_range(start_pos: int, end_pos: int) -> tuple[int | None, int | None]:
        if not page_spans:
            return None, None
        matched = [pg for s, e, pg in page_spans if e >= start_pos and s <= end_pos]
        if not matched:
            return None, None
        return min(matched), max(matched)

    if not heads:
        p_start, p_end = _page_range(0, len(text))
        return {
            "preamble": text.strip(),
            "clauses": [
                {
                    "id": "C1",
                    "number": "1",
                    "heading": "Full text",
                    "text": text.strip(),
                    "page_start": p_start,
                    "page_end": p_end,
                }
            ],
        }

    preamble = text[: heads[0].start()].strip()
    clauses = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        p_start, p_end = _page_range(m.start(), end)
        clauses.append(
            {
                "id": f"C{m.group(1)}",
                "number": m.group(1),
                "heading": m.group(2).strip().title(),
                "text": text[m.start() : end].strip(),
                "page_start": p_start,
                "page_end": p_end,
            }
        )
    return {"preamble": preamble, "clauses": clauses}
