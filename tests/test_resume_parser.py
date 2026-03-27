"""
tests/test_resume_parser.py — Unit tests for the resume parsing module.
"""

import os
import tempfile
import textwrap

import pytest


# ── Helper: create a minimal text-based "resume" ──────────────────────────────

def _make_txt_resume(content: str) -> str:
    """Write content to a temp .txt file, return the path."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write(content)
        return f.name


SAMPLE_RESUME = textwrap.dedent("""\
    Jane Doe
    jane@example.com | (555) 000-0000 | github.com/janedoe

    SUMMARY
    Experienced software engineer with 6 years building distributed systems in Python and Go.

    SKILLS
    Python, Go, Docker, Kubernetes, PostgreSQL, AWS, React, Agile

    EXPERIENCE
    Senior Software Engineer — Acme Corp (2019–present)
    - Led migration from monolith to microservices using Docker and Kubernetes.
    - Improved API response time by 40% through query optimisation in PostgreSQL.

    EDUCATION
    B.S. Computer Science — State University, 2017
""")


# ── Tests ─────────────────────────────────────────────────────────────────────

def test_parse_txt_returns_raw_text():
    path = _make_txt_resume(SAMPLE_RESUME)
    try:
        from app.core.resume_parser import parse_resume

        result = parse_resume(path)
        assert "raw_text" in result
        assert "Jane Doe" in result["raw_text"]
    finally:
        os.unlink(path)


def test_parse_txt_extracts_skills_heuristic():
    """Without OpenAI, heuristic skill extraction should still work."""
    path = _make_txt_resume(SAMPLE_RESUME)
    try:
        from unittest.mock import patch

        from app.core.resume_parser import parse_resume

        # Simulate missing OpenAI key
        with patch("app.core.resume_parser.enrich_resume", side_effect=Exception("no key")):
            result = parse_resume(path)

        skills = result.get("skills", [])
        assert isinstance(skills, list)
        assert "python" in skills
        assert "docker" in skills
    finally:
        os.unlink(path)


def test_parse_unsupported_extension_raises():
    with tempfile.NamedTemporaryFile(suffix=".xyz", delete=False) as f:
        f.write(b"dummy")
        path = f.name
    try:
        from app.core.resume_parser import parse_resume

        with pytest.raises(ValueError, match="Unsupported file type"):
            parse_resume(path)
    finally:
        os.unlink(path)
