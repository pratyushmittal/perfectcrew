"""Periodic check-in nudge prompt and runner."""

from __future__ import annotations

import random

from openai.types.responses import Response

from perfectcrew.core import hr, work
from perfectcrew.core.hr import Employee
from perfectcrew.core.llm_calls.ask_next_checkin import ask_next_checkin
from perfectcrew.core.utils import local_now_iso

_CHECKIN_PROMPTS = [
    "Periodic wake-up, {name}. Anything you'd like to check on, follow up on, or move forward right now? If everything looks quiet, a quick note is fine.",
    "Quick pulse check, {name} — anything interesting happening or worth pushing forward? Totally fine to say all quiet.",
    "Checking in, {name}. Any loose ends, fresh ideas, or next steps you feel like tackling right now?",
    "Time for a quick look around, {name}. Anything need your attention or feel worth exploring?",
    "Periodic nudge, {name} — anything on your radar you'd like to poke at or advance right now?",
]


def _build_checkin_prompt(employee: Employee, reason: str) -> str:
    now = local_now_iso()
    if reason:
        return f"[Scheduled Reminder — {now}]\nYou asked to be nudged now for: {reason}"
    body = random.choice(_CHECKIN_PROMPTS).format(name=employee.name)
    return f"[Automated Check-In — {now}]\n{body}"


async def run_checkin(employee: Employee) -> tuple[Response, float]:
    """Nudge the employee for a check-in, then immediately ask when to nudge next while the cache is warm."""
    reason = employee.next_run_reason.strip()
    hr.save_next_run(employee, None, "")
    history = work.get_history(employee)
    history.append(
        {
            "role": "user",
            "content": _build_checkin_prompt(employee, reason),
            "is_automated": True,
        }
    )
    response, spend = await work.get_response(employee, history)

    latest = hr.get_employee(employee.id)
    if latest.schedule_enabled and not latest.next_run_at:
        _, sched_spend = await ask_next_checkin(latest)
        spend += sched_spend
    return response, spend
