"""
app/ai/cover_letter.py — Template-based, AI-generated cover letter engine.

Flow:
  1. Load a named template from app/templates/cover_letters/
  2. Extract key sentences / achievements from the parsed resume
  3. Call OpenAI to compose a fully personalised letter that follows the
     template's tone, structure, and section instructions
  4. Return the final letter text plus metadata (template used, word count, etc.)

Templates available:  professional | technical | creative | executive
"""

import logging
import os
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ── Template registry ─────────────────────────────────────────────────────────

_TEMPLATE_DIR = Path(__file__).parent.parent / "templates" / "cover_letters"

TEMPLATES: dict[str, dict[str, str]] = {
    "professional": {
        "name": "Professional",
        "description": "Formal, polished, business-standard. Best for corporate, finance, consulting, healthcare.",
        "file": "professional.txt",
        "icon": "💼",
    },
    "technical": {
        "name": "Technical",
        "description": "Precise, skills-forward, problem-solution oriented. Best for engineering and software roles.",
        "file": "technical.txt",
        "icon": "⚙️",
    },
    "creative": {
        "name": "Creative",
        "description": "Conversational, story-driven, personality-forward. Best for marketing, design, and startups.",
        "file": "creative.txt",
        "icon": "🎨",
    },
    "executive": {
        "name": "Executive",
        "description": "Strategic, leadership-first, high-level vision. Best for director and VP-level roles.",
        "file": "executive.txt",
        "icon": "🏆",
    },
}


def list_templates() -> list[dict[str, str]]:
    """Return all available templates as a list of metadata dicts."""
    return [{"key": k, **v} for k, v in TEMPLATES.items()]


def load_template_text(template_key: str) -> str:
    """Read the raw template file for the given key."""
    meta = TEMPLATES.get(template_key)
    if not meta:
        raise ValueError(f"Unknown template: '{template_key}'. Choose from: {list(TEMPLATES)}")
    path = _TEMPLATE_DIR / meta["file"]
    return path.read_text(encoding="utf-8")


# ── Resume sentence extraction ────────────────────────────────────────────────

def extract_resume_highlights(resume_data: dict[str, Any], max_sentences: int = 8) -> str:
    """
    Pull the most achievement-rich sentences from the resume.

    Prioritises sentences that include numbers, percentages, action verbs,
    and skill terms, giving the AI the richest possible raw material.
    """
    raw = resume_data.get("raw_text", "")
    summary = resume_data.get("summary", "")
    skills = resume_data.get("skills", [])

    # Split into sentences
    sentences = re.split(r"(?<=[.!?])\s+", raw)

    # Score each sentence
    scored: list[tuple[float, str]] = []
    action_verbs = {
        "led", "built", "designed", "developed", "managed", "created",
        "improved", "increased", "reduced", "delivered", "launched",
        "architected", "automated", "scaled", "optimised", "optimized",
        "deployed", "implemented", "streamlined", "grew", "drove",
    }
    for sent in sentences:
        sent = sent.strip()
        if len(sent) < 30 or len(sent) > 300:
            continue
        score = 0.0
        lower = sent.lower()
        # Numeric data is gold
        if re.search(r"\d+", sent):
            score += 2.0
        if re.search(r"\d+%", sent):
            score += 1.5
        if re.search(r"\$[\d,]+", sent):
            score += 1.5
        # Action verbs
        for verb in action_verbs:
            if verb in lower:
                score += 1.0
                break
        # Named skills
        for skill in skills:
            if skill.lower() in lower:
                score += 0.5
        scored.append((score, sent))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = [s for _, s in scored[:max_sentences]]

    parts = []
    if summary:
        parts.append(f"SUMMARY: {summary}")
    if skills:
        parts.append(f"SKILLS: {', '.join(skills[:20])}")
    if top:
        parts.append("KEY HIGHLIGHTS FROM RESUME:\n" + "\n".join(f"- {s}" for s in top))

    return "\n\n".join(parts)


# ── Main generator ─────────────────────────────────────────────────────────────

def generate_cover_letter(
    resume_data: dict[str, Any],
    job_description: str,
    company: str,
    position: str,
    template_key: str = "professional",
    candidate_name: str = "",
) -> dict[str, Any]:
    """
    Generate a polished, tailored cover letter.

    Args:
        resume_data:    Parsed resume dict (raw_text, summary, skills).
        job_description: Full text of the job posting.
        company:        Hiring company name.
        position:       Job title being applied for.
        template_key:   One of 'professional', 'technical', 'creative', 'executive'.
        candidate_name: Full name to sign the letter (optional — inferred if blank).

    Returns:
        {
            "letter":        str  — Final cover letter text (plain text, ~300–450 words)
            "template_used": str  — Template key used
            "word_count":    int
            "highlights":    str  — Resume highlights provided to the AI
        }
    """
    from app.ai.openai_client import _get_client
    from app.config import settings

    template_text = load_template_text(template_key)
    highlights = extract_resume_highlights(resume_data)
    template_meta = TEMPLATES[template_key]

    client = _get_client()

    system_prompt = (
        "You are an expert career coach and professional writer specialising in cover letters.\n"
        "Your letters are specific, achievement-driven, and never generic.\n"
        "You follow the provided TEMPLATE STRUCTURE closely, matching its tone exactly.\n"
        "Never use placeholder brackets like [Company] or [Your Name] — always substitute real values.\n"
        "Write in first person. Aim for 3 tight paragraphs, 300–420 words total."
    )

    user_prompt = f"""Write a cover letter for the following application.

TEMPLATE STYLE: {template_meta['name']}
TEMPLATE DESCRIPTION: {template_meta['description']}

TEMPLATE STRUCTURE AND TONE GUIDANCE:
{template_text}

---

APPLICANT INFORMATION (use these details — quote relevant highlights verbatim where natural):
{highlights}

CANDIDATE NAME: {candidate_name or "the applicant"}

---

JOB DETAILS:
Company: {company}
Position: {position}
Job Description:
{job_description[:3000]}

---

Write the complete cover letter now. Return ONLY the letter text — no subject lines, no "---" separators, no commentary.
End with a proper signature using the candidate's name."""

    response = client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.65,
        max_tokens=700,
    )

    letter = (response.choices[0].message.content or "").strip()
    word_count = len(letter.split())

    logger.info(
        "Cover letter generated: template=%s, company=%s, position=%s, words=%d",
        template_key, company, position, word_count,
    )

    return {
        "letter": letter,
        "template_used": template_key,
        "word_count": word_count,
        "highlights": highlights,
    }


def save_cover_letter_txt(letter_text: str, path: str) -> None:
    """Save the cover letter as a plain-text file."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(letter_text)
    logger.debug("Cover letter saved (TXT): %s", path)


def save_cover_letter_pdf(letter_text: str, path: str, candidate_name: str = "") -> None:
    """Save the cover letter as a PDF using fpdf2."""
    try:
        from fpdf import FPDF  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ImportError(
            "fpdf2 is required for PDF export. Run: pip install fpdf2"
        ) from exc

    pdf = FPDF()
    pdf.add_page()
    pdf.set_margins(25, 25, 25)
    pdf.set_auto_page_break(auto=True, margin=20)

    # Header
    if candidate_name:
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(0, 10, candidate_name, ln=True, align="C")
        pdf.ln(2)

    pdf.set_font("Helvetica", "", 11)

    for paragraph in letter_text.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        pdf.multi_cell(0, 6, paragraph)
        pdf.ln(4)

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    pdf.output(path)
    logger.debug("Cover letter saved (PDF): %s", path)
