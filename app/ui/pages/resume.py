"""
app/ui/pages/resume.py — Resume upload and parsing page.
"""

import os
import tempfile

import streamlit as st

from app.config import settings
from app.core.resume_parser import parse_resume


def _openai_configured() -> bool:
    return bool(settings.openai_api_key)


def render() -> None:
    st.header("📄 Resume")
    st.markdown(
        "Upload your resume. The app will parse it and extract your skills, "
        "experience, and education to use when applying for jobs."
    )

    if not _openai_configured():
        st.warning(
            "⚠️ **OpenAI API key not configured.** "
            "Your resume will still be parsed and stored, but AI enrichment "
            "(summary + skills extraction) will be skipped. "
            "Go to ⚙️ **Settings** to add your key, then re-upload."
        )

    # ── Upload Widget ─────────────────────────────────────────────────────────
    uploaded = st.file_uploader(
        "Upload your resume",
        type=["pdf", "docx", "doc", "txt"],
        help="Supported formats: PDF, DOCX, TXT",
    )

    if uploaded is not None:
        tmp_path: str | None = None
        with st.spinner("Parsing your resume…"):
            try:
                suffix = os.path.splitext(uploaded.name)[1]
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                    tmp.write(uploaded.read())
                    tmp_path = tmp.name

                parsed = parse_resume(tmp_path)
                st.session_state["resume_data"] = parsed
                st.session_state["resume_filename"] = uploaded.name
                _log(f"Resume uploaded and parsed: {uploaded.name}")
                st.success(f"✅ Resume parsed successfully: **{uploaded.name}**")
            except Exception as exc:
                st.error(
                    f"❌ Failed to parse resume: {exc}\n\n"
                    "Check that your file is a valid PDF, DOCX, or TXT and try again."
                )
            finally:
                if tmp_path:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

    # ── Parsed Data Preview ───────────────────────────────────────────────────
    resume_data: dict | None = st.session_state.get("resume_data")
    if resume_data:
        st.divider()
        st.subheader("Parsed Resume Data")

        col1, col2 = st.columns(2)
        with col1:
            st.text_area(
                "Full Text (raw)",
                value=resume_data.get("raw_text", ""),
                height=300,
                disabled=True,
            )
        with col2:
            st.markdown("**AI Summary**")
            summary = resume_data.get("summary", "_Not yet generated — add your OpenAI API key in Settings._")
            st.info(summary)

            skills = resume_data.get("skills", [])
            if skills:
                st.markdown("**Detected Skills**")
                st.write(", ".join(skills))
    elif st.session_state.get("resume_filename"):
        st.info("Resume data is being processed…")
    else:
        st.info("No resume uploaded yet.")


def _log(msg: str) -> None:
    log: list[str] = st.session_state.setdefault("activity_log", [])
    from datetime import datetime
    log.append(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}")
