"""
app/ui/pages/jobs.py — Job search configuration and bot control page.
"""

from datetime import datetime

import streamlit as st

from app.config import settings
from app.core.job_searcher import JobSearchConfig


def render() -> None:
    st.header("🔍 Job Search")
    st.markdown(
        "Configure what jobs to look for and which platforms to search. "
        "The bot will automatically find and apply for matching positions."
    )

    # ── Search Configuration ──────────────────────────────────────────────────
    with st.form("job_search_form"):
        st.subheader("Search Criteria")

        col1, col2 = st.columns(2)
        with col1:
            job_title = st.text_input(
                "Job Title / Position",
                value=st.session_state.get("job_title", ""),
                placeholder="e.g. Software Engineer, Data Scientist",
            )
            location = st.text_input(
                "Location",
                value=st.session_state.get("job_location", ""),
                placeholder="e.g. Remote, New York, NY",
            )
        with col2:
            keywords = st.text_area(
                "Additional Keywords (one per line)",
                value="\n".join(st.session_state.get("job_keywords", [])),
                placeholder="Python\nReact\nAWS",
                height=120,
            )
            experience_level = st.selectbox(
                "Experience Level",
                options=["Any", "Entry Level", "Mid Level", "Senior", "Director", "Executive"],
                index=0,
            )

        st.subheader("Platforms")
        col3, col4 = st.columns(2)
        with col3:
            use_linkedin = st.checkbox("LinkedIn", value=True)
        with col4:
            use_dice = st.checkbox("Dice", value=True)

        st.subheader("Polling Interval")
        poll_minutes = st.slider(
            "Check for new jobs every (minutes)",
            min_value=15,
            max_value=1440,
            value=st.session_state.get("poll_interval_minutes", settings.poll_interval_minutes),
            step=15,
            help="How often the bot re-runs the job search.",
        )

        submitted = st.form_submit_button("💾 Save Configuration", use_container_width=True)

    if submitted:
        st.session_state["job_title"] = job_title
        st.session_state["job_location"] = location
        st.session_state["job_keywords"] = [k.strip() for k in keywords.splitlines() if k.strip()]
        st.session_state["job_experience"] = experience_level
        st.session_state["use_linkedin"] = use_linkedin
        st.session_state["use_dice"] = use_dice
        st.session_state["poll_interval_minutes"] = poll_minutes
        st.success("✅ Configuration saved!")

    st.divider()

    # ── Bot Control ───────────────────────────────────────────────────────────
    st.subheader("Bot Control")
    bot_running: bool = st.session_state.get("bot_running", False)

    if bot_running:
        st.success("🟢 Bot is **running**.")
        last_run = st.session_state.get("bot_last_run", "N/A")
        next_run = st.session_state.get("bot_next_run", "N/A")
        col_a, col_b = st.columns(2)
        col_a.metric("Last Run", str(last_run))
        col_b.metric("Next Run", str(next_run))

        if st.button("⏹ Stop Bot", use_container_width=True, type="secondary"):
            _stop_bot()
    else:
        st.warning("⭕ Bot is **stopped**.")
        resume_ready = "resume_data" in st.session_state
        config_ready = bool(st.session_state.get("job_title"))
        if not resume_ready:
            st.info("⬆️ Upload your resume first (Resume page).")
        if not config_ready:
            st.info("⚙️ Save a job search configuration above first.")

        disabled = not (resume_ready and config_ready)
        if st.button("▶ Start Bot", use_container_width=True, type="primary", disabled=disabled):
            _start_bot()


def _start_bot() -> None:
    from app.core.scheduler import start_scheduler

    config = JobSearchConfig(
        job_title=st.session_state.get("job_title", ""),
        location=st.session_state.get("job_location", ""),
        keywords=st.session_state.get("job_keywords", []),
        experience_level=st.session_state.get("job_experience", "Any"),
        use_linkedin=st.session_state.get("use_linkedin", True),
        use_dice=st.session_state.get("use_dice", True),
        resume_data=st.session_state.get("resume_data", {}),
    )
    interval = st.session_state.get("poll_interval_minutes", settings.poll_interval_minutes)
    start_scheduler(config, interval_minutes=interval)

    st.session_state["bot_running"] = True
    st.session_state["bot_last_run"] = "Starting…"
    _log("Bot started.")
    st.rerun()


def _stop_bot() -> None:
    from app.core.scheduler import stop_scheduler

    stop_scheduler()
    st.session_state["bot_running"] = False
    _log("Bot stopped.")
    st.rerun()


def _log(msg: str) -> None:
    log: list[str] = st.session_state.setdefault("activity_log", [])
    log.append(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}")
