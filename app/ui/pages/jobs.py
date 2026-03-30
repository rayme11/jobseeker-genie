"""
app/ui/pages/jobs.py — Job search configuration and bot control page.
"""

from datetime import datetime

import streamlit as st

from app.config import settings
from app.core.job_searcher import DEFAULT_PLATFORMS, JobSearchConfig
from app.db import repository as db


def _available_platform_labels() -> list[str]:
    """Return display labels for all registered platforms."""
    from app.automation.registry import registered_platforms
    return [p["label"] for p in registered_platforms()]


def render() -> None:
    st.header("🔍 Job Search")
    st.markdown(
        "Configure what jobs to look for and which platforms to search. "
        "Use **Discover Jobs (Preview)** to review matches before the bot applies, "
        "or **Start Bot** to apply automatically."
    )

    # ── Natural-Language Intent ───────────────────────────────────────────────
    st.subheader("🗣️ What are you looking for?")
    search_intent = st.text_area(
        "Describe the role in plain English",
        value=st.session_state.get("search_intent", ""),
        placeholder=(
            "e.g. 'I am looking for a Sr. QA Manager in Austin, TX or Remote'\n"
            "e.g. 'Director level or Sr QA Manager, remote position in the USA'\n"
            "e.g. 'Software Development Manager in Austin, Hybrid or Remote'"
        ),
        height=100,
        help="The AI will parse this into search parameters and score each discovered job against it.",
    )
    if search_intent.strip() != st.session_state.get("search_intent", ""):
        st.session_state["search_intent"] = search_intent.strip()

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
        all_labels = _available_platform_labels()
        # Restore previously saved selection, default to all available
        saved_names = st.session_state.get("enabled_platforms", list(DEFAULT_PLATFORMS))
        saved_labels = [
            lbl for lbl in all_labels
            if lbl.lower() in [n.lower() for n in saved_names]
        ]
        selected_labels = st.multiselect(
            "Job sites to search",
            options=all_labels,
            default=saved_labels or all_labels,
            help="Select which job sites the bot should search. "
                 "New sites appear here automatically once their bot is added.",
        )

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
        # Store enabled platforms as name slugs (lowercase)
        st.session_state["enabled_platforms"] = [lbl.lower() for lbl in selected_labels]
        # Persist to DB so state survives restarts
        for lbl in all_labels:
            db.set_platform_enabled(lbl.lower(), lbl in selected_labels)
        st.session_state["poll_interval_minutes"] = poll_minutes
        st.success("✅ Configuration saved!")

    st.divider()

    # ── Discover Mode (Learning Phase) ────────────────────────────────────────
    st.subheader("🔭 Discover Jobs (Preview Mode)")
    st.markdown(
        "Scrape jobs from all enabled platforms **without** applying. "
        "Results go to the **Job Review** page where you can approve, reject, "
        "and give feedback to train the AI."
    )

    resume_ready = "resume_data" in st.session_state
    config_ready = bool(st.session_state.get("job_title") or st.session_state.get("search_intent"))

    if not resume_ready:
        st.info("⬆️ Upload your resume first (Resume page).")
    if not config_ready:
        st.info("⚙️ Fill in the search criteria above or enter a plain-English description.")

    discover_disabled = not (resume_ready and config_ready)
    if st.button(
        "🔍 Discover Jobs (Preview)",
        disabled=discover_disabled,
        use_container_width=True,
        help="Find jobs without applying. Review results on the Job Review page.",
    ):
        _run_discover()

    # Show count of discovered jobs waiting for review
    pending_jobs = [j for j in db.get_all_jobs(50) if j["review_status"] == "pending"]
    if pending_jobs:
        st.info(
            f"📋 **{len(pending_jobs)} job(s) awaiting review** — go to the "
            "**Job Review** page to approve or reject them."
        )

    st.divider()

    # ── Bot Control ───────────────────────────────────────────────────────────
    st.subheader("🤖 Auto-Apply Bot")
    st.caption("Skips the review step and applies immediately to all discovered jobs.")
    bot_running: bool = st.session_state.get("bot_running", False)

    # Cover letter status summary
    cl_active = st.session_state.get("cover_letter_active", False)
    cl_text = st.session_state.get("cover_letter_text", "")
    if cl_active and cl_text:
        st.info(
            "✉️ **Cover letter is ready** — the bot will attach it wherever a cover letter "
            "field is detected. Manage it on the **Cover Letter** page.",
            icon="✅",
        )
    else:
        st.caption(
            "💡 No cover letter configured. Visit the **Cover Letter** page to generate one."
        )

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
        if not resume_ready:
            st.info("⬆️ Upload your resume first (Resume page).")
        if not config_ready:
            st.info("⚙️ Save a job search configuration above first.")

        disabled = not (resume_ready and config_ready)
        if st.button("▶ Start Bot (Auto-Apply)", use_container_width=True, type="primary", disabled=disabled):
            _start_bot()


