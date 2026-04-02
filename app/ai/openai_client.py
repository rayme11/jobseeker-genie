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


def _get_api_key() -> str:
    return settings.openai_api_key


def _get_model() -> str:
    return settings.openai_model


def _get_client() -> OpenAI:
    """Return an OpenAI client using credentials from .env / environment."""
    api_key = _get_api_key()
    if not api_key:
        raise ValueError(
            "OPENAI_API_KEY is not set. "
            "Go to ⚙️ Settings to enter your API key and try again."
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
    logger.info("[OpenAI] enrich_resume — model=%s, chars=%d", _get_model(), len(raw_text))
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
        model=_get_model(),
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

    logger.info(
        "[OpenAI] enrich_resume done — %d skill(s) extracted",
        len(data.get("skills", [])),
    )
    return data


def match_job(resume_text: str, job_description: str) -> dict[str, Any]:
    """Score how well a resume matches a job description.

    Args:
        resume_text: Plain-text resume content.
        job_description: The full job posting text.

    Returns:
        Dictionary with keys: score (0-100 int), reasoning (str), missing_skills (list[str]).
    """
    logger.info("[OpenAI] match_job — model=%s", _get_model())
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
        model=_get_model(),
        messages=[{"role": "user", "content": prompt}],
        temperature=0.2,
        max_tokens=500,
    )

    content = response.choices[0].message.content or "{}"
    try:
        result = json.loads(content)
        logger.info("[OpenAI] match_job done — score=%s", result.get("score", "?"))
        return result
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
    logger.info("[OpenAI] generate_cover_letter — company=%s, model=%s", company, _get_model())
    client = _get_client()

    prompt = (
        f"Write a concise (3 short paragraphs) professional cover letter for a candidate "
        f"applying to {company}.\n\n"
        f"=== RESUME ===\n{resume_text[:3000]}\n\n"
        f"=== JOB DESCRIPTION ===\n{job_description[:2000]}\n\n"
        "Do not add placeholder brackets. Return only the letter text."
    )

    response = client.chat.completions.create(
        model=_get_model(),
        messages=[{"role": "user", "content": prompt}],
        temperature=0.6,
        max_tokens=600,
    )

    text = (response.choices[0].message.content or "").strip()
    logger.info("[OpenAI] generate_cover_letter done — %d chars", len(text))
    return text


def plan_easy_apply_step(
    step_snapshot: dict[str, Any],
    application_profile: dict[str, Any] | None,
) -> dict[str, Any]:
    """Plan the next Easy Apply action from a structured modal snapshot.

    Returns an empty dict when OpenAI is unavailable or the response cannot be
    parsed. The caller should treat this as a best-effort assistant, not a
    guaranteed controller.
    """
    if not settings.openai_api_key:
        return {}

    logger.info(
        "[OpenAI] plan_easy_apply_step — model=%s, step=%s",
        _get_model(),
        step_snapshot.get("step"),
    )
    client = _get_client()

    prompt = (
        "You are assisting a browser automation agent with a LinkedIn Easy "
        "Apply modal.\n\n"
        "You will receive a structured snapshot of the visible modal. "
        "Recommend the next safe action.\n\n"
        "Rules:\n"
        "- Only use information present in the modal snapshot and the saved "
        "application profile.\n"
        "- Prefer filling required visible fields before clicking a button.\n"
        "- Never invent legal/work-authorization answers not present in the "
        "application profile.\n"
        "- Never suggest dismissing or closing the modal unless the snapshot "
        "shows an unrecoverable error.\n"
        "- Use exact visible button text when possible.\n"
        "- Omit fields you are unsure about.\n\n"
        "Return ONLY valid JSON with this shape:\n"
        "{\n"
        '  "summary": "short explanation",\n'
        '  "field_answers": [\n'
        '    {"field_label": "field label fragment", "value": "value to enter"}\n'
        "  ],\n"
        '  "primary_button": "exact button text or empty string",\n'
        '  "confidence": "low|medium|high"\n'
        "}\n\n"
        f"APPLICATION_PROFILE:\n{json.dumps(application_profile or {}, ensure_ascii=True)[:3000]}\n\n"
        f"MODAL_SNAPSHOT:\n{json.dumps(step_snapshot, ensure_ascii=True)[:12000]}"
    )

    try:
        response = client.chat.completions.create(
            model=_get_model(),
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=900,
        )
        content = (response.choices[0].message.content or "{}").strip()
        plan = json.loads(content)
        if not isinstance(plan, dict):
            return {}
        logger.info(
            "[OpenAI] plan_easy_apply_step done — button=%r confidence=%r",
            plan.get("primary_button", ""),
            plan.get("confidence", ""),
        )
        return plan
    except Exception as exc:
        logger.warning("[OpenAI] plan_easy_apply_step failed: %s", exc)
        return {}
