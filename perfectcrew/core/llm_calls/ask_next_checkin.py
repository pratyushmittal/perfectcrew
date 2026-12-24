"""Ask an employee when they should be nudged next and persist their chosen schedule."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from openai.types.responses import Response
from pydantic import BaseModel, Field, ValidationError

from perfectcrew.core import hr, work
from perfectcrew.core.hr import Employee
from perfectcrew.core.utils import local_now_iso

_MIN_CHECKIN_MINUTES = 15
_MAX_CHECKIN_MINUTES = 7 * 24 * 60  # 7 days
_DEFAULT_CHECKIN_MINUTES = (
    24 * 60
)  # 24 hours fallback if model returns <= 0 or no parsed reply


class _NextCheckin(BaseModel):
    """Structured answer telling the scheduler when to nudge this employee next."""

    next_checkin_minutes: int = Field(
        default=_DEFAULT_CHECKIN_MINUTES,
        description="Minutes from now until your next check-in (between 15 and 10080, i.e. 15 minutes to 7 days).",
    )
    reason: str | None = Field(
        default=None,
        description="Optional short reminder note to yourself if there's something specific to follow up on; leave null for a routine check-in.",
    )


def _resolve_next_run(minutes: int, now: datetime) -> str:
    """Compute a UTC ISO timestamp clamped to 15m–7d (defaulting to 24h if `minutes <= 0`)."""
    effective = minutes if minutes > 0 else _DEFAULT_CHECKIN_MINUTES
    clamped = min(max(effective, _MIN_CHECKIN_MINUTES), _MAX_CHECKIN_MINUTES)
    return (now + timedelta(minutes=clamped)).isoformat()


def _parse_next_checkin(text: str) -> _NextCheckin:
    """Parse `_NextCheckin` JSON from plain assistant output (tolerating code fences/prose)."""
    raw = text.strip()
    if not raw:
        return _NextCheckin()
    decoder = json.JSONDecoder()
    idx = 0
    while (start := raw.find("{", idx)) != -1:
        try:
            obj, end = decoder.raw_decode(raw, start)
        except json.JSONDecodeError:
            idx = start + 1
            continue
        if isinstance(obj, dict) and "next_checkin_minutes" in obj:
            try:
                return _NextCheckin.model_validate(obj)
            except ValidationError:
                pass
        idx = end
    return _NextCheckin()


async def ask_next_checkin(employee: Employee) -> tuple[Response, float]:
    """Ask the employee when they should be nudged next and persist `next_run_at`.

    Using `text_format` (structured response) causes a prompt cache miss, incurring full input
    cost, so we ask for JSON in a regular turn instead. Passes `update_last_run=False` so
    schedule bookkeeping doesn't count as work for the 24h blogging check.
    """
    # Note: `static/app.js` (`historyToMessages`) matches `[Automated Schedule Check` to fold this into Activity.
    prompt = (
        f"[Automated Schedule Check — {local_now_iso()}]\n"
        "In how many minutes should I nudge you next? Choose anything between 15 minutes and 7 days "
        "(no tools or work right now; optionally include a short reminder note if there's something "
        "specific to follow up on). Reply with ONLY a JSON object matching:\n"
        '{"next_checkin_minutes": <integer 15..10080>, "reason": <short string or null>}'
    )
    history = work.get_history(employee)
    history.append({"role": "user", "content": prompt, "is_automated": True})
    response, spend = await work.get_response(employee, history, update_last_run=False)
    choice = _parse_next_checkin(getattr(response, "output_text", "") or "")
    next_iso = _resolve_next_run(choice.next_checkin_minutes, datetime.now(UTC))
    hr.save_next_run(employee, next_iso, (choice.reason or "").strip())
    return response, spend
