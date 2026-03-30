"""
app/ai/job_intent.py — Natural-language job search intent parser.

Converts free-text user input like:
  "I am looking for a Sr. QA Manager in Austin, TX"
  "Director level or Sr QA Manager remote position in the USA"
  "Software Development Manager in Austin Hybrid or Remote"

Into a structured JobSearchConfig and, for each discovered listing, produces
a match score (0-100) explaining how well the job fits the stated intent.

Two public functions:
  parse_intent(text) -> dict        Build structured search params from free text
  score_job(intent, job) -> dict    Score one job result against the intent
"""

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Intent parser
# ---------------------------------------------------------------------------

_PARSE_SYSTEM = (
    "You are a precise job search assistant that converts a user's plain-English "
    "job search request into structured JSON.\n"
    "Return ONLY valid JSON, no commentary, no markdown fences."
)

_PARSE_TEMPLATE = """\
Parse the following job search request into a JSON object with these keys:

  "job_titles"       : list of acceptable job titles (e.g. ["Sr. QA Manager", "QA Manager"])
  "seniority_levels" : list of seniority levels found (e.g. ["Senior", "Director", "Manager"])
  "keywords"         : additional technical or domain keywords (e.g. ["QA", "automation", "agile"])
  "locations"        : list of acceptable locations (e.g. ["Austin, TX", "Remote", "USA"])
  "remote_ok"        : boolean — true if remote or hybrid positions are acceptable
  "hybrid_ok"        : boolean — true if hybrid positions are acceptable
  "onsite_ok"        : boolean — true if onsite-only positions are acceptable
  "primary_title"    : the single best job title keyword for search engine queries
  "primary_location" : the single best location string for search engine queries
  "summary"          : one sentence capturing the user's intent

User request: {request}
"""


