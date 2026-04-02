"""File-backed review gate for Easy Apply LLM step plans."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


_ROOT = Path(__file__).resolve().parent.parent.parent
_REVIEW_DIR = _ROOT / "data" / "easy_apply_review"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_dir() -> None:
    _REVIEW_DIR.mkdir(parents=True, exist_ok=True)


def _request_path(request_id: str) -> Path:
    return _REVIEW_DIR / f"{request_id}.json"


def create_review_request(
    *,
    platform: str,
    job_url: str,
    step_snapshot: dict[str, Any],
    llm_plan: dict[str, Any],
    available_buttons: list[dict[str, Any]] | None = None,
    available_fields: list[dict[str, Any]] | None = None,
    learned_action: dict[str, Any] | None = None,
    screen_fingerprint: str = "",
) -> dict[str, Any]:
    """Create a pending step-review request and persist it to disk."""
    _ensure_dir()
    request_id = f"{platform}_{int(time.time())}_{uuid4().hex[:8]}"
    payload = {
        "id": request_id,
        "status": "pending",
        "platform": platform,
        "job_url": job_url,
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
        "decision": None,
        "step": step_snapshot.get("step"),
        "snapshot": {
            "modal_title": step_snapshot.get("modalTitle", ""),
            "progress_text": step_snapshot.get("progressText", ""),
            "text": step_snapshot.get("text", ""),
            "json_path": step_snapshot.get("json_path", ""),
            "html_path": step_snapshot.get("html_path", ""),
            "png_path": step_snapshot.get("screenshot_path", ""),
        },
        "plan": llm_plan,
        "available_buttons": available_buttons or [],
        "available_fields": available_fields or [],
        "learned_action": learned_action,
        "screen_fingerprint": screen_fingerprint,
        "chosen_button": "",
        "field_overrides": {},
    }
    _request_path(request_id).write_text(
        json.dumps(payload, ensure_ascii=True, indent=2),
        encoding="utf-8",
    )
    return payload


def get_review_request(request_id: str) -> dict[str, Any] | None:
    """Return a persisted review request by id."""
    path = _request_path(request_id)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def get_pending_review_request() -> dict[str, Any] | None:
    """Return the oldest pending review request, if any."""
    _ensure_dir()
    pending: list[dict[str, Any]] = []
    for path in sorted(_REVIEW_DIR.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("status") == "pending":
            pending.append(payload)
    if not pending:
        return None
    pending.sort(key=lambda item: str(item.get("created_at", "")))
    return pending[0]


def list_review_requests(limit: int = 20) -> list[dict[str, Any]]:
    """Return recent review requests, newest first."""
    _ensure_dir()
    items: list[dict[str, Any]] = []
    for path in _REVIEW_DIR.glob("*.json"):
        items.append(json.loads(path.read_text(encoding="utf-8")))
    items.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    return items[:limit]


def set_review_decision(
    request_id: str,
    decision: str,
    chosen_button: str = "",
    field_overrides: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Record a review decision with the chosen action."""
    payload = get_review_request(request_id)
    if not payload:
        return None
    payload["status"] = decision
    payload["decision"] = decision
    payload["chosen_button"] = chosen_button
    payload["field_overrides"] = field_overrides or {}
    payload["updated_at"] = _utc_now()
    _request_path(request_id).write_text(
        json.dumps(payload, ensure_ascii=True, indent=2),
        encoding="utf-8",
    )
    return payload


def wait_for_review_decision(
    request_id: str,
    timeout_seconds: int = 1800,
    poll_interval_seconds: float = 1.0,
) -> str:
    """Block until a pending request is approved, rejected, or times out."""
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        payload = get_review_request(request_id)
        if not payload:
            return "missing"
        status = str(payload.get("status") or "pending")
        if status in {"approved", "rejected"}:
            return status
        time.sleep(poll_interval_seconds)
    payload = get_review_request(request_id)
    if payload:
        payload["status"] = "timeout"
        payload["decision"] = "timeout"
        payload["updated_at"] = _utc_now()
        _request_path(request_id).write_text(
            json.dumps(payload, ensure_ascii=True, indent=2),
            encoding="utf-8",
        )
    return "timeout"