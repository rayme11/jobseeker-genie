"""
app/ui/pages/settings.py — App settings page.

All credentials are read exclusively from the .env file /
environment variables. This page shows configuration status and
lets users enable/disable platforms.
"""

import streamlit as st

from app.automation.application_answers import merge_application_profile
from app.config import settings


def render() -> None:
    st.header("⚙️ Settings")
    st.info(
        "🔒 **Credentials are managed via the `.env` file only.** "
        "Edit `.env` in the project root and restart the app "
        "to apply changes. "
        "This keeps secrets out of the UI and out of version control."
    )

    # ── OpenAI status ─────────────────────────────────────────────────────
    st.subheader("🤖 OpenAI")
    if settings.openai_api_key:
        st.success(f"✅ API key configured — model: `{settings.openai_model}`")
    else:
        st.error(
            "❌ `OPENAI_API_KEY` not set. "
            "Add it to your `.env` file and restart the app."
        )

    # ── Platform credentials & enable/disable ─────────────────────────────
    st.subheader("🌐 Job Site Platforms")
    st.caption(
        "Each registered job site appears below. "
        "Toggle platforms on/off here; set credentials in `.env`."
    )

    from app.automation.registry import registered_platforms
    from app.db.repository import (
        get_all_platforms,
        get_application_profile,
        save_application_profile,
        set_platform_enabled,
        sync_platforms,
    )
    from app.config import settings as _s

    platforms = registered_platforms()
    sync_platforms(platforms)
    db_platforms = {p["name"]: p for p in get_all_platforms()}

    for platform in platforms:
        pname = platform["name"]
        plabel = platform["label"]
        purl = platform["url"]
        db_row = db_platforms.get(pname, {})

        with st.expander(
            f"{'✅' if db_row.get('enabled', 1) else '⏸️'} {plabel}"
        ):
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
            st.markdown(
                "**Credential status** *(set in `.env` "
                "— not editable here)*"
            )
            for cf in platform["credential_fields"]:
                fkey = cf["key"]
                env_key = f"{pname.upper()}_{fkey.upper()}"
                val = getattr(_s, f"{pname}_{fkey}", "")
                if val:
                    st.markdown(f"- `{env_key}`: ✅ configured")
                else:
                    st.markdown(
                        f"- `{env_key}`: ❌ **not set** — add to `.env`"
                    )

    # ── Application profile ────────────────────────────────────────────────
    st.subheader("🧾 Application Profile")
    st.caption(
        "Save your recurring application answers once here. The LinkedIn bot "
        "uses this profile to answer common screening questions like work "
        "authorization, relocation, drug test, background check, and salary."
    )

    existing = merge_application_profile(get_application_profile())

    with st.form("application_profile_form"):
        st.markdown("**Common text answers**")
        col1, col2 = st.columns(2)
        phone_number = col1.text_input(
            "Phone number",
            value=existing.get("phone_number", ""),
        )
        city = col2.text_input("City", value=existing.get("city", ""))
        state = col1.text_input(
            "State / Province",
            value=existing.get("state", ""),
        )
        state_abbrev = col2.text_input(
            "State abbreviation (e.g. TX)",
            value=existing.get("state_abbrev", ""),
        )
        country = col1.text_input(
            "Country",
            value=existing.get("country", ""),
        )
        linkedin_url = col2.text_input(
            "LinkedIn URL",
            value=existing.get("linkedin_url", ""),
        )
        github_url = col1.text_input(
            "GitHub URL",
            value=existing.get("github_url", ""),
        )
        portfolio_url = col2.text_input(
            "Portfolio / Website URL",
            value=existing.get("portfolio_url", ""),
        )
        expected_salary = col1.text_input(
            "Expected salary",
            value=existing.get("expected_salary", ""),
        )
        current_salary = col2.text_input(
            "Current salary",
            value=existing.get("current_salary", ""),
        )
        notice_period_weeks = col1.text_input(
            "Notice period (weeks)",
            value=existing.get("notice_period_weeks", ""),
        )
        years_of_experience = col2.text_input(
            "Years of experience",
            value=existing.get("years_of_experience", ""),
        )

        st.markdown("**Common yes / no screening questions**")
        col3, col4 = st.columns(2)
        work_authorized_us = col3.selectbox(
            "Authorized to work in the US",
            ["Unset", "Yes", "No"],
            index=(
                0
                if existing.get("work_authorized_us") is None
                else 1 if existing.get("work_authorized_us") is True else 2
            ),
            key="profile_work_authorized_us",
        )
        requires_sponsorship = col4.selectbox(
            "Requires visa sponsorship",
            ["Unset", "Yes", "No"],
            index=(
                0
                if existing.get("requires_sponsorship") is None
                else 1 if existing.get("requires_sponsorship") is True else 2
            ),
            key="profile_requires_sponsorship",
        )
        us_citizen = col3.selectbox(
            "US citizen",
            ["Unset", "Yes", "No"],
            index=(
                0
                if existing.get("us_citizen") is None
                else 1 if existing.get("us_citizen") is True else 2
            ),
            key="profile_us_citizen",
        )
        age_18_or_older = col4.selectbox(
            "18 years old or older",
            ["Unset", "Yes", "No"],
            index=(
                0
                if existing.get("age_18_or_older") is None
                else 1 if existing.get("age_18_or_older") is True else 2
            ),
            key="profile_age_18_or_older",
        )
        willing_to_relocate = col3.selectbox(
            "Willing to relocate",
            ["Unset", "Yes", "No"],
            index=(
                0
                if existing.get("willing_to_relocate") is None
                else 1 if existing.get("willing_to_relocate") is True else 2
            ),
            key="profile_willing_to_relocate",
        )
        willing_to_travel = col4.selectbox(
            "Willing to travel",
            ["Unset", "Yes", "No"],
            index=(
                0
                if existing.get("willing_to_travel") is None
                else 1 if existing.get("willing_to_travel") is True else 2
            ),
            key="profile_willing_to_travel",
        )
        willing_background_check = col3.selectbox(
            "Willing to complete a background check",
            ["Unset", "Yes", "No"],
            index=(
                0
                if existing.get("willing_background_check") is None
                else 1 if existing.get("willing_background_check") is True else 2
            ),
            key="profile_willing_background_check",
        )
        willing_drug_test = col4.selectbox(
            "Willing to take a drug test",
            ["Unset", "Yes", "No"],
            index=(
                0
                if existing.get("willing_drug_test") is None
                else 1 if existing.get("willing_drug_test") is True else 2
            ),
            key="profile_willing_drug_test",
        )
        has_driver_license = col3.selectbox(
            "Has a driver's license",
            ["Unset", "Yes", "No"],
            index=(
                0
                if existing.get("has_driver_license") is None
                else 1 if existing.get("has_driver_license") is True else 2
            ),
            key="profile_has_driver_license",
        )

        st.markdown("**Custom question overrides**")
        st.caption(
            "One rule per line in the form `question fragment = answer`. "
            "Example: `drug test = Yes` or `willing to relocate = No`."
        )
        custom_answers = existing.get("custom_answers") or {}
        overrides_text = st.text_area(
            "Custom overrides",
            value="\n".join(
                f"{fragment} = {answer}"
                for fragment, answer in custom_answers.items()
            ),
            height=140,
        )

        save_profile = st.form_submit_button(
            "Save Application Profile",
            type="primary",
            use_container_width=True,
        )

    if save_profile:
        def _choice_to_bool(value: str) -> bool | None:
            if value == "Yes":
                return True
            if value == "No":
                return False
            return None

        overrides: dict[str, str] = {}
        for line in overrides_text.splitlines():
            raw = line.strip()
            if not raw or "=" not in raw:
                continue
            fragment, answer = raw.split("=", 1)
            fragment = fragment.strip()
            answer = answer.strip()
            if fragment and answer:
                overrides[fragment] = answer

        save_application_profile(
            {
                "phone_number": phone_number,
                "city": city,
                "state": state,
                "state_abbrev": state_abbrev,
                "country": country,
                "linkedin_url": linkedin_url,
                "github_url": github_url,
                "portfolio_url": portfolio_url,
                "expected_salary": expected_salary,
                "current_salary": current_salary,
                "notice_period_weeks": notice_period_weeks,
                "years_of_experience": years_of_experience,
                "work_authorized_us": _choice_to_bool(work_authorized_us),
                "requires_sponsorship": _choice_to_bool(
                    requires_sponsorship
                ),
                "us_citizen": _choice_to_bool(us_citizen),
                "age_18_or_older": _choice_to_bool(age_18_or_older),
                "willing_to_relocate": _choice_to_bool(
                    willing_to_relocate
                ),
                "willing_to_travel": _choice_to_bool(willing_to_travel),
                "willing_background_check": _choice_to_bool(
                    willing_background_check
                ),
                "willing_drug_test": _choice_to_bool(willing_drug_test),
                "has_driver_license": _choice_to_bool(
                    has_driver_license
                ),
                "custom_answers": overrides,
            }
        )
        st.success("Application profile saved.")
        st.rerun()

    # ── Playwright status ─────────────────────────────────────────────────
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