def parse_intent(text: str) -> dict[str, Any]:
    """
    Convert a free-text job search request into structured search parameters.

    Args:
        text: The user's natural-language description, e.g.
              "I am looking for a Sr. QA Manager in Austin, TX remote or hybrid"

    Returns:
        Parsed dict with keys: job_titles, seniority_levels, keywords,
        locations, remote_ok, hybrid_ok, onsite_ok, primary_title,
        primary_location, summary.
        Falls back to a heuristic parse when OpenAI is unavailable.
    """
    try:
        from app.ai.openai_client import _get_client
        from app.config import settings

        client = _get_client()
        prompt = _PARSE_TEMPLATE.format(request=text.strip())

        response = client.chat.completions.create(
            model=settings.openai_model,
            messages=[
                {"role": "system", "content": _PARSE_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            max_tokens=400,
        )
        content = response.choices[0].message.content or "{}"
        parsed = json.loads(content)
        logger.info("Intent parsed (AI): %s", parsed.get("summary", ""))
        return parsed

    except Exception as exc:
        logger.warning("AI intent parse failed (%s) — using heuristic fallback.", exc)
        return _heuristic_parse(text)


# ---------------------------------------------------------------------------
# Job match scorer
# ---------------------------------------------------------------------------

_SCORE_SYSTEM = (
    "You are a senior technical recruiter evaluating job fit.\n"
    "Be strict and realistic. A score above 75 means a genuinely strong match.\n"
    "When past feedback patterns are provided, apply them strictly — they represent\n"
    "real corrections from the candidate. Lower the score accordingly.\n"
    "Return ONLY valid JSON, no commentary, no markdown fences."
)

_SCORE_TEMPLATE = """\
Score how well this job posting matches the candidate's search intent.

Return a JSON object with:
  "score"     : integer 0-100 (higher = better match)
  "reasoning" : 2-3 sentences explaining the score, noting key matches and gaps
  "highlights": list of <=4 short bullet strings (matching strengths)
  "concerns"  : list of <=3 short bullet strings (potential mismatches)

=== SEARCH INTENT ===
{intent_summary}

Expected titles : {job_titles}
Seniority       : {seniority_levels}
Locations       : {locations}
Remote / Hybrid : remote_ok={remote_ok}, hybrid_ok={hybrid_ok}
Keywords        : {keywords}

{learning_context}

=== JOB POSTING ===
Title   : {job_title}
Company : {company}
Location: {job_location}

Description (excerpt):
{description}
"""


def score_job(
    intent: dict[str, Any],
    job_title: str,
    company: str,
    job_location: str,
    description: str,
    learning_context: str = "",
) -> dict[str, Any]:
    """
    Score a single job against the user's parsed search intent.

    Args:
        intent:           Output of parse_intent().
        job_title:        Title of the discovered job.
        company:          Company name.
        job_location:     Location string from the job posting.
        description:      Job description text (will be truncated to 1500 chars).
        learning_context: Plain-text summary of past rejection patterns from the DB.
                          Pass repository.get_learning_context() here for adaptive scoring.

    Returns:
        dict with keys: score (int), reasoning (str), highlights (list), concerns (list).
    """
    try:
        from app.ai.openai_client import _get_client
        from app.config import settings

        client = _get_client()
        prompt = _SCORE_TEMPLATE.format(
            intent_summary=intent.get("summary", ""),
            job_titles=", ".join(intent.get("job_titles", [])),
            seniority_levels=", ".join(intent.get("seniority_levels", [])),
            locations=", ".join(intent.get("locations", [])),
            remote_ok=intent.get("remote_ok", False),
            hybrid_ok=intent.get("hybrid_ok", False),
            keywords=", ".join(intent.get("keywords", [])),
            learning_context=learning_context,
            job_title=job_title,
            company=company,
            job_location=job_location,
            description=description[:1500],
        )

        response = client.chat.completions.create(
            model=settings.openai_model,
            messages=[
                {"role": "system", "content": _SCORE_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            max_tokens=350,
        )
        content = response.choices[0].message.content or "{}"
        result = json.loads(content)
        logger.debug(
            "Job scored: '%s' @ %s → %d/100", job_title, company, result.get("score", 0)
        )
        return result

    except Exception as exc:
        logger.warning("AI job scoring failed (%s) — using heuristic fallback.", exc)
        return _heuristic_score(intent, job_title, job_location)


# ---------------------------------------------------------------------------
# Heuristic fallbacks (used when OpenAI key is absent / quota exceeded)
# ---------------------------------------------------------------------------

def _heuristic_parse(text: str) -> dict[str, Any]:
    """Very simple keyword-based intent extraction (no AI required)."""
    import re

    lower = text.lower()

    remote_ok = any(w in lower for w in ["remote", "anywhere", "usa", "united states"])
    hybrid_ok = any(w in lower for w in ["hybrid"])
    onsite_ok = not remote_ok or any(w in lower for w in ["onsite", "on-site", "in office", "in-person"])

    seniority = []
    for label, keywords in {
        "Senior": ["senior", "sr.", "sr ", "lead"],
        "Director": ["director"],
        "Manager": ["manager"],
        "Principal": ["principal"],
        "Staff": ["staff"],
        "Junior": ["junior", "jr."],
        "Mid": ["mid", "mid-level"],
    }.items():
        if any(k in lower for k in keywords):
            seniority.append(label)

    # Extract location candidates: "in <City, STATE>" pattern
    loc_match = re.findall(r"in ([A-Z][a-z]+(?: [A-Z]{2})?|remote|usa|united states)", text, re.I)
    locations = list(dict.fromkeys([l.strip() for l in loc_match])) or ["Remote"]

    return {
        "job_titles": [text.strip()],
        "seniority_levels": seniority,
        "keywords": [],
        "locations": locations,
        "remote_ok": remote_ok,
        "hybrid_ok": hybrid_ok,
        "onsite_ok": onsite_ok,
        "primary_title": text.strip(),
        "primary_location": locations[0] if locations else "Remote",
        "summary": text.strip(),
    }


def _heuristic_score(
    intent: dict[str, Any], job_title: str, job_location: str
) -> dict[str, Any]:
    """Simple keyword overlap scoring when AI is unavailable."""
    score = 0
    highlights = []
    concerns = []

    title_lower = job_title.lower()
    loc_lower = job_location.lower()

    # Title match
    for t in intent.get("job_titles", []):
        if any(word.lower() in title_lower for word in t.split()):
            score += 40
            highlights.append(f"Title contains '{t}'")
            break
    else:
        concerns.append("Job title may not match your target role")
        score += 10

    # Seniority match
    for s in intent.get("seniority_levels", []):
        if s.lower() in title_lower:
            score += 20
            highlights.append(f"Seniority level '{s}' matched")
            break

    # Location match
    if intent.get("remote_ok") and any(
        w in loc_lower for w in ["remote", "anywhere", "virtual"]
    ):
        score += 25
        highlights.append("Remote position matches your preference")
    elif any(loc.lower() in loc_lower for loc in intent.get("locations", [])):
        score += 25
        highlights.append("Location matched")
    else:
        concerns.append("Location may not match your preference")
        score += 5

    score = min(score, 100)
    return {
        "score": score,
        "reasoning": f"Heuristic score based on title/location keyword matching: {score}/100.",
        "highlights": highlights,
        "concerns": concerns,
    }
