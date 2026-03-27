"""
app/ai/openai_client.py — OpenAI API integration.

Provides:
  - enrich_resume()       : extract a summary + skills list from raw resume text
  - match_job()           : score how well a resume matches a job description
  - generate_cover_letter(): draft a short, customised cover letter
"""

import json
import logging
from typing import Any

from openai import OpenAI

from app.config import settings

logger = logging.getLogger(__name__)


def _get_client() -> OpenAI:
    """Return an OpenAI client using the configured API key."""
    # Allow session-level override (set via Settings page) by importing lazily.
    # For now we always rely on the environment / .env value.
    api_key = settings.openai_api_key
    if not api_key:
        raise ValueError(
            "OPENAI_API_KEY is not set. "
            "Add it to your .env file or configure it on the Settings page."
        )
    return OpenAI(api_key=api_key)


# ── Public functions ──────────────────────────────────────────────────────────

def enrich_resume(raw_text: str) -> dict[str, Any]:
    """Use OpenAI to extract a structured summary and skills list from resume text.

    Args:
        raw_text: The plain-text content of the resume.

    Returns:
        Dictionary with keys: summary (str), skills (list[str]).
    """
    client = _get_client()

    prompt = (
        "You are a professional resume analyst.\n\n"
        "Given the following resume text, return a JSON object with exactly two keys:\n"
        '  "summary": a 3-5 sentence professional summary of the candidate.\n'
        '  "skills": a JSON array of the top technical and soft skills found in the resume.\n\n'
        "Return ONLY valid JSON with no markdown fences.\n\n"
        f"Resume:\n{raw_text[:6000]}"  # cap to avoid token limits
    )

    response = client.chat.completions.create(
        model=settings.openai_model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2,
        max_tokens=800,
    )

    content = response.choices[0].message.content or "{}"
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        logger.warning("OpenAI returned non-JSON content for resume enrichment")
        data = {"summary": content, "skills": []}

    return data


def match_job(resume_text: str, job_description: str) -> dict[str, Any]:
    """Score how well a resume matches a job description.

    Args:
        resume_text: Plain-text resume content.
        job_description: The full job posting text.

    Returns:
        Dictionary with keys: score (0-100 int), reasoning (str), missing_skills (list[str]).
    """
    client = _get_client()

    prompt = (
        "You are an expert technical recruiter.\n\n"
        "Given the resume and job description below, return a JSON object with:\n"
        '  "score": integer 0-100 representing how well the candidate matches the job.\n'
        '  "reasoning": 2-3 sentences explaining the score.\n'
        '  "missing_skills": list of important skills in the job not found in the resume.\n\n'
        "Return ONLY valid JSON.\n\n"
        f"=== RESUME ===\n{resume_text[:3000]}\n\n"
        f"=== JOB DESCRIPTION ===\n{job_description[:3000]}"
    )

    response = client.chat.completions.create(
        model=settings.openai_model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2,
        max_tokens=500,
    )

    content = response.choices[0].message.content or "{}"
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        logger.warning("OpenAI returned non-JSON content for job matching")
        return {"score": 0, "reasoning": content, "missing_skills": []}


def generate_cover_letter(resume_text: str, job_description: str, company: str) -> str:
    """Draft a short, tailored cover letter.

    Args:
        resume_text: Plain-text resume content.
        job_description: The full job posting text.
        company: Target company name.

    Returns:
        A plain-text cover letter string.
    """
    client = _get_client()

    prompt = (
        f"Write a concise (3 short paragraphs) professional cover letter for a candidate "
        f"applying to {company}.\n\n"
        f"=== RESUME ===\n{resume_text[:3000]}\n\n"
        f"=== JOB DESCRIPTION ===\n{job_description[:2000]}\n\n"
        "Do not add placeholder brackets. Return only the letter text."
    )

    response = client.chat.completions.create(
        model=settings.openai_model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.6,
        max_tokens=600,
    )

    return (response.choices[0].message.content or "").strip()
