"""
app/ui/pages/job_review.py — Human-in-the-loop job validation + feedback page.

Workflow
--------
1. "Discovered Jobs" tab — review each job the bot found.
   • AI match score badge (green / yellow / red)
   • One-click Approve / Reject
   • Reject triggers a feedback panel:
       - Category checkboxes (predefined mismatch reasons)
       - Free-text natural language explanation
   • Feedback is persisted to SQLite and used to improve future scoring.

2. "Apply Queue" tab — approved jobs waiting to be applied to.
   • "Apply to All Approved" button sends the bot out.

3. "Feedback History" tab — full view of every rejection reason recorded so far.
   Shows learning signals (aggregated patterns) at the top.
"""

from __future__ import annotations

import logging
import threading
from datetime import timedelta

import streamlit as st

from app.db.repository import (
    MISMATCH_CATEGORIES,
    get_all_feedback,
    get_all_jobs,
    get_feedback_for_job,
    get_learning_context,
    get_rejection_patterns,
    mark_job_expired,
    save_feedback,
    update_job_review,
)
from app.core.job_searcher import REVIEW_APPROVED, REVIEW_PENDING, REVIEW_REJECTED
from app.ui.easy_apply_review_panel import render_easy_apply_review_panel

logger = logging.getLogger(__name__)


# ── Score badge colours ───────────────────────────────────────────────────────

def _score_badge(score: int) -> str:
    if score >= 75:
        return f":green[**{score}/100**]"
    if score >= 50:
        return f":orange[**{score}/100**]"
    return f":red[**{score}/100**]"


def _status_chip(status: str) -> str:
    return {
        REVIEW_PENDING: "⬜ Pending",
        REVIEW_APPROVED: "✅ Approved",
        REVIEW_REJECTED: "❌ Rejected",
    }.get(status, status)


# ── Feedback panel (shown inline when a job is rejected) ─────────────────────

def _feedback_panel(job_id: int, job_title: str, company: str) -> None:
    """Render the mismatch feedback form for a single job."""
    with st.form(key=f"feedback_{job_id}", clear_on_submit=True):
        st.markdown(f"**Why doesn't _{job_title}_ at _{company}_ match?**")
        st.caption("Select all that apply, then add your own explanation.")

        selected_cats = st.multiselect(
            "Mismatch categories",
            options=MISMATCH_CATEGORIES,
            key=f"cats_{job_id}",
        )

        free_text = st.text_area(
            "Tell the app in your own words (optional)",
            placeholder=(
                "e.g. 'This role is individual contributor, I need a people-manager position' "
                "or 'Company requires on-site in Dallas, I only want remote'"
            ),
            height=90,
            key=f"ft_{job_id}",
        )

        col_save, col_cancel = st.columns(2)
        save_clicked = col_save.form_submit_button(
            "💾 Save Feedback", use_container_width=True, type="primary"
        )
        col_cancel.form_submit_button(
            "Cancel", use_container_width=True
        )

    if save_clicked:
        if not selected_cats and not free_text.strip():
            st.warning("Please select at least one category or enter an explanation.")
        else:
            save_feedback(job_id, selected_cats, free_text, sentiment="negative")
            st.session_state.pop(f"show_feedback_{job_id}", None)
            st.success("Feedback saved — the app will learn from this!")
            st.rerun()


# ── Discovered jobs tab ───────────────────────────────────────────────────────

def _render_discovered(jobs: list[dict], filter_status: str, min_score: int) -> None:
    filtered = [
        j for j in jobs
        if (filter_status == "All" or j["review_status"] == filter_status)
        and j["match_score"] >= min_score
    ]

    if not filtered:
        st.info("No jobs match the current filters.")
        return

    for job in filtered:
        job_id: int = job["id"]

        with st.container(border=True):
            col_title, col_score, col_status, col_actions = st.columns(
                [4, 1.5, 1.5, 3], vertical_alignment="center"
            )

            col_title.markdown(
                f"**[{job['title']}]({job['url'] or '#'})** — {job['company']}\n\n"
                f"📍 {job['location'] or 'N/A'} &nbsp;|&nbsp; 🏢 {job['platform']}"
            )
            col_score.markdown(_score_badge(job["match_score"]))
            col_status.markdown(_status_chip(job["review_status"]))

            with col_actions:
                btn_col1, btn_col2, btn_col3 = st.columns(3)

                # Approve
                if btn_col1.button("✅", key=f"approve_{job_id}", help="Approve this job"):
                    update_job_review(job_id, REVIEW_APPROVED)
                    st.session_state.pop(f"show_feedback_{job_id}", None)
                    st.rerun()

                # Reject + feedback
                if btn_col2.button("❌", key=f"reject_{job_id}", help="Reject + give feedback"):
                    update_job_review(job_id, REVIEW_REJECTED)
                    st.session_state[f"show_feedback_{job_id}"] = True
                    st.rerun()

                # Expand description
                if btn_col3.button("📄", key=f"desc_{job_id}", help="View description"):
                    key = f"show_desc_{job_id}"
                    st.session_state[key] = not st.session_state.get(key, False)

            # Description expander
            if st.session_state.get(f"show_desc_{job_id}"):
                desc = job.get("description") or "No description available."
                with st.expander("Job Description", expanded=True):
                    st.markdown(desc[:3000])
                    if job.get("match_reasoning"):
                        st.info(f"**AI Reasoning:** {job['match_reasoning']}")

            # Existing feedback for this job
            prior = get_feedback_for_job(job_id)
            if prior:
                latest = prior[0]
                cats = ", ".join(latest["categories"]) if latest["categories"] else "—"
                st.caption(f"💬 Feedback: {cats}" + (f" | {latest['free_text'][:80]}" if latest["free_text"] else ""))

            # Inline feedback form (shown after rejection or on demand)
            if st.session_state.get(f"show_feedback_{job_id}"):
                _feedback_panel(job_id, job["title"], job["company"])


