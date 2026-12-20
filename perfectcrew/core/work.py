"""Work module: per-employee `history.json`, locking, status lifecycle, and `callable-ai` wrapper."""

from __future__ import annotations

import asyncio
import json
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from callable_ai import Tool, format_docstring, get_client, partial_with_doc
from callable_ai import get_response as _callable_get_response
from callable_ai import get_structured_response as _callable_get_structured_response
from openai.types.responses import ParsedResponse, Response, ResponseInputParam
from pydantic import BaseModel

from perfectcrew.core import ai_models, hr, tools
from perfectcrew.core.hr import Employee
from perfectcrew.core.utils import atomic_write_text, utc_now_iso

__all__ = [
    "get_history",
    "get_response",
    "has_unfinished_turn",
    "is_working",
    "save_history",
]

# Metadata keys saved in `history.json` for auditing/debugging, stripped before replaying back to the LLM:
# - `timestamp`: stamped by `_serialize_item` the first time each history item is saved.
# - `response_id`, `usage`: stamped by `get_response` onto the final assistant item from the API `Response`.
# - `parsed_arguments` (and `parsed` inside `content` parts): attached client-side by `client.responses.parse(...)`.
_STRIPPED_RESPONSE_KEYS = {
    "parsed_arguments",
    "response_id",
    "timestamp",
    "usage",
}

# One asyncio.Lock per employee so concurrent turns (e.g. a scheduled check-in firing
# while the user sends a chat message) run one at a time instead of interleaving or
# corrupting `history.json` and `index.json`.
_employee_locks: dict[str, asyncio.Lock] = {}


def _get_lock(employee_id: str) -> asyncio.Lock:
    lock = _employee_locks.get(employee_id)
    if lock is None:
        lock = asyncio.Lock()
        _employee_locks[employee_id] = lock
    return lock


def is_working(employee_id: str) -> bool:
    lock = _employee_locks.get(employee_id)
    return bool(lock and lock.locked())


def _history_path(employee: Employee) -> Path:
    return employee.dir_path / "history.json"


def _serialize_item(item: Any) -> dict[str, Any]:
    """Convert an item to a JSON-safe dict and stamp `timestamp` if not already set."""
    if isinstance(item, BaseModel):
        raw = item.model_dump(mode="json", exclude_none=True)
    elif isinstance(item, dict):
        raw = json.loads(json.dumps(item, default=str))
    else:
        raw = {"role": "assistant", "content": str(item)}
    raw.setdefault("timestamp", utc_now_iso())
    return raw


def _strip_for_llm(item: Any) -> Any:
    """Remove persisted metadata & SDK-only keys before replaying history back to the Responses API."""
    if not isinstance(item, dict):
        return item
    cleaned = {k: v for k, v in item.items() if k not in _STRIPPED_RESPONSE_KEYS}
    if isinstance(cleaned.get("content"), list):
        cleaned["content"] = [
            {k: v for k, v in part.items() if k != "parsed"}
            if isinstance(part, dict)
            else part
            for part in cleaned["content"]
        ]
    return cleaned


def _stamp_response_metadata(
    item: dict[str, Any], response: Response | ParsedResponse[Any]
) -> None:
    response_id = getattr(response, "id", None)
    if response_id:
        item["response_id"] = response_id
    usage = getattr(response, "usage", None)
    if isinstance(usage, BaseModel):
        item["usage"] = usage.model_dump(mode="json", exclude_none=True)
    elif isinstance(usage, dict):
        item["usage"] = usage


def get_history(employee: Employee) -> ResponseInputParam:
    path = _history_path(employee)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cast(ResponseInputParam, raw) if isinstance(raw, list) else []
    except Exception:
        return []


def _write_history(employee: Employee, items: list[dict[str, Any]]) -> None:
    atomic_write_text(_history_path(employee), json.dumps(items, indent=2) + "\n")


