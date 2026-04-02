"""Decision store for application wizard steps.

Records which action the user (or LLM) chose for each unique screen layout,
keyed by a fingerprint of the visible field labels and button texts.

When the same layout appears again the stored decision can be replayed
automatically, allowing the system to learn over time.  The fingerprint is
platform-agnostic, so the same store works for LinkedIn Easy Apply, Indeed,
or any future application wizard.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_ROOT = Path(__file__).resolve().parent.parent.parent
_DECISIONS_FILE = _ROOT / "data" / "wizard_decisions.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_dir() -> None:
    _DECISIONS_FILE.parent.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Fingerprinting
# ---------------------------------------------------------------------------

def screen_fingerprint(field_labels: list[str], button_labels: list[str]) -> str:
    """Create a stable fingerprint for a wizard screen layout.

    The fingerprint is a short hex digest of the sorted, deduplicated,
    lowercased field labels and button texts.  Two screens with the same
    set of fields and buttons produce the same fingerprint regardless of
    ordering or whitespace differences.
    """
    norm_fields = sorted(set(l.strip().lower() for l in field_labels if l.strip()))
    norm_buttons = sorted(set(b.strip().lower() for b in button_labels if b.strip()))
    content = "|".join(norm_fields) + "||" + "|".join(norm_buttons)
    return hashlib.sha256(content.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _load_all() -> dict[str, Any]:
    if _DECISIONS_FILE.exists():
        return json.loads(_DECISIONS_FILE.read_text(encoding="utf-8"))
    return {}


def _save_all(data: dict[str, Any]) -> None:
    _ensure_dir()
    _DECISIONS_FILE.write_text(
        json.dumps(data, ensure_ascii=True, indent=2),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def lookup_decision(fingerprint: str) -> dict[str, Any] | None:
    """Return a previously recorded decision for *fingerprint*, or ``None``."""
    return _load_all().get(fingerprint)


def record_decision(
    *,
    fingerprint: str,
    screen_summary: str,
    modal_title: str,
    field_labels: list[str],
    button_labels: list[str],
    action_type: str,
    chosen_button: str,
    field_overrides: dict[str, str] | None = None,
    source: str = "user",
    platform: str = "",
) -> dict[str, Any]:
    """Record (or update) a decision for a screen fingerprint."""
    store = _load_all()
    existing = store.get(fingerprint)

    decision: dict[str, Any] = {
        "fingerprint": fingerprint,
        "screen_summary": screen_summary,
        "modal_title": modal_title,
        "field_labels": field_labels,
        "button_labels": button_labels,
        "action": {
            "type": action_type,
            "button": chosen_button,
            "field_overrides": field_overrides or {},
        },
        "source": source,
        "platform": platform,
        "used_count": (existing["used_count"] + 1) if existing else 1,
        "created_at": existing["created_at"] if existing else _utc_now(),
        "last_used_at": _utc_now(),
    }

    store[fingerprint] = decision
    _save_all(store)
    return decision


def get_all_decisions() -> list[dict[str, Any]]:
    """Return all stored decisions sorted by usage count (most-used first)."""
    decisions = list(_load_all().values())
    decisions.sort(key=lambda d: d.get("used_count", 0), reverse=True)
    return decisions


def delete_decision(fingerprint: str) -> bool:
    """Remove a stored decision.  Returns ``True`` if it existed."""
    store = _load_all()
    if fingerprint in store:
        del store[fingerprint]
        _save_all(store)
        return True
    return False
