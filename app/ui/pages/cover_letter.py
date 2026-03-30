"""
app/ui/pages/cover_letter.py — Cover letter template selection, generation, preview, and export.

Users can:
  - Choose a cover letter style (template)
  - Enter the target company / position
  - Paste or auto-fill a job description
  - Generate an AI-tailored letter that pulls from their uploaded resume
  - Edit the letter inline
  - Export as TXT or PDF
  - The final letter is saved to session state and used automatically
    by the automation bots when a cover letter field is detected.
"""

import io
import os
import tempfile
from datetime import datetime

import streamlit as st


def render() -> None:
    st.header("✉️ Cover Letter")
    st.markdown(
        "Generate a polished, job-specific cover letter drawn from your resume. "
        "Choose a style template, enter the job details, and let the AI do the work. "
        "The bots will automatically attach the cover letter wherever a cover letter field is detected."
    )

    from app.config import settings
    if not settings.openai_api_key:
        st.warning(
            "⚠️ **OpenAI API key not configured.** "
            "AI cover letter generation will not work. "
            "Go to ⚙️ **Settings** to add your key, then return here."
        )

    # ── Guard: resume must be uploaded first ─────────────────────────────────
    resume_data: dict | None = st.session_state.get("resume_data")
    if not resume_data:
        st.warning(
            "⬆️ Please upload your resume first on the **Resume** page. "
            "The cover letter generator uses your resume to personalise each letter."
        )
        return

    # ── Template selection ────────────────────────────────────────────────────
    from app.ai.cover_letter import TEMPLATES, generate_cover_letter, list_templates

    st.subheader("1. Choose a Style Template")
    template_list = list_templates()

    cols = st.columns(len(template_list))
    selected_template: str = st.session_state.get("cl_template", "professional")

    for col, tmpl in zip(cols, template_list):
        is_selected = tmpl["key"] == selected_template
        border_style = "border: 2px solid #4CAF50;" if is_selected else "border: 1px solid #ddd;"
        col.markdown(
            f"""<div style="{border_style} border-radius:8px; padding:12px; margin-bottom:8px;">
            <b>{tmpl['icon']} {tmpl['name']}</b><br>
            <small>{tmpl['description']}</small>
            </div>""",
            unsafe_allow_html=True,
        )
        if col.button(f"Select {tmpl['name']}", key=f"tmpl_{tmpl['key']}", use_container_width=True):
            st.session_state["cl_template"] = tmpl["key"]
            selected_template = tmpl["key"]
            st.rerun()

    st.divider()

    # ── Job details form ──────────────────────────────────────────────────────
    st.subheader("2. Enter Job Details")

    with st.form("cover_letter_form"):
        col1, col2 = st.columns(2)
        with col1:
            company = st.text_input(
                "Company Name *",
                value=st.session_state.get("cl_company", st.session_state.get("cl_last_company", "")),
                placeholder="e.g. Acme Corp",
            )
            position = st.text_input(
                "Position / Job Title *",
                value=st.session_state.get("cl_position", st.session_state.get("job_title", "")),
                placeholder="e.g. Senior Software Engineer",
            )
        with col2:
            candidate_name = st.text_input(
                "Your Full Name",
                value=st.session_state.get("cl_candidate_name", ""),
                placeholder="e.g. Jane Smith",
                help="Used to sign the letter. Leave blank to omit.",
            )
            attach_to_bot = st.checkbox(
                "Auto-attach to all applications",
                value=st.session_state.get("cl_auto_attach", True),
                help="When enabled, the bots will submit this cover letter whenever a cover letter field is detected.",
            )

        job_description = st.text_area(
            "Job Description *",
            value=st.session_state.get("cl_job_description", ""),
            placeholder="Paste the full job description here…",
            height=200,
            help="The more detail you provide, the more targeted the letter will be.",
        )

        generate_btn = st.form_submit_button(
            "✨ Generate Cover Letter", use_container_width=True, type="primary"
        )

    if generate_btn:
        if not company.strip() or not position.strip() or not job_description.strip():
            st.error("Please fill in Company, Position, and Job Description before generating.")
        else:
            # Persist form values
            st.session_state["cl_company"] = company.strip()
            st.session_state["cl_position"] = position.strip()
            st.session_state["cl_candidate_name"] = candidate_name.strip()
            st.session_state["cl_job_description"] = job_description.strip()
            st.session_state["cl_auto_attach"] = attach_to_bot

            with st.spinner("✍️ Crafting your cover letter…"):
                try:
                    result = generate_cover_letter(
                        resume_data=resume_data,
                        job_description=job_description.strip(),
                        company=company.strip(),
                        position=position.strip(),
                        template_key=selected_template,
                        candidate_name=candidate_name.strip(),
                    )
                    st.session_state["cl_result"] = result
                    st.session_state["cl_letter_text"] = result["letter"]
                    if attach_to_bot:
                        # Make available to automation bots
                        st.session_state["cover_letter_text"] = result["letter"]
                        st.session_state["cover_letter_active"] = True
                    _log(f"Cover letter generated: {position} @ {company} (template: {selected_template})")
                    st.success("✅ Cover letter generated!")
                except Exception as exc:
                    st.error(f"Generation failed: {exc}")
                    return

    # ── Preview & Edit ────────────────────────────────────────────────────────
    cl_result: dict | None = st.session_state.get("cl_result")
    letter_text: str = st.session_state.get("cl_letter_text", "")

    if cl_result and letter_text:
        st.divider()
        st.subheader("3. Preview & Edit")

        template_name = TEMPLATES.get(cl_result.get("template_used", ""), {}).get("name", "")
        col_a, col_b = st.columns([3, 1])
        col_a.markdown(f"**Template:** {template_name} &nbsp;|&nbsp; **Words:** {cl_result.get('word_count', 0)}")
        if col_b.button("🔄 Regenerate", help="Generate a new version with the same settings"):
            st.session_state.pop("cl_result", None)
            st.session_state.pop("cl_letter_text", None)
            st.rerun()

        edited_letter = st.text_area(
            "Edit your cover letter (changes are saved automatically)",
            value=letter_text,
            height=400,
            key="cl_editor",
        )

        # Persist edits as the user types
        if edited_letter != letter_text:
            st.session_state["cl_letter_text"] = edited_letter
            if st.session_state.get("cl_auto_attach"):
                st.session_state["cover_letter_text"] = edited_letter

        # ── Resume highlights used ────────────────────────────────────────────
        with st.expander("📎 Resume highlights used by the AI"):
            st.text(cl_result.get("highlights", ""))

        # ── Export ────────────────────────────────────────────────────────────
        st.divider()
        st.subheader("4. Export")

        col_txt, col_pdf, col_clip = st.columns(3)

        # TXT download
        txt_bytes = edited_letter.encode("utf-8")
        col_txt.download_button(
            label="⬇️ Download .txt",
            data=txt_bytes,
            file_name=f"cover_letter_{_slug(position)}_{_slug(company)}.txt",
            mime="text/plain",
            use_container_width=True,
        )

        # PDF download
        pdf_bytes = _build_pdf(edited_letter, candidate_name=st.session_state.get("cl_candidate_name", ""))
        if pdf_bytes:
            col_pdf.download_button(
                label="⬇️ Download PDF",
                data=pdf_bytes,
                file_name=f"cover_letter_{_slug(position)}_{_slug(company)}.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
        else:
            col_pdf.info("Install `fpdf2` for PDF export", icon="ℹ️")

        # Copy hint
        col_clip.info("Select all text above → Ctrl/Cmd+C to copy", icon="📋")

        # ── Bot status ────────────────────────────────────────────────────────
        st.divider()
        auto_attach = st.session_state.get("cl_auto_attach", False)
        if auto_attach and st.session_state.get("cover_letter_active"):
            st.success(
                "🤖 **Auto-attach is ON** — the bots will submit this cover letter "
                "whenever a cover letter field is detected during job applications."
            )
        else:
            st.info(
                "🤖 Auto-attach is **OFF**. Enable it in the form above or re-generate to activate."
            )


# ── Helpers ───────────────────────────────────────────────────────────────────

def _slug(text: str) -> str:
    """Convert text to a filename-safe slug."""
    import re
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40]


def _build_pdf(letter_text: str, candidate_name: str = "") -> bytes | None:
    """Return PDF bytes, or None if fpdf2 is not installed."""
    try:
        from fpdf import FPDF  # type: ignore[import-untyped]
    except ImportError:
        return None

    pdf = FPDF()
    pdf.add_page()
    pdf.set_margins(25, 25, 25)
    pdf.set_auto_page_break(auto=True, margin=20)

    if candidate_name:
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 10, candidate_name, ln=True, align="C")
        pdf.ln(3)

    pdf.set_font("Helvetica", "", 11)
    for paragraph in letter_text.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        pdf.multi_cell(0, 6, paragraph)
        pdf.ln(4)

    buf = io.BytesIO()
    pdf.output(buf)
    return buf.getvalue()


def _log(msg: str) -> None:
    log: list[str] = st.session_state.setdefault("activity_log", [])
    log.append(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}")
