"""
app/ui/pages/learning.py — Learning Dashboard page.

Shows how the bot is learning over time: field types discovered, buttons
recognised, auto-fill success, wizard decisions accumulated, and an
overall learning score.
"""

import streamlit as st

from app.core.wizard_decisions import get_all_decisions
from app.db.repository import get_learning_stats


def _compute_score(stats: dict, decisions: list) -> int:
    """Compute a 0-100 learning score from event volume and decision coverage.

    The score rewards:
      - Total events recorded (breadth of exposure)
      - Unique element labels seen (diversity)
      - Wizard decisions stored (screens the bot can auto-handle)
      - User-sourced events (human feedback loops)
    """
    total = stats.get("total_events", 0)
    unique = stats.get("unique_labels", 0)
    n_decisions = len(decisions)
    user_events = stats.get("by_source", {}).get("user", 0)

    # Each factor contributes part of the score (max 25 each)
    events_pts = min(25, int(total / 4))          # 100 events → 25
    unique_pts = min(25, int(unique / 2))          # 50 unique → 25
    decisions_pts = min(25, n_decisions * 5)        # 5 decisions → 25
    user_pts = min(25, user_events * 3)             # ~8 user events → 25

    return min(100, events_pts + unique_pts + decisions_pts + user_pts)


def render() -> None:
    st.header("🧠 Learning Dashboard")
    st.markdown(
        "Track how the bot is learning over time — recognising fields, "
        "understanding buttons, replaying wizard decisions, and building "
        "confidence through user feedback."
    )

    stats = get_learning_stats()
    decisions = get_all_decisions()
    score = _compute_score(stats, decisions)

    # ── Score Banner ─────────────────────────────────────────────────────
    st.divider()
    col_score, col_total, col_unique, col_decisions = st.columns(4)
    col_score.metric("🏆 Learning Score", f"{score} / 100")
    col_total.metric("📊 Total Events", stats.get("total_events", 0))
    col_unique.metric("🏷️ Unique Labels", stats.get("unique_labels", 0))
    col_decisions.metric("🧩 Wizard Decisions", len(decisions))

    if score < 20:
        st.info("🌱 **Getting Started** — the bot is still discovering its first screens and fields.")
    elif score < 50:
        st.info("📈 **Growing** — the bot is building knowledge. Keep running applications to improve.")
    elif score < 80:
        st.success("🚀 **Proficient** — the bot can handle many common screens automatically.")
    else:
        st.success("🎯 **Expert** — the bot has strong coverage and can auto-handle most scenarios.")

    st.divider()

    # ── Breakdown Charts ─────────────────────────────────────────────────
    col_left, col_right = st.columns(2)

    with col_left:
        st.subheader("Events by Type")
        by_type = stats.get("by_type", {})
        if by_type:
            for etype, cnt in by_type.items():
                st.markdown(f"- **{etype}**: {cnt}")
        else:
            st.caption("No events recorded yet.")

    with col_right:
        st.subheader("Events by Source")
        by_source = stats.get("by_source", {})
        if by_source:
            for src, cnt in by_source.items():
                label = {"bot": "🤖 Bot", "user": "👤 User", "llm": "🧠 LLM", "auto": "⚡ Auto"}.get(src, src)
                st.markdown(f"- **{label}**: {cnt}")
        else:
            st.caption("No events recorded yet.")

    st.divider()

    col_cat, col_plat = st.columns(2)

    with col_cat:
        st.subheader("Fields by Category")
        by_cat = stats.get("by_category", {})
        if by_cat:
            for cat, cnt in by_cat.items():
                icon = {
                    "text_input": "📝", "select": "📋", "radio": "🔘",
                    "checkbox": "☑️", "button": "🔲", "screen": "🖥️",
                }.get(cat, "•")
                st.markdown(f"- {icon} **{cat}**: {cnt}")
        else:
            st.caption("No field data yet.")

    with col_plat:
        st.subheader("Events by Platform")
        by_plat = stats.get("by_platform", {})
        if by_plat:
            for plat, cnt in by_plat.items():
                st.markdown(f"- **{plat}**: {cnt}")
        else:
            st.caption("No platform data yet.")

    # ── Wizard Decisions ─────────────────────────────────────────────────
    st.divider()
    st.subheader("🧩 Learned Wizard Decisions")
    if decisions:
        st.markdown(
            f"The bot has learned **{len(decisions)}** unique screen layout(s) "
            f"and can auto-replay them."
        )
        for d in decisions:
            title = d.get("modal_title") or d.get("screen_summary") or d.get("fingerprint", "")
            btn = (d.get("action") or {}).get("button", "—")
            used = d.get("used_count", 0)
            source = d.get("source", "unknown")
            n_fields = len(d.get("field_labels") or [])
            with st.expander(
                f"**{title}** — button: `{btn}` | used {used}× | {n_fields} fields | source: {source}"
            ):
                st.json(d)
    else:
        st.info("No wizard decisions recorded yet. Start applying to build the decision store.")

    # ── Recent Events ────────────────────────────────────────────────────
    st.divider()
    st.subheader("📋 Recent Learning Events")
    recent = stats.get("recent", [])
    if recent:
        for ev in recent:
            ts = ev.get("created_at", "")
            etype = ev.get("event_type", "")
            cat = ev.get("category") or ""
            label = ev.get("element_label") or ""
            detail = ev.get("detail") or ""
            src = ev.get("source") or ""
            st.text(f"[{ts}] {etype:20s} | {cat:12s} | {label[:60]:60s} | {detail[:40]} ({src})")
    else:
        st.info("No learning events yet. Events are recorded during job applications.")