def _build_config() -> JobSearchConfig:
    cl_active = st.session_state.get("cover_letter_active", False)
    cl_text = st.session_state.get("cover_letter_text", "")

    # Use NL intent to fill job_title / location when not set manually
    intent_text = st.session_state.get("search_intent", "")
    job_title = st.session_state.get("job_title", "")
    location = st.session_state.get("job_location", "")

    if not job_title and intent_text:
        parsed = st.session_state.get("parsed_intent", {})
        job_title = parsed.get("primary_title") or intent_text
    if not location and intent_text:
        parsed = st.session_state.get("parsed_intent", {})
        location = parsed.get("primary_location") or ""

    # Resolve enabled platforms: session > DB > default
    enabled = (
        st.session_state.get("enabled_platforms")
        or db.get_enabled_platforms()
        or list(DEFAULT_PLATFORMS)
    )

    # Build per-platform credentials from session state
    from app.automation.registry import registered_platforms
    platform_creds: dict[str, dict[str, str]] = {}
    for p in registered_platforms():
        pname = p["name"]
        creds = {
            f["key"]: st.session_state.get(f"{pname}_{f['key']}", "")
            for f in p["credential_fields"]
        }
        if any(creds.values()):
            platform_creds[pname] = creds

    return JobSearchConfig(
        job_title=job_title,
        location=location,
        keywords=st.session_state.get("job_keywords", []),
        experience_level=st.session_state.get("job_experience", "Any"),
        enabled_platforms=enabled,
        platform_credentials=platform_creds,
        resume_data=st.session_state.get("resume_data", {}),
        search_intent=intent_text,
        cover_letter_enabled=cl_active and bool(cl_text),
        cover_letter_text=cl_text,
    )


def _run_discover() -> None:
    """Discover jobs (no apply) and score them against the NL intent."""
    from app.ai.job_intent import parse_intent, score_job
    from app.core.job_searcher import discover_jobs

    config = _build_config()
    intent_text = st.session_state.get("search_intent", "")

    with st.spinner("Parsing your search intent…"):
        if intent_text:
            try:
                parsed = parse_intent(intent_text)
                st.session_state["parsed_intent"] = parsed
                intent_id = db.save_search_intent(intent_text, parsed)
                st.session_state["current_intent_id"] = intent_id
            except Exception:
                parsed = {}
                intent_id = None
        else:
            parsed = {}
            intent_id = None

    with st.spinner("Discovering jobs (no applications submitted yet)…"):
        results = discover_jobs(config)

    if not results:
        st.warning("No jobs found. Try adjusting your search criteria.")
        return

    learning_ctx = db.get_learning_context()

    with st.spinner(f"Scoring {len(results)} job(s) against your intent…"):
        for job in results:
            if parsed:
                try:
                    scored = score_job(
                        parsed,
                        job.title,
                        job.company,
                        job.location,
                        job.description,
                        learning_context=learning_ctx,
                    )
                    job.match_score = scored.get("score", 0)
                    job.match_reasoning = scored.get("reasoning", "")
                except Exception:
                    pass
            db.save_job(job, intent_id)

    st.success(f"Discovered {len(results)} job(s). Go to **Job Review** to approve or reject them!")
    _log(f"Discovered {len(results)} jobs (no apply).")


def _start_bot() -> None:
    from app.core.scheduler import start_scheduler

    config = _build_config()
    interval = st.session_state.get("poll_interval_minutes", settings.poll_interval_minutes)
    start_scheduler(config, interval_minutes=interval)

    st.session_state["bot_running"] = True
    st.session_state["bot_last_run"] = "Starting…"
    _log("Bot started (auto-apply mode).")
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
