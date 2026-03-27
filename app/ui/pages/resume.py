"""
app/ui/pages/resume.py — Resume upload and parsing page.
"""

import os
import tempfile

import streamlit as st

from app.config import settings
from app.core.resume_parser import parse_resume


def render() -> None:
    st.header("📄 Resume")
    st.markdown(
        "Upload your resume. The app will parse it and extract your skills, "
        "experience, and education to use when applying for jobs."
    )

    # ── Upload Widget ─────────────────────────────────────────────────────────
    uploaded = st.file_uploader(
        "Upload your resume",
        type=["pdf", "docx", "doc", "txt"],
        help="Supported formats: PDF, DOCX, TXT",
    )

    if uploaded is not None:
        with st.spinner("Parsing your resume…"):
            # Save to a temp file so parsers can read it by path
            suffix = os.path.splitext(uploaded.name)[1]
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(uploaded.read())
                tmp_path = tmp.name

            try:
                parsed = parse_resume(tmp_path)
                st.session_state["resume_data"] = parsed
                st.session_state["resume_filename"] = uploaded.name
                _log(f"Resume uploaded and parsed: {uploaded.name}")
            finally:
                os.unlink(tmp_path)

        st.success(f"✅ Resume parsed successfully: **{uploaded.name}**")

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
