"""Streamlit UI for interactive Easy Apply wizard step review.

When the bot pauses on a wizard step the panel shows:
- a screenshot of the current modal
- every detected field (with profile / LLM pre-fill and an editable override)
- every detected button as a clickable action
- any previously-learned action for the same screen layout

The user picks the button to click and optionally adjusts field values.
The decision is recorded in the wizard decision store so the system can auto-
replay the same action when it encounters the same screen layout again.
"""

from __future__ import annotations

import os
from datetime import timedelta

import streamlit as st

from app.core.easy_apply_review import (
    get_pending_review_request,
    list_review_requests,
    set_review_decision,
)
from app.core.wizard_decisions import (
    get_all_decisions,
    record_decision,
)


def render_easy_apply_review_panel() -> None:
    """Entry point — wraps the real panel in an auto-polling fragment."""
    _auto_polling_panel()


@st.fragment(run_every=timedelta(seconds=3))
def _auto_polling_panel() -> None:
    """Auto-refreshing fragment that checks for pending reviews every 3s."""
    _render_panel()


def _render_panel() -> None:
    """Core review panel rendering logic."""
    st.subheader("🛂 Easy Apply Step Review")
    pending = get_pending_review_request()

    if not pending:
        st.caption("No Easy Apply step is currently waiting for your decision.")
        _render_learned_decisions()
        return

    st.warning("The bot has paused and is waiting for you to choose the next action.")

    step = pending.get("step", "?")
    snapshot = pending.get("snapshot") or {}
    plan = pending.get("plan") or {}
    available_buttons = pending.get("available_buttons") or []
    available_fields = pending.get("available_fields") or []
    learned = pending.get("learned_action")
    fp = pending.get("screen_fingerprint", "")

    st.caption(
        f"Step {step} | Platform: {pending.get('platform', '?')} | "
        f"Fingerprint: {fp[:12]}…"
    )

    # ── Screenshot ──────────────────────────────────────────────────────
    png_path = snapshot.get("png_path", "")
    if png_path and os.path.exists(png_path):
        with st.expander("📸 Screenshot", expanded=True):
            st.image(png_path, use_container_width=True)

    # ── Modal info ──────────────────────────────────────────────────────
    modal_title = snapshot.get("modal_title") or "Unknown"
    progress = snapshot.get("progress_text", "")
    st.markdown(f"**Modal:** {modal_title}")
    if progress:
        st.caption(f"Progress: {progress}")

    # ── AI suggestion ───────────────────────────────────────────────────
    summary = str(plan.get("summary") or "")
    primary_button = str(plan.get("primary_button") or "")
    confidence = str(plan.get("confidence") or "")
    if summary:
        st.info(f"💡 **AI suggestion:** {summary}")
    if primary_button:
        st.markdown(
            f"AI recommends clicking **{primary_button}** "
            f"({confidence or 'unknown'} confidence)"
        )

    # ── Learned-action hint ─────────────────────────────────────────────
    if learned:
        learned_btn = (learned.get("action") or {}).get("button", "")
        used_count = learned.get("used_count", 0)
        st.success(
            f"🧠 **Learned action:** Click **{learned_btn}** "
            f"(based on {used_count} previous use(s) of this screen layout)"
        )

    # ── Fields ──────────────────────────────────────────────────────────
    if available_fields:
        st.markdown("---")
        st.markdown("**📝 Detected Fields**")
        for fidx, field in enumerate(available_fields):
            label = field.get("label", "")
            if not label.strip():
                continue
            required = field.get("required", False)
            current = field.get("current_value", "")
            llm_sug = field.get("llm_suggestion", "")
            profile_ans = field.get("profile_answer", "")
            req_mark = " *(required)*" if required else ""

            help_parts = []
            if current:
                help_parts.append(f"Current: {current}")
            if profile_ans:
                help_parts.append(f"Profile: {profile_ans}")
            if llm_sug:
                help_parts.append(f"AI: {llm_sug}")
            help_text = " | ".join(help_parts) if help_parts else None

            default_val = profile_ans or llm_sug or current or ""
            widget_key = f"field_{pending['id']}_{fidx}_{label}"

            if field.get("type") == "radiogroup" and field.get("options"):
                opts = [o.get("text", "") for o in field["options"] if o.get("text", "").strip()]
                if opts:
                    idx = 0
                    if default_val:
                        for i, opt in enumerate(opts):
                            if default_val.lower() == opt.lower():
                                idx = i
                                break
                    st.radio(
                        f"{label}{req_mark}",
                        options=opts,
                        index=idx,
                        key=widget_key,
                        help=help_text,
                    )
            elif field.get("options"):
                opts = [o.get("text", "") for o in field["options"] if o.get("text", "").strip()]
                if opts:
                    idx = 0
                    if default_val:
                        for i, opt in enumerate(opts):
                            if default_val.lower() in opt.lower():
                                idx = i
                                break
                    st.selectbox(
                        f"{label}{req_mark}",
                        options=opts,
                        index=idx,
                        key=widget_key,
                        help=help_text,
                    )
            else:
                st.text_input(
                    f"{label}{req_mark}",
                    value=default_val,
                    key=widget_key,
                    help=help_text,
                )

    # ── Action buttons ──────────────────────────────────────────────────
    st.markdown("---")
    st.markdown("**🔘 Choose an Action**")

    if available_buttons:
        btns = [b for b in available_buttons if not b.get("disabled", False) and b.get("text", "").strip()]
        if btns:
            cols = st.columns(min(len(btns), 3))
            for i, btn_info in enumerate(btns):
                btn_text = btn_info["text"]
                is_primary = btn_text.strip().lower() == primary_button.strip().lower()
                col = cols[i % len(cols)]
                if col.button(
                    f"▶ {btn_text}" + (" ⭐" if is_primary else ""),
                    key=f"action_{pending['id']}_{i}_{btn_text}",
                    type="primary" if is_primary else "secondary",
                    use_container_width=True,
                ):
                    overrides = _collect_field_overrides(pending["id"], available_fields)
                    set_review_decision(
                        pending["id"],
                        "approved",
                        chosen_button=btn_text,
                        field_overrides=overrides,
                    )
                    record_decision(
                        fingerprint=fp,
                        screen_summary=summary or modal_title,
                        modal_title=str(snapshot.get("modal_title", "")),
                        field_labels=[f.get("label", "") for f in available_fields],
                        button_labels=[b.get("text", "") for b in available_buttons],
                        action_type="click_button",
                        chosen_button=btn_text,
                        field_overrides=overrides if overrides else None,
                        source="user",
                        platform=pending.get("platform", ""),
                    )
                    st.rerun()
    else:
        st.caption("No interactive buttons detected in the modal.")

    # Abort
    st.markdown("")
    if st.button("🛑 Abort Application", key=f"abort_{pending['id']}", use_container_width=True):
        set_review_decision(pending["id"], "rejected")
        st.rerun()

    # Refresh
    st.button("🔄 Refresh", key=f"refresh_{pending['id']}", use_container_width=True)

    # ── Visible modal text ──────────────────────────────────────────────
    if snapshot.get("text"):
        with st.expander("📄 Full visible modal text", expanded=False):
            st.text(str(snapshot["text"])[:4000])

    _render_recent_reviews()
    _render_learned_decisions()


