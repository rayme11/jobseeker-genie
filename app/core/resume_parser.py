"""
app/core/resume_parser.py — Parse resumes from PDF, DOCX, and TXT files.

Returns a dict with:
    raw_text  : full extracted text
    summary   : AI-generated summary (requires OpenAI key)
    skills    : list of detected skill keywords
"""

import logging
import os
from typing import Any

logger = logging.getLogger(__name__)


def parse_resume(file_path: str) -> dict[str, Any]:
    """Parse a resume file and return structured data.

    Args:
        file_path: Absolute path to the uploaded file.

    Returns:
        Dictionary containing raw_text, summary, and skills.
    """
    ext = os.path.splitext(file_path)[1].lower()

    if ext == ".pdf":
        raw_text = _parse_pdf(file_path)
    elif ext in (".docx", ".doc"):
        raw_text = _parse_docx(file_path)
    elif ext == ".txt":
        raw_text = _parse_txt(file_path)
    else:
        raise ValueError(f"Unsupported file type: {ext}")

    result: dict[str, Any] = {"raw_text": raw_text}

    # Attempt AI enrichment (non-blocking — silently skip if key is missing)
    try:
        from app.ai.openai_client import enrich_resume
        enriched = enrich_resume(raw_text)
        result.update(enriched)
    except Exception as exc:
        logger.warning("AI enrichment skipped: %s", exc)
        result.setdefault("summary", "")
        result.setdefault("skills", _extract_skills_heuristic(raw_text))

    return result


# ── Private helpers ───────────────────────────────────────────────────────────

def _parse_pdf(path: str) -> str:
    import pdfplumber

    pages: list[str] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if text:
                pages.append(text)
    logger.debug("PDF parsed — %d page(s)", len(pages))
    return "\n".join(pages)


def _parse_docx(path: str) -> str:
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(path)
    chunks: list[str] = []

    # ── 1. Body paragraphs (main text flow) ──────────────────────────────────
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            chunks.append(text)

    # ── 2. Tables (experience / skills grids are very commonly in tables) ────
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                # Each cell can itself contain paragraphs
                for para in cell.paragraphs:
                    text = para.text.strip()
                    if text and text not in chunks:
                        chunks.append(text)

    # ── 3. Text boxes (floating content frames stored as drawing elements) ────
    # python-docx doesn't expose these directly; parse the raw XML instead.
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    for txbx in doc.element.iter(qn("w:txbxContent")):
        for para_el in txbx.iter(qn("w:p")):
            text = "".join(
                r.text for r in para_el.iter(qn("w:t")) if r.text
            ).strip()
            if text and text not in chunks:
                chunks.append(text)

    # ── 4. Headers and footers ────────────────────────────────────────────────
    for section in doc.sections:
        for hf in (section.header, section.footer):
            if hf is not None:
                for para in hf.paragraphs:
                    text = para.text.strip()
                    if text and text not in chunks:
                        chunks.append(text)

    logger.debug(
        "DOCX parsed — %d paragraph(s) + tables + text boxes + headers",
        len(chunks),
    )
    return "\n".join(chunks)


def _parse_txt(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    logger.debug("TXT parsed — %d characters", len(text))
    return text


# A very lightweight skill extractor used as a fallback when OpenAI is unavailable.
_COMMON_SKILLS = [
    "python", "java", "javascript", "typescript", "go", "rust", "c++", "c#",
    "react", "vue", "angular", "node.js", "django", "flask", "fastapi",
    "sql", "postgresql", "mysql", "mongodb", "redis", "elasticsearch",
    "aws", "gcp", "azure", "docker", "kubernetes", "terraform",
    "machine learning", "deep learning", "pytorch", "tensorflow", "scikit-learn",
    "data analysis", "pandas", "numpy", "spark", "kafka",
    "git", "ci/cd", "devops", "agile", "scrum",
    "rest", "graphql", "grpc", "microservices",
]


def _extract_skills_heuristic(text: str) -> list[str]:
    """Return skill keywords found in the resume text (case-insensitive)."""
    lower = text.lower()
    return [skill for skill in _COMMON_SKILLS if skill in lower]
