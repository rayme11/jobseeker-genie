"""
app/ui/pages/settings.py — App settings page.

All credentials are read exclusively from the .env file / environment variables.
This page shows configuration status and lets users enable/disable platforms.
"""

import streamlit as st

from app.config import settings


def render() -> None:
    st.header("⚙️ Settings")
    st.info(
        "🔒 **Credentials are managed via the `.env` file only.** "
        "Edit `.env` in the project root and restart the app to apply changes. "
        "This keeps secrets out of the UI and out of version control."
    )

    # ── OpenAI status ─────────────────────────────────────────────────────────
    st.subheader("🤖 OpenAI")
    if settings.openai_api_key:
        st.success(f"✅ API key configured — model: `{settings.openai_model}`")
    else:
        st.error(
            "❌ `OPENAI_API_KEY` not set. "
            "Add it to your `.env` file and restart the app."
        )

    # ── Platform credentials & enable/disable ─────────────────────────────────
    st.subheader("🌐 Job Site Platforms")
    st.caption(
        "Each registered job site appears below. "
        "Toggle platforms on/off here; set credentials in `.env`."
    )

    from app.automation.registry import registered_platforms
    from app.db.repository import sync_platforms, get_all_platforms, set_platform_enabled
    from app.config import settings as _s

    platforms = registered_platforms()
    sync_platforms(platforms)
    db_platforms = {p["name"]: p for p in get_all_platforms()}

    for platform in platforms:
        pname = platform["name"]
        plabel = platform["label"]
        purl = platform["url"]
        db_row = db_platforms.get(pname, {})

        with st.expander(f"{'✅' if db_row.get('enabled', 1) else '⏸️'} {plabel}"):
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

            # Show read-only credential status from settings/env
            st.markdown("**Credential status** *(set in `.env` — not editable here)*")
            for cf in platform["credential_fields"]:
                fkey = cf["key"]
                env_key = f"{pname.upper()}_{fkey.upper()}"
                val = getattr(_s, f"{pname}_{fkey}", "")
                if val:
                    st.markdown(f"- `{env_key}`: ✅ configured")
                else:
                    st.markdown(f"- `{env_key}`: ❌ **not set** — add to `.env`")

    # ── Playwright status ─────────────────────────────────────────────────────
    st.subheader("🎭 Browser / Playwright")
    st.markdown(
        f"- **Headless:** `{'true' if settings.playwright_headless else 'false'}` "
        f"(`PLAYWRIGHT_HEADLESS` in `.env`)\n"
        f"- **Slow-mo:** `{settings.playwright_slow_mo} ms` "
        f"(`PLAYWRIGHT_SLOW_MO` in `.env`)"
    )

    st.divider()
    st.caption(
        "💡 Edit `.env` in the project root and restart the app to apply any changes."
    )