def _close_dangling_tool_calls(
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Insert synthetic outputs for any `function_call` left unfinished by a crash/disconnect."""
    answered_ids = {
        item.get("call_id")
        for item in items
        if item.get("type") == "function_call_output" and item.get("call_id")
    }
    fixed: list[dict[str, Any]] = []
    pending: list[str] = []

    def _flush() -> None:
        for call_id in pending:
            fixed.append(
                _serialize_item(
                    {
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": "Interrupted: machine disconnected before tool call finished.",
                    }
                )
            )
        pending.clear()

    for item in items:
        if item.get("type") == "function_call":
            fixed.append(item)
            call_id = item.get("call_id")
            if isinstance(call_id, str) and call_id and call_id not in answered_ids:
                pending.append(call_id)
        else:
            _flush()
            fixed.append(item)
    _flush()
    return fixed


def save_history(employee: Employee, history: ResponseInputParam) -> None:
    _write_history(employee, [_serialize_item(item) for item in history])


def has_unfinished_turn(employee: Employee) -> bool:
    """True if `history.json` is non-empty and its last item is not an assistant message."""
    history = get_history(employee)
    if not history:
        return False
    last = history[-1]
    return not (isinstance(last, dict) and last.get("role") == "assistant")


def _compute_next_run(minutes: int) -> str:
    return (datetime.now(UTC) + timedelta(minutes=max(5, minutes))).isoformat()


def _build_employee_tools(employee: Employee) -> list[Tool]:
    employee_tools: list[Tool] = [
        format_docstring(context=tools.shell_context(employee))(
            partial_with_doc(tools.run_shell_call, employee=employee)
        ),
        partial_with_doc(tools.load_image, employee=employee),
        {"type": "web_search"},
        partial_with_doc(tools.generate_image, employee=employee),
        partial_with_doc(tools.open_browser, employee=employee),
    ]
    mcp_servers = [s.id for s in employee.permissions.mcp_servers if s.enabled]
    if mcp_servers:
        available = ", ".join(sorted(mcp_servers))
        employee_tools.extend(
            [
                format_docstring(available=available)(
                    partial_with_doc(tools.mcp_list_tools, employee=employee)
                ),
                format_docstring(available=available)(
                    partial_with_doc(tools.mcp_call_tool, employee=employee)
                ),
            ]
        )
    return employee_tools


async def get_response[T: BaseModel](
    employee: Employee,
    history: ResponseInputParam,
    *,
    text_format: type[T] | None = None,
) -> tuple[Response | ParsedResponse[T], float]:
    """Run callable-ai on `history` under the employee's lock, checkpointing history & status to disk."""
    async with _get_lock(employee.id):
        ai_model = ai_models.resolve_ai_model(employee.model_name)
        is_hired = employee.status != "candidate"
        if is_hired and employee.last_error:
            employee.last_error = ""
            hr.save_employee(employee)

        # Persist incoming history before calling the model (closing any dangling tool calls
        # left by an earlier crash/disconnect so the Responses API accepts the replay).
        base_history = _close_dangling_tool_calls(
            [_serialize_item(item) for item in history]
        )
        _write_history(employee, base_history)

        final_response: Response | ParsedResponse[T] | None = None
        turn_spend = 0.0
        recorded: list[dict[str, Any]] = []

        try:
            employee_tools = _build_employee_tools(employee)
            instructions = employee.instructions or None
            live_input = cast(
                ResponseInputParam,
                [_strip_for_llm(item) for item in base_history],
            )

            async with get_client(ai_model) as client:
                gen = (
                    _callable_get_structured_response(
                        client=client,
                        ai_model=ai_model,
                        input=live_input,
                        tools=employee_tools,
                        text_format=text_format,
                        reasoning_effort=None,
                        prompt_cache_key=employee.id,
                        instructions=instructions,
                    )
                    if text_format is not None
                    else _callable_get_response(
                        client=client,
                        ai_model=ai_model,
                        input=live_input,
                        tools=employee_tools,
                        reasoning_effort=None,
                        prompt_cache_key=employee.id,
                        instructions=instructions,
                    )
                )
                async with aclosing(gen) as stream:
                    async for event in stream:
                        # Serialize only newly appended items so earlier tool calls keep their own timestamp.
                        new_items = list(live_input)[
                            len(base_history) + len(recorded) :
                        ]
                        recorded.extend(_serialize_item(item) for item in new_items)
                        if isinstance(event, tuple):
                            final_response, turn_spend = event
                            if recorded:
                                _stamp_response_metadata(recorded[-1], final_response)
                        _write_history(employee, [*base_history, *recorded])

            if final_response is None:
                raise RuntimeError(
                    f"Model '{employee.model_name}' returned no response."
                )
        except Exception as exc:
            if is_hired:
                err_text = f"{type(exc).__name__}: {exc}"
                next_run = _compute_next_run(employee.schedule_minutes)
                employee.last_error = err_text
                employee.next_run_at = next_run
                try:
                    latest = hr.get_employee(employee.id)
                    latest.last_error = err_text
                    latest.next_run_at = _compute_next_run(latest.schedule_minutes)
                    hr.save_employee(latest)
                except ValueError:
                    pass
            raise

        employee.total_cost_usd += turn_spend
        if is_hired:
            now_iso = utc_now_iso()
            employee.status = "active"
            employee.last_error = ""
            employee.last_run_at = now_iso
            employee.next_run_at = _compute_next_run(employee.schedule_minutes)
            try:
                # Reload before saving so concurrent permission/schedule edits aren't clobbered.
                latest = hr.get_employee(employee.id)
                latest.total_cost_usd += turn_spend
                latest.status = "active"
                latest.last_error = ""
                latest.last_run_at = now_iso
                latest.next_run_at = _compute_next_run(latest.schedule_minutes)
                hr.save_employee(latest)
            except ValueError:
                pass
        else:
            hr.save_employee(employee)
        return final_response, turn_spend
