"""
app/ui/pages/jobs.py — Job search configuration and bot control page.
"""

from datetime import datetime

import streamlit as st

from app.config import settings
from app.core.job_searcher import DEFAULT_PLATFORMS, JobSearchConfig
from app.db import repository as db
from app.ui.easy_apply_review_panel import render_easy_apply_review_panel


def _available_platform_labels() -> list[str]:
    """Return display labels for all registered platforms."""
    from app.automation.registry import registered_platforms
    return [p["label"] for p in registered_platforms()]


def _openai_configured() -> bool:
    return bool(settings.openai_api_key)


def render() -> None:
    st.header("🔍 Job Search")
    st.markdown(
        "Configure what jobs to look for and which platforms to search. "
        "Use **Discover Jobs (Preview)** to review matches before the bot applies, "
        "or **Start Bot** to apply automatically."
    )

    if not _openai_configured():
        st.warning(
            "⚠️ **OpenAI API key not configured.** "
            "Job intent parsing and AI match scoring will be skipped. "
            "Go to ⚙️ **Settings** to add your key."
        )

    # ── Natural-Language Intent ───────────────────────────────────────────────
    st.subheader("🗣️ What are you looking for?")
    search_intent = st.text_area(
        "Describe the role in plain English",
        placeholder=(
            "e.g. 'I am looking for a Sr. QA Manager in Austin, TX or Remote'\n"
            "e.g. 'Director level or Sr QA Manager, remote position in the USA'\n"
            "e.g. 'Software Development Manager in Austin, Hybrid or Remote'"
        ),
        height=100,
        key="search_intent",
        help="The AI will parse this into search parameters and score each discovered job against it.",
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

    config_ready = bool(st.session_state.get("job_title") or st.session_state.get("search_intent"))
    resume_ready = "resume_data" in st.session_state

    if not config_ready:
        st.info("⚙️ Enter a job description above or fill in the Search Criteria form and save.")
    if not resume_ready:
        st.caption(
            "💡 Upload your resume on the **Resume** page to enable AI match scoring. "
            "Discovery works without it."
        )

    if st.button(
        "🔍 Discover Jobs (Preview)",
        disabled=not config_ready,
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

    review_llm_plan = st.checkbox(
        "Pause and review Easy Apply LLM plan",
        value=st.session_state.get("review_llm_plan", False),
        help=(
            "For LinkedIn Easy Apply, save each modal snapshot and LLM plan, "
            "then wait for an approve/reject decision before continuing."
        ),
    )
    st.session_state["review_llm_plan"] = review_llm_plan
    if review_llm_plan and settings.playwright_headless:
        st.warning(
            "Review mode is enabled while Playwright is headless. You can still "
            "approve or reject steps from the app using saved artifacts, but you "
            "will not see the live browser screen."
        )

    if review_llm_plan:
        st.divider()
        render_easy_apply_review_panel()
        st.divider()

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
    from app.db import repository as db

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

    # Credentials are read directly from .env via settings inside each bot.
    # No session-state credential passing needed.
    return JobSearchConfig(
        job_title=job_title,
        location=location,
        keywords=st.session_state.get("job_keywords", []),
        experience_level=st.session_state.get("job_experience", "Any"),
        enabled_platforms=enabled,
        platform_credentials={},
        resume_data=st.session_state.get("resume_data", {}),
        search_intent=intent_text,
        cover_letter_enabled=cl_active and bool(cl_text),
        cover_letter_text=cl_text,
        application_profile=db.get_application_profile(),
        review_llm_plan=st.session_state.get("review_llm_plan", False),
    )


def _run_discover() -> None:
    """Discover jobs (no apply) and score them against the NL intent."""
    from app.ai.job_intent import parse_intent, score_job
    from app.automation.registry import get_bot_class

    config = _build_config()
    intent_text = st.session_state.get("search_intent", "")
    all_results: list = []
    platform_errors: list[tuple[str, str]] = []

    with st.status("🔍 Running job discovery…", expanded=True) as status:

        # ── Step 1: Parse intent ──────────────────────────────────────────
        st.write("📝 Parsing your search intent…")
        parsed: dict = {}
        intent_id = None
        if intent_text:
            try:
                parsed = parse_intent(intent_text)
                st.session_state["parsed_intent"] = parsed
                intent_id = db.save_search_intent(intent_text, parsed)
                st.session_state["current_intent_id"] = intent_id
                summary = parsed.get("summary", intent_text[:100])
                st.write(f"  ✅ Intent understood: *{summary}*")
            except Exception as exc:
                st.write(f"  ⚠️ AI intent parsing skipped ({exc}) — using raw text.")
        else:
            st.write("  ℹ️ No intent text — using form fields directly.")

        # ── Step 2: Discover per platform ─────────────────────────────────
        for pname in config.enabled_platforms:
            plabel = pname.title()
            st.write(f"🌐 **{plabel}** — connecting…")

            bot_class = get_bot_class(pname)
            if bot_class is None:
                msg = f"No bot registered for '{pname}'"
                platform_errors.append((plabel, msg))
                st.write(f"  ❌ {msg}")
                continue

            credentials = config.platform_credentials.get(pname)
            try:
                with bot_class(credentials=credentials) as bot:
                    st.write(f"  🔐 Logging in to {plabel}…")
                    bot.login()
                    st.write(f"  🔍 Searching for *{config.job_title}*…")
                    jobs = bot.discover_jobs(config)
                    all_results.extend(jobs)
                    st.write(
                        f"  ✅ **{len(jobs)}** listing(s) found on {plabel}."
                        if jobs else
                        f"  ⚠️ No listings found on {plabel} — try different keywords."
                    )
            except ValueError as exc:
                # Credential / config errors — tell the user exactly what to fix
                platform_errors.append((plabel, str(exc)))
                st.write(f"  ❌ **{plabel} configuration error:** {exc}")
            except Exception as exc:
                platform_errors.append((plabel, str(exc)))
                st.write(f"  ❌ **{plabel} failed:** {exc}")

        # ── Step 3: Score results ─────────────────────────────────────────
        if all_results and parsed:
            st.write(f"🧠 Scoring {len(all_results)} job(s) against your intent…")
            learning_ctx = db.get_learning_context()
            scored_count = 0
            for job in all_results:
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
                    scored_count += 1
                except Exception as exc:
                    st.write(f"  ⚠️ Scoring skipped for *{job.title}*: {exc}")
            st.write(f"  ✅ Scored {scored_count}/{len(all_results)} job(s).")
        elif all_results:
            st.write("  ℹ️ Skipping AI scoring (no intent parsed).")

        # ── Step 4: Persist ───────────────────────────────────────────────
        if all_results:
            st.write(f"💾 Saving {len(all_results)} job(s) to database…")
            for job in all_results:
                db.save_job(job, intent_id)

        # ── Final status ──────────────────────────────────────────────────
        if all_results:
            status.update(
                label=f"✅ Discovery complete — {len(all_results)} job(s) found across "
                      f"{len(config.enabled_platforms)} platform(s)",
                state="complete",
                expanded=False,
            )
        elif platform_errors and not all_results:
            status.update(
                label="❌ Discovery failed — see errors below",
                state="error",
                expanded=True,
            )
        else:
            status.update(
                label="⚠️ Discovery finished — no jobs found",
                state="complete",
                expanded=True,
            )

    # ── Show actionable error messages outside the status box ────────────────
    for plabel, err in platform_errors:
        st.error(f"**{plabel}:** {err}")
        if "credential" in err.lower() or "password" in err.lower() or "email" in err.lower():
            st.info(
                f"👉 Go to ⚙️ **Settings → {plabel}** to enter your credentials, "
                "then try Discover Jobs again."
            )

    if all_results:
        st.success(
            f"🎉 **{len(all_results)} job(s) saved.** "
            "Go to **Job Review** to approve or reject them."
        )
        _log(f"Discovered {len(all_results)} jobs (no apply).")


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
