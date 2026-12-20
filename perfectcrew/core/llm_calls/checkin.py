"""Periodic self-trigger check-in prompt and runner."""

from __future__ import annotations

import random

from openai.types.responses import Response

from perfectcrew.core import work
from perfectcrew.core.hr import Employee
from perfectcrew.core.utils import utc_now_iso

_CHECKIN_PROMPTS = [
    "Periodic wake-up, {name}. Anything you'd like to check on, follow up on, or move forward right now? If everything looks quiet, a quick note is fine.",
    "Quick pulse check, {name} — anything interesting happening or worth pushing forward? Totally fine to say all quiet.",
    "Checking in, {name}. Any loose ends, fresh ideas, or next steps you feel like tackling right now?",
    "Time for a quick look around, {name}. Anything need your attention or feel worth exploring?",
    "Periodic nudge, {name} — anything on your radar you'd like to poke at or advance right now?",
]


def _build_checkin_prompt(employee: Employee) -> str:
    body = random.choice(_CHECKIN_PROMPTS).format(name=employee.name)
    return f"[Automated Check-In — {utc_now_iso()}]\n{body}"


async def run_checkin(employee: Employee) -> tuple[Response, float]:
    history = work.get_history(employee)
    history.append({"role": "user", "content": _build_checkin_prompt(employee)})
    return await work.get_response(employee, history)
