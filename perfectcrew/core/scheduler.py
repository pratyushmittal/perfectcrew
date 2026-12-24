"""Background self-trigger & daily blogging scheduler for Perfect Crew employees."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from perfectcrew.core import hr, work
from perfectcrew.core.hr import Employee
from perfectcrew.core.llm_calls.ask_next_checkin import ask_next_checkin
from perfectcrew.core.llm_calls.checkin import run_checkin
from perfectcrew.core.llm_calls.compact import needs_compaction, run_compaction
from perfectcrew.core.llm_calls.update_blog import run_update_blog

logger = logging.getLogger("perfectcrew.scheduler")

# Check every 30 seconds if any employee is due for a nudge, needs a next check-in time, or should blog.
_POLL_SECONDS = 30.0
_BLOG_INTERVAL = timedelta(hours=24)
_BLOG_RETRY_COOLDOWN = timedelta(hours=6)
_ERROR_COOLDOWN = timedelta(minutes=5)
_loop_task: asyncio.Task[None] | None = None
_running_jobs: set[str] = set()
_job_tasks: set[asyncio.Task[None]] = set()
_retry_after: dict[str, datetime] = {}
_blog_retry_after: dict[str, datetime] = {}


def _needs_blog_update(employee: Employee, now: datetime) -> bool:
    """True if the employee worked in the last 24h and hasn't written a blog post in 24h."""
    blog_cooldown = _blog_retry_after.get(employee.id)
    if blog_cooldown is not None and now < blog_cooldown:
        return False
    if not employee.last_run_at:
        return False
    try:
        last_run = datetime.fromisoformat(employee.last_run_at)
    except ValueError:
        return False
    if now - last_run > _BLOG_INTERVAL:
        return False

    latest = hr.get_blog_entries(employee, limit=1)
    if not latest:
        return True
    try:
        latest_blog = datetime.fromisoformat(latest[0]["updated_at"])
    except (KeyError, ValueError):
        return True
    return now - latest_blog >= _BLOG_INTERVAL


def _pick_scheduled_action(
    employee: Employee, now: datetime
) -> Callable[[Employee], Awaitable[Any]] | None:
    """Choose the next background action for an employee, or None if nothing is due."""
    due: datetime | None = None
    if employee.next_run_at:
        try:
            due = datetime.fromisoformat(employee.next_run_at)
        except ValueError:
            due = None

    if due is not None and due <= now:
        return run_checkin
    if due is None:
        return ask_next_checkin
    if needs_compaction(employee):
        return run_compaction
    if _needs_blog_update(employee, now):
        return run_update_blog
    return None


async def _run_scheduled_employee(employee_id: str) -> None:
    try:
        employee = hr.get_employee(employee_id)
        runner = _pick_scheduled_action(employee, datetime.now(UTC))
        if runner is None:
            return
        await runner(employee)
        _retry_after.pop(employee_id, None)
        if runner is run_update_blog:
            now = datetime.now(UTC)
            if _needs_blog_update(hr.get_employee(employee_id), now):
                _blog_retry_after[employee_id] = now + _BLOG_RETRY_COOLDOWN
            else:
                _blog_retry_after.pop(employee_id, None)
    except Exception:
        _retry_after[employee_id] = datetime.now(UTC) + _ERROR_COOLDOWN
        logger.warning("Scheduled job failed for %s", employee_id, exc_info=True)
    finally:
        _running_jobs.discard(employee_id)


async def _tick() -> None:
    now = datetime.now(UTC)
    for employee in hr.get_employees():
        if (
            not employee.schedule_enabled
            or employee.status != "active"
            or work.is_working(employee.id)
            or employee.id in _running_jobs
        ):
            continue
        cooldown_until = _retry_after.get(employee.id)
        if cooldown_until is not None and now < cooldown_until:
            continue
        if _pick_scheduled_action(employee, now) is None:
            continue

        _running_jobs.add(employee.id)
        task = asyncio.create_task(
            _run_scheduled_employee(employee.id), name=f"sched-{employee.id}"
        )
        _job_tasks.add(task)
        task.add_done_callback(_job_tasks.discard)


async def _loop() -> None:
    while True:
        try:
            await _tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Scheduler tick failed")
        await asyncio.sleep(_POLL_SECONDS)


def start() -> None:
    global _loop_task
    if _loop_task is None or _loop_task.done():
        _loop_task = asyncio.create_task(_loop(), name="perfectcrew-scheduler")


async def stop() -> None:
    global _loop_task
    if _loop_task is not None and not _loop_task.done():
        _loop_task.cancel()
        try:
            await _loop_task
        except asyncio.CancelledError:
            pass
    _loop_task = None
    for task in list(_job_tasks):
        task.cancel()
    if _job_tasks:
        await asyncio.gather(*_job_tasks, return_exceptions=True)
    _job_tasks.clear()
    _retry_after.clear()
    _blog_retry_after.clear()
