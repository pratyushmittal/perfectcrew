"""Background self-trigger scheduler for Perfect Crew employees."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from perfectcrew.core import hr, work
from perfectcrew.core.hr import Employee
from perfectcrew.core.llm_calls.checkin import run_checkin
from perfectcrew.core.llm_calls.update_blog import run_update_blog

logger = logging.getLogger("perfectcrew.scheduler")

# Check every 30 seconds if any employee is due for a scheduled run.
_POLL_SECONDS = 30.0
_BLOG_INTERVAL = timedelta(hours=24)
_loop_task: asyncio.Task[None] | None = None
_running_jobs: set[str] = set()
_job_tasks: set[asyncio.Task[None]] = set()


def _needs_blog_update(employee: Employee, now: datetime) -> bool:
    """True if the employee worked in the last 24h and hasn't updated their blog in 24h."""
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


async def _run_scheduled_employee(employee_id: str) -> None:
    try:
        employee = hr.get_employee(employee_id)
        if _needs_blog_update(employee, datetime.now(UTC)):
            await run_update_blog(employee)
        else:
            await run_checkin(employee)
    except Exception:
        logger.warning("Scheduled check-in failed for %s", employee_id, exc_info=True)
    finally:
        _running_jobs.discard(employee_id)


async def _tick() -> None:
    now = datetime.now(UTC)
    for employee in hr.get_employees():
        if (
            not employee.schedule_enabled
            or employee.status != "active"
            or work.is_working(employee.id)
        ):
            continue
        if employee.id in _running_jobs or not employee.next_run_at:
            continue
        try:
            due = datetime.fromisoformat(employee.next_run_at)
        except ValueError:
            continue
        if due <= now:
            _running_jobs.add(employee.id)
            task = asyncio.create_task(
                _run_scheduled_employee(employee.id), name=f"checkin-{employee.id}"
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
