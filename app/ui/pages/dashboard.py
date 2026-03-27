"""
app/ui/pages/dashboard.py — Dashboard page.

Shows a summary of the bot status: jobs found, applied, pending, and errors.
"""

import streamlit as st


def render() -> None:
    st.header("🧞 Dashboard")
    st.markdown(
        "Welcome to **JobSeeker Genie**! Use the sidebar to configure your resume, "
        "set up your job search, and start applying automatically."
    )

    st.divider()

    # ── Status Cards ─────────────────────────────────────────────────────────
    col1, col2, col3, col4 = st.columns(4)

    # Pull from session state (populated by the scheduler / bot)
    applied = st.session_state.get("stats_applied", 0)
    found = st.session_state.get("stats_found", 0)
    skipped = st.session_state.get("stats_skipped", 0)
    errors = st.session_state.get("stats_errors", 0)

    col1.metric("Jobs Found", found)
    col2.metric("Applied", applied)
    col3.metric("Skipped", skipped)
    col4.metric("Errors", errors)

    st.divider()

    # ── Activity Log ─────────────────────────────────────────────────────────
    st.subheader("📋 Activity Log")
    log: list[str] = st.session_state.get("activity_log", [])
    if log:
        for entry in reversed(log[-50:]):  # show last 50 entries, newest first
            st.text(entry)
    else:
        st.info(
            "No activity yet. Upload your resume and configure your job search to get started."
        )

    # ── Quick Start Guide ─────────────────────────────────────────────────────
    with st.expander("🚀 Quick Start", expanded=not log):
        st.markdown(
            """
1. **Resume** → Upload your resume (PDF or DOCX).  The app will parse it with AI.
2. **Job Search** → Enter the job title, keywords, location, and platforms to search.
3. **Settings** → Add your LinkedIn / Dice credentials and set the polling interval.
4. **Start** → Click *Start Bot* on the Job Search page and watch the magic happen.
            """
        )