# ── Apply queue tab ───────────────────────────────────────────────────────────

@st.fragment(run_every=timedelta(seconds=5))
def _apply_queue_fragment() -> None:
    """Auto-polling wrapper so the apply queue refreshes from DB every 5s."""
    _render_apply_queue()


def _render_apply_queue(_jobs_unused: list[dict] | None = None) -> None:
    # Always re-read from DB so expired/applied changes from the background
    # thread are reflected immediately on auto-poll reruns.
    jobs = get_all_jobs(limit=200)
    approved = [
        j for j in jobs
        if j["review_status"] == REVIEW_APPROVED and not j["applied"] and not j.get("expired")
    ]
    already_applied = [j for j in jobs if j["applied"]]
    expired_jobs = [j for j in jobs if j.get("expired")]

    if not approved:
        st.info("No approved jobs waiting to be applied to.")
    else:
        st.caption(
            "🧪 **Learning mode** — select one or a few jobs to test Easy Apply "
            "before committing to the full queue."
        )

        review_llm_plan = st.checkbox(
            "Pause and review Easy Apply LLM plan",
            value=st.session_state.get("review_llm_plan", False),
            key="review_llm_plan_apply_queue",
            help=(
                "For LinkedIn Easy Apply, save each modal snapshot and its LLM "
                "plan, then wait for an approve/reject decision before "
                "continuing."
            ),
        )
        st.session_state["review_llm_plan"] = review_llm_plan
        if review_llm_plan:
            st.caption(
                "Review artifacts are written under logs/ as step JSON, HTML, "
                "PNG, and *_plan.json files."
            )

        # Per-job checkboxes with job details
        selected_ids: list[int] = []
        for job in approved:
            col_chk, col_info = st.columns([0.5, 9.5])
            checked = col_chk.checkbox(
                "",
                value=False,
                key=f"select_apply_{job['id']}",
                label_visibility="collapsed",
            )
            col_info.markdown(
                f"**[{job['title']}]({job['url'] or '#'})** — {job['company']}  \n"
                f"📍 {job['location'] or 'N/A'} &nbsp;|&nbsp; "
                f"🏢 {job['platform'].title()} &nbsp;|&nbsp; "
                f"{_score_badge(job['match_score'])}"
            )
            if checked:
                selected_ids.append(job["id"])

        n_selected = len(selected_ids)
        col_sel_all, col_apply = st.columns([3, 7])
        if col_sel_all.button("☑️ Select All", use_container_width=True):
            for job in approved:
                st.session_state[f"select_apply_{job['id']}"] = True
            st.rerun()

        apply_label = (
            f"🚀 Apply to {n_selected} Selected Job(s)"
            if n_selected
            else "🚀 Apply (select jobs above)"
        )
        if col_apply.button(
            apply_label,
            type="primary",
            disabled=n_selected == 0,
            use_container_width=True,
        ):
            selected_jobs = [j for j in approved if j["id"] in selected_ids]
            _run_apply(selected_jobs)

    if already_applied:
        st.divider()
        st.subheader(f"Applied ({len(already_applied)})")
        for job in already_applied:
            cl_icon = "✉️" if job["cover_letter_submitted"] else ""
            st.markdown(
                f"- ✅ **{job['title']}** — {job['company']} {cl_icon} "
                f"| applied: {job['applied_at'] or 'unknown'}"
            )

    if expired_jobs:
        st.divider()
        st.subheader(f"⏳ Expired ({len(expired_jobs)})")
        st.caption("These jobs are no longer accepting applications.")
        for job in expired_jobs:
            st.markdown(
                f"- ⏳ **{job['title']}** — {job['company']} "
                f"| expired: {job.get('expired_at') or 'unknown'}"
            )


