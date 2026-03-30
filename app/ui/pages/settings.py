"""
app/ui/pages/settings.py — App & credential settings page.

Credentials are NOT stored in session state as plain text across restarts.
They are read from the environment / .env file at startup.
This page lets users verify and (in dev mode) override them for the session.

Platform sections are rendered dynamically from the bot registry — adding a
new job site bot automatically adds its credential section here.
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

    # ── Platform credentials (dynamic — driven by the bot registry) ───────────
    st.subheader("🌐 Job Site Credentials")
    st.caption(
        "Each registered job site appears below. "
        "Adding a new bot module automatically adds its section here."
    )

    from app.automation.registry import registered_platforms
    from app.db.repository import sync_platforms, get_all_platforms, set_platform_enabled

    platforms = registered_platforms()

    # Ensure the DB is in sync with currently registered bots
    sync_platforms(platforms)
    db_platforms = {p["name"]: p for p in get_all_platforms()}

    for platform in platforms:
        pname = platform["name"]
        plabel = platform["label"]
        purl = platform["url"]
        db_row = db_platforms.get(pname, {})

        with st.expander(f"{'✅' if db_row.get('enabled', 1) else '⏸️'} {plabel}"):
            # Enable / disable toggle
            currently_enabled = bool(db_row.get("enabled", 1))
            new_enabled = st.toggle(
                f"Enable {plabel}",
                value=currently_enabled,
                key=f"toggle_{pname}",
            )
            if new_enabled != currently_enabled:
                set_platform_enabled(pname, new_enabled)
                st.rerun()

            st.caption(f"🔗 {purl}")
            st.markdown("**Credentials** (leave blank to use environment variables)")

            field_values: dict[str, str] = {}
            for cf in platform["credential_fields"]:
                fkey = cf["key"]
                session_key = f"{pname}_{fkey}"
                env_key = f"{pname.upper()}_{fkey.upper()}"
                # Priority: session state > env var
                import os
                default_val = st.session_state.get(
                    session_key, os.environ.get(env_key, "")
                )
                field_values[fkey] = st.text_input(
                    cf["label"],
                    value=default_val,
                    type=cf.get("type", "text"),   # type: ignore[arg-type]
                    key=f"field_{pname}_{fkey}",
                    help=f"Environment variable: {env_key}",
                )

            if st.button(f"Save {plabel} Credentials", key=f"save_{pname}"):
                for fkey, val in field_values.items():
                    st.session_state[f"{pname}_{fkey}"] = val
                st.success(f"✅ {plabel} credentials saved for this session.")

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
