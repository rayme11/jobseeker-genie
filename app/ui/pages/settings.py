"""
app/ui/pages/settings.py — App & credential settings page.

Credentials are NOT stored in session state as plain text across restarts.
They are read from the environment / .env file at startup.
This page lets users verify and (in dev mode) override them for the session.
"""

import streamlit as st

from app.config import settings


def render() -> None:
    st.header("⚙️ Settings")
    st.markdown(
        "Configure your credentials and app-level options. "
        "For production use, set these as environment variables or in a `.env` file. "
        "Values entered here override the environment for the current session only."
    )

    # ── OpenAI ───────────────────────────────────────────────────────────────
    with st.expander("🤖 OpenAI", expanded=True):
        st.markdown(
            "Used to parse your resume, match job descriptions, and customize cover letters."
        )
        openai_key = st.text_input(
            "OpenAI API Key",
            value=st.session_state.get("openai_api_key", settings.openai_api_key),
            type="password",
            help="sk-... — Get yours at https://platform.openai.com/api-keys",
        )
        openai_model = st.selectbox(
            "Model",
            options=["gpt-4o-mini", "gpt-4o", "gpt-3.5-turbo"],
            index=["gpt-4o-mini", "gpt-4o", "gpt-3.5-turbo"].index(
                st.session_state.get("openai_model", settings.openai_model)
            ),
        )
        if st.button("Save OpenAI Settings"):
            st.session_state["openai_api_key"] = openai_key
            st.session_state["openai_model"] = openai_model
            st.success("✅ OpenAI settings saved for this session.")

    # ── LinkedIn ─────────────────────────────────────────────────────────────
    with st.expander("💼 LinkedIn"):
        col1, col2 = st.columns(2)
        with col1:
            li_email = st.text_input(
                "LinkedIn Email",
                value=st.session_state.get("linkedin_email", settings.linkedin_email),
            )
        with col2:
            li_pw = st.text_input(
                "LinkedIn Password",
                value=st.session_state.get("linkedin_password", ""),
                type="password",
            )
        if st.button("Save LinkedIn Credentials"):
            st.session_state["linkedin_email"] = li_email
            st.session_state["linkedin_password"] = li_pw
            st.success("✅ LinkedIn credentials saved for this session.")

    # ── Dice ─────────────────────────────────────────────────────────────────
    with st.expander("🎲 Dice"):
        col3, col4 = st.columns(2)
        with col3:
            dice_email = st.text_input(
                "Dice Email",
                value=st.session_state.get("dice_email", settings.dice_email),
            )
        with col4:
            dice_pw = st.text_input(
                "Dice Password",
                value=st.session_state.get("dice_password", ""),
                type="password",
            )
        if st.button("Save Dice Credentials"):
            st.session_state["dice_email"] = dice_email
            st.session_state["dice_password"] = dice_pw
            st.success("✅ Dice credentials saved for this session.")

    # ── Playwright ───────────────────────────────────────────────────────────
    with st.expander("🎭 Playwright / Browser"):
        headless = st.toggle(
            "Run browser in headless mode",
            value=st.session_state.get("playwright_headless", settings.playwright_headless),
            help="Disable during debugging to watch the browser in real time.",
        )
        slow_mo = st.slider(
            "Slow-motion delay (ms between actions)",
            min_value=0,
            max_value=2000,
            value=st.session_state.get("playwright_slow_mo", settings.playwright_slow_mo),
            step=100,
        )
        if st.button("Save Browser Settings"):
            st.session_state["playwright_headless"] = headless
            st.session_state["playwright_slow_mo"] = slow_mo
            st.success("✅ Browser settings saved for this session.")

    st.divider()
    st.caption(
        "💡 **Tip:** Set all values permanently in a `.env` file (see `.env.example`). "
        "This avoids re-entering credentials after every restart."
    )