def _run_apply(approved_jobs: list[dict]) -> None:
    """Kick off apply_approved_jobs() for DB-stored approved jobs."""
    from app.core.job_searcher import JobResult, apply_approved_jobs
    from app.db.repository import mark_job_applied

    config = _build_config()

    if config.review_llm_plan:
        thread = threading.Thread(
            target=_run_apply_background,
            args=(approved_jobs, config),
            daemon=True,
        )
        thread.start()
        st.session_state["apply_review_worker_running"] = True
        st.info(
            "Background apply started. Review each pending Easy Apply step "
            "below to approve or reject the bot's next action."
        )
        return

    # Reconstruct minimal JobResult list from DB rows
    results = [
        JobResult(
            title=j["title"],
            company=j["company"],
            location=j["location"] or "",
            url=j["url"] or "",
            platform=j["platform"],
            description=j["description"] or "",
            review_status=REVIEW_APPROVED,
        )
        for j in approved_jobs
    ]

    with st.status("🚀 Applying to approved jobs…", expanded=True) as status:
        applied_count = 0
        errors = []
        for idx, (result, db_row) in enumerate(zip(results, approved_jobs), 1):
            label = f"{result.title} @ {result.company}"
            st.write(f"[{idx}/{len(results)}] 🔍 **{label}**")
            try:
                from app.automation.registry import get_bot_class
                bot_class = get_bot_class(result.platform)
                if bot_class is None:
                    st.write(f"  ❌ No bot for platform '{result.platform}'")
                    errors.append(label)
                    continue
                with bot_class() as bot:
                    st.write(f"  🔐 Logging in to {result.platform.title()}…")
                    bot.login()
                    st.write(f"  📝 Running Easy Apply…")
                    applied, cl = bot.apply_to_url(result.url, config)
                    result.applied = applied
                    result.cover_letter_submitted = cl
                    if getattr(bot, '_last_apply_expired', False):
                        st.write("  ⏳ Job expired — no longer accepting applications.")
                        mark_job_expired(db_row["id"])
                    elif getattr(bot, '_last_apply_not_easy_apply', False):
                        st.write("  ⏭️ Skipped — not an Easy Apply job. Moving to next.")
                    elif applied:
                        applied_count += 1
                        cl_note = " (+ cover letter)" if cl else ""
                        st.write(f"  ✅ Applied!{cl_note}")
                        mark_job_applied(db_row["id"], cl)
                    else:
                        st.write("  ⚠️ Could not complete Easy Apply (multi-step or external form).")
                        errors.append(label)
            except Exception as exc:
                st.write(f"  ❌ Error: {exc}")
                errors.append(label)

        if applied_count == len(results):
            status.update(label=f"✅ Applied to all {applied_count} job(s)!", state="complete", expanded=False)
        elif applied_count:
            status.update(label=f"⚠️ Applied to {applied_count}/{len(results)} job(s)", state="complete", expanded=False)
        else:
            status.update(label="❌ No applications submitted", state="error", expanded=True)

    st.rerun()


def _run_apply_background(approved_jobs: list[dict], config) -> None:
    """Run selected applications in a background thread for step review."""
    from app.db.repository import mark_job_applied, mark_job_expired as _mark_expired
    from app.automation.registry import get_bot_class

    for db_row in approved_jobs:
        platform = str(db_row.get("platform") or "")
        bot_class = get_bot_class(platform)
        if bot_class is None:
            logger.warning("No bot for platform %s", platform)
            continue
        try:
            with bot_class() as bot:
                bot.login()
                applied, cl = bot.apply_to_url(db_row.get("url") or "", config)
                if getattr(bot, '_last_apply_expired', False):
                    logger.info("Job %s expired — marking in DB.", db_row.get("id"))
                    _mark_expired(db_row["id"])
                elif getattr(bot, '_last_apply_not_easy_apply', False):
                    logger.info("Job %s is not Easy Apply — skipping.", db_row.get("id"))
                elif applied:
                    mark_job_applied(db_row["id"], cl)
        except Exception:
            logger.exception(
                "Background apply failed for job %s — continuing with next job",
                db_row.get("id"),
            )


# ── Feedback history tab ──────────────────────────────────────────────────────

