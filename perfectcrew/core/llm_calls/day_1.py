"""Hiring onboarding and Day 1 kickoff for a newly hired employee."""

from __future__ import annotations

from openai.types.responses import Response

from perfectcrew.core import hr, work
from perfectcrew.core.hr import Employee


def hire_candidate(employee_id: str) -> Employee:
    """Promote a chosen candidate to onboarding and discard the rest."""
    employee = hr.get_employee(employee_id)
    employee.status = "onboarding"
    hr.save_employee(employee)
    hr.cleanup_candidates(batch_id=employee.audition_batch_id, keep_id=employee.id)
    return employee


def _build_day1_prompt(employee: Employee) -> str:
    granted_dirs = [
        d for d in employee.permissions.directories if d.granted and d.path.strip()
    ]
    connected_mcps = [m for m in employee.permissions.mcp_servers if m.enabled]
    browser_logins = [b for b in employee.permissions.browser_logins if b.granted]

    lines = [
        'I have provided you the permissions. Please verify and let\'s get started. Have a great "Day 1".',
    ]
    if granted_dirs:
        lines.extend(["", "Granted folders:"])
        for d in granted_dirs:
            lines.append(f"- {d.label} ({d.access_mode}): {d.path}")
    if connected_mcps:
        lines.extend(["", "Connected MCP servers:"])
        for m in connected_mcps:
            lines.append(f"- {m.name} (id: `{m.id}`, tools: {len(m.discovered_tools)})")
    if browser_logins:
        lines.extend(["", "Logged-in websites (via your dedicated Chrome browser):"])
        for b in browser_logins:
            lines.append(f"- {b.name}: {b.url}")
    return "\n".join(lines)


async def run_day1(employee: Employee) -> tuple[Response, float]:
    history = work.get_history(employee)
    history.append(
        {"role": "user", "content": _build_day1_prompt(employee), "is_automated": True}
    )
    return await work.get_response(employee, history)
