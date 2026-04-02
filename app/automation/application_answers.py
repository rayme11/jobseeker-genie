"""Helpers for resolving application-question answers from a saved profile."""

from __future__ import annotations

from typing import Any


def default_application_profile() -> dict[str, Any]:
    return {
        "phone_number": "",
        "city": "",
        "state": "",
        "state_abbrev": "",
        "country": "",
        "linkedin_url": "",
        "github_url": "",
        "portfolio_url": "",
        "expected_salary": "",
        "current_salary": "",
        "notice_period_weeks": "",
        "years_of_experience": "",
        "work_authorized_us": None,
        "requires_sponsorship": None,
        "us_citizen": None,
        "age_18_or_older": None,
        "willing_to_relocate": None,
        "willing_to_travel": None,
        "willing_background_check": None,
        "willing_drug_test": None,
        "has_driver_license": None,
        "custom_answers": {},
    }


def merge_application_profile(profile: dict[str, Any] | None) -> dict[str, Any]:
    merged = default_application_profile()
    if profile:
        merged.update({k: v for k, v in profile.items() if k != "custom_answers"})
        merged["custom_answers"] = {
            **default_application_profile()["custom_answers"],
            **(profile.get("custom_answers") or {}),
        }
    return merged


def _normalize(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def _bool_to_yes_no(value: Any) -> str | None:
    if value is True:
        return "Yes"
    if value is False:
        return "No"
    return None


def _compose_location(merged: dict[str, Any]) -> str:
    """Build a full location string from city, state, and country.

    Returns e.g. 'Round Rock, Texas, United States' when all three are set.
    """
    parts = [
        (merged.get("city") or "").strip(),
        (merged.get("state") or "").strip(),
        (merged.get("country") or "").strip(),
    ]
    return ", ".join(p for p in parts if p)


def resolve_application_answer(
    prompt: str,
    profile: dict[str, Any] | None,
) -> str | None:
    """Resolve a free-text application prompt into an answer string."""
    prompt_norm = _normalize(prompt)
    if not prompt_norm:
        return None

    merged = merge_application_profile(profile)

    for fragment, answer in (merged.get("custom_answers") or {}).items():
        if _normalize(fragment) and _normalize(fragment) in prompt_norm:
            return str(answer).strip()

    boolean_rules: list[tuple[tuple[str, ...], str]] = [
        (("us citizen", "citizenship", "citizen of the united states"), "us_citizen"),
        (("authorized to work", "legally authorized", "work authorization"), "work_authorized_us"),
        (("sponsorship", "sponsor", "visa"), "requires_sponsorship"),
        (("18 years old", "over 18", "older than 18"), "age_18_or_older"),
        (("relocate", "relocation"), "willing_to_relocate"),
        (("travel",), "willing_to_travel"),
        (("drug test",), "willing_drug_test"),
        (("background check",), "willing_background_check"),
        (("driver license", "driver's license", "driving license"), "has_driver_license"),
    ]
    for patterns, key in boolean_rules:
        if any(p in prompt_norm for p in patterns):
            return _bool_to_yes_no(merged.get(key))

    # ── Location-aware rules ──
    # Fields asking for a full location ("city, state, country") get the
    # composed string.  Fields asking only for city / state / country get
    # the individual value.  The state_abbrev (e.g. "TX") is used when the
    # prompt asks for an abbreviation.
    location_patterns = ("location", "city, state", "city/state", "where are you located")
    if any(p in prompt_norm for p in location_patterns):
        loc = _compose_location(merged)
        return loc if loc else None

    text_rules: list[tuple[tuple[str, ...], str]] = [
        (("phone", "phone number", "mobile"), "phone_number"),
        (("city",), "city"),
        (("state abbreviation", "state code"), "state_abbrev"),
        (("state", "province"), "state"),
        (("country",), "country"),
        (("linkedin", "linkedin profile"), "linkedin_url"),
        (("github",), "github_url"),
        (("portfolio", "website", "personal site"), "portfolio_url"),
        (("expected salary", "salary expectation", "desired compensation"), "expected_salary"),
        (("current salary", "current compensation"), "current_salary"),
        (("notice period", "weeks notice"), "notice_period_weeks"),
        (("years of experience", "years experience", "how many years"), "years_of_experience"),
    ]
    for patterns, key in text_rules:
        if any(p in prompt_norm for p in patterns):
            value = merged.get(key)
            return str(value).strip() if value not in (None, "") else None

    return None