# ── Helpers ────────────────────────────────────────────────────────────────

def _collect_field_overrides(
    request_id: str,
    available_fields: list[dict],
) -> dict[str, str]:
    """Read back field overrides that the user may have edited."""
    overrides: dict[str, str] = {}
    for fidx, field in enumerate(available_fields):
        label = field.get("label", "")
        if not label.strip():
            continue
        key = f"field_{request_id}_{fidx}_{label}"
        val = st.session_state.get(key, "")
        if val:
            overrides[label] = str(val)
    return overrides


def _render_recent_reviews() -> None:
    recent = list_review_requests(limit=5)
    if not recent:
        return
    with st.expander("📋 Recent step reviews", expanded=False):
        for item in recent:
            chosen = item.get("chosen_button", "")
            st.caption(
                f"{item.get('created_at', '')} | {item.get('platform', '')} | "
                f"step {item.get('step', '?')} | {item.get('status', '')}"
                + (f" | clicked: {chosen}" if chosen else "")
            )


def _render_learned_decisions() -> None:
    decisions = get_all_decisions()
    if not decisions:
        return
    with st.expander(f"🧠 Learned Decisions ({len(decisions)})", expanded=False):
        for d in decisions[:15]:
            btn = (d.get("action") or {}).get("button", "?")
            st.caption(
                f"**{d.get('modal_title', 'Unknown')}** → click **{btn}** "
                f"| used {d.get('used_count', 0)}x | source: {d.get('source', '?')} "
                f"| fp: {d.get('fingerprint', '')[:12]}…"
            )