def _render_history() -> None:
    # Learning signals summary
    patterns = get_rejection_patterns()
    if patterns:
        st.subheader("📊 What the App Has Learned")
        st.caption(
            "These patterns are automatically injected into the AI scoring prompt "
            "to improve future job matching."
        )
        for p in patterns[:10]:
            freq = p["frequency"]
            bar_len = min(int(freq * 10), 100)
            st.markdown(
                f"**{p['description']}** — flagged {freq}x  \n"
                f"`{'█' * max(bar_len // 10, 1)}{'░' * (10 - max(bar_len // 10, 1))}`"
            )
    else:
        st.info("No rejection patterns recorded yet. Reject some jobs with feedback to start learning!")

    st.divider()

    # Raw feedback history
    history = get_all_feedback(limit=100)
    if not history:
        st.caption("No feedback has been recorded yet.")
        return

    st.subheader(f"Feedback History ({len(history)} entries)")
    for f in history:
        cats = ", ".join(f["categories"]) if f["categories"] else "No categories"
        st.markdown(
            f"**{f['title']}** @ {f['company']} ({f['platform']})  \n"
            f"📂 _{cats}_  \n"
            + (f"💬 {f['free_text']}" if f.get("free_text") else "")
            + f"  \n<small>{f['created_at']}</small>",
            unsafe_allow_html=True,
        )


# ── Helper: build JobSearchConfig from session state ─────────────────────────

def _build_config():
    from app.core.job_searcher import JobSearchConfig
    from app.db.repository import get_all_platforms, get_application_profile

    cl_active = st.session_state.get("cover_letter_active", False)
    cl_text = st.session_state.get("cover_letter_text", "")
    enabled = st.session_state.get(
        "enabled_platforms",
        [p["name"] for p in get_all_platforms() if p.get("enabled", 1)],
    )
    return JobSearchConfig(
        job_title=st.session_state.get("job_title", ""),
        location=st.session_state.get("job_location", ""),
        keywords=st.session_state.get("job_keywords", []),
        experience_level=st.session_state.get("job_experience", "Any"),
        enabled_platforms=enabled,
        platform_credentials={},
        resume_data=st.session_state.get("resume_data", {}),
        search_intent=st.session_state.get("search_intent", ""),
        cover_letter_enabled=cl_active and bool(cl_text),
        cover_letter_text=cl_text,
        application_profile=get_application_profile(),
        review_llm_plan=st.session_state.get("review_llm_plan", False),
    )


def render() -> None:
    st.header("🔎 Job Review")
    st.markdown(
        "Review the jobs the bot discovered. **Approve** the ones you want it to apply to, "
        "**Reject** the mismatches and tell the app *why* — it will learn over time."
    )

    # Load jobs from DB (always up-to-date, survives page reloads)
    jobs = get_all_jobs(limit=200)

    # ── Stats bar ──────────────────────────────────────────────────────────────
    total = len(jobs)
    pending = sum(1 for j in jobs if j["review_status"] == REVIEW_PENDING)
    approved = sum(1 for j in jobs if j["review_status"] == REVIEW_APPROVED)
    rejected = sum(1 for j in jobs if j["review_status"] == REVIEW_REJECTED)
    applied = sum(1 for j in jobs if j["applied"])

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Total Found", total)
    m2.metric("Pending Review", pending)
    m3.metric("Approved", approved)
    m4.metric("Rejected", rejected)
    m5.metric("Applied", applied)

    st.divider()

    # ── Learning context notice ────────────────────────────────────────────────
    lc = get_learning_context()
    if lc:
        with st.expander("🧠 Active Learning Context (injected into AI scoring)", expanded=False):
            st.code(lc, language="")

    # ── Tabs ──────────────────────────────────────────────────────────────────
    tab_discover, tab_queue, tab_history = st.tabs(
        ["🔍 Discovered Jobs", "🚀 Apply Queue", "📚 Feedback History"]
    )

    with tab_discover:
        if not jobs:
            st.info(
                "No jobs discovered yet. Go to **Job Search** and click "
                "**Discover Jobs (Preview)** to start."
            )
        else:
            col_f1, col_f2 = st.columns([2, 2])
            with col_f1:
                filter_status = st.selectbox(
                    "Filter by status",
                    ["All", "Pending", "Approved", "Rejected"],
                )
            with col_f2:
                min_score = st.slider("Minimum match score", 0, 100, 0, 5)

            status_map = {
                "All": "All",
                "Pending": REVIEW_PENDING,
                "Approved": REVIEW_APPROVED,
                "Rejected": REVIEW_REJECTED,
            }
            _render_discovered(jobs, status_map[filter_status], min_score)

    with tab_queue:
        render_easy_apply_review_panel()
        st.divider()
        # Auto-poll so expired / applied changes from the background thread
        # are reflected within a few seconds.
        _apply_queue_fragment()

    with tab_history:
        _render_history()
