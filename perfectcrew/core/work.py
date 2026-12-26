"""Work module: per-employee `history.json`, locking, status lifecycle, and `callable-ai` wrapper."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing, asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from callable_ai import (
    AIModel,
    Tool,
    format_docstring,
    get_client,
    google,
    partial_with_doc,
)
from callable_ai import get_response as _callable_get_response
from callable_ai import get_structured_response as _callable_get_structured_response
from openai.types.responses import ParsedResponse, Response, ResponseInputParam
from pydantic import BaseModel

from perfectcrew.core import ai_models, chat_images, hr, tools
from perfectcrew.core.hr import Employee
from perfectcrew.core.utils import atomic_write_text, utc_now_iso

__all__ = [
    "get_history",
    "get_history_update_time",
    "get_response",
    "has_unfinished_turn",
    "is_working",
    "save_history",
]

# Metadata keys saved in `history.json` for UI/auditing/debugging, stripped before replaying back to the LLM:
# - `is_automated`: stamped on `role: "user"` items so the UI can distinguish system-generated
#   nudges/prompts from human chat messages.
# - `is_compaction`: marks the synthetic session hand-off message written by `compact.run_compaction`
#   so crash recovery (`has_unfinished_turn`) does not treat it as an interrupted turn.
# - `timestamp`: stamped by `_serialize_item` the first time each history item is saved.
# - `response_id`, `usage`: stamped by `get_response` onto the final assistant item from the API `Response`.
# - `parsed_arguments` (and `parsed` inside `content` parts): attached client-side by `client.responses.parse(...)`.
# Note: `google_parts` and `synthetic_call_id` are intentionally NOT stripped here—`callable_ai.google`
# relies on them to replay Gemini `thought_signature`s and tool calls accurately across turns.
_STRIPPED_RESPONSE_KEYS = {
    "is_automated",
    "is_compaction",
    "parsed_arguments",
    "response_id",
    "timestamp",
    "usage",
}

# Context-budget guards applied when replaying `history.json` back to the LLM
# (full history stays untouched on disk for UI/audit):
# - For items older than `_MAX_REPLAY_ITEM_AGE` (well past the prompt-cache TTL),
#   omit base64 images and clip oversized tool outputs (e.g. legacy unclipped MCP dumps)
#   so active sessions keep 100% cache hits while stale data doesn't bloat later cold requests.
_MAX_REPLAY_ITEM_AGE = timedelta(hours=1)
_MAX_REPLAY_TOOL_OUTPUT_CHARS = 24_000
_OMITTED_IMAGE_PLACEHOLDER = (
    "[Previously viewed image omitted to save context; "
    "call `load_image` again if you need to re-inspect it.]"
)
_ATTENTION_HEADER_RE = re.compile(
    r"^\s*[#*]*\s*===\s*(?:need\s+action|important)\s*===\s*[*]*(.*)$",
    re.IGNORECASE | re.MULTILINE,
)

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


def _has_input_image(output: Any) -> bool:
    return isinstance(output, list) and any(
        isinstance(part, dict) and part.get("type") == "input_image" for part in output
    )


def _clip_replay_output(text: str) -> str:
    if len(text) <= _MAX_REPLAY_TOOL_OUTPUT_CHARS:
        return text
    half = _MAX_REPLAY_TOOL_OUTPUT_CHARS // 2
    cut = len(text) - 2 * half
    return (
        f"{text[:half]}\n[... {cut:,} characters omitted from older tool output "
        f"to save context ...]\n{text[-half:]}"
    )


def _is_stale_item(item: dict[str, Any], cutoff: datetime) -> bool:
    raw_ts = item.get("timestamp")
    if not isinstance(raw_ts, str) or not raw_ts:
        return False
    try:
        ts = datetime.fromisoformat(raw_ts)
    except ValueError:
        return False
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC) < cutoff


def _optimize_llm_input(
    items: list[dict[str, Any]], employee: Employee | None = None
) -> list[Any]:
    """Strip persisted metadata, expand chat images, and trim stale (>1h) images/tool outputs."""
    cutoff = datetime.now(UTC) - _MAX_REPLAY_ITEM_AGE
    prepared: list[Any] = []
    for item in items:
        cleaned = _strip_for_llm(item)
        if isinstance(cleaned, dict):
            stale = _is_stale_item(item, cutoff)
            if (
                employee is not None
                and cleaned.get("role") == "user"
                and _has_input_image(cleaned.get("content"))
            ):
                # User chat attachments are stored in `history.json` as workspace-relative
                # paths (`chat-images/...`) so the history file stays small. Expand them into
                # base64 data URLs while recent (<1h), or replace with a `load_image` hint
                # once stale so older screenshots don't bloat later cold requests.
                cleaned["content"] = [
                    chat_images.resolve_model_image(
                        employee, part["image_url"], stale=stale
                    )
                    if isinstance(part, dict)
                    and part.get("type") == "input_image"
                    and isinstance(part.get("image_url"), str)
                    and part["image_url"].startswith("chat-images/")
                    else part
                    for part in cleaned["content"]
                ]
            elif cleaned.get("type") == "function_call_output" and stale:
                # For tool results older than 1h (past prompt-cache TTL), drop base64 images
                # from `load_image` and clip very large text outputs to keep context lean.
                output = cleaned.get("output")
                if _has_input_image(output):
                    cleaned["output"] = _OMITTED_IMAGE_PLACEHOLDER
                elif isinstance(output, str):
                    cleaned["output"] = _clip_replay_output(output)
        prepared.append(cleaned)
    return prepared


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


def get_history_update_time(employee: Employee) -> int:
    """Return `history.json`'s last-modified time in epoch microseconds (or 0 if missing)."""
    try:
        return _history_path(employee).stat().st_mtime_ns // 1_000
    except FileNotFoundError:
        return 0


def get_history(employee: Employee) -> list[dict[str, Any]]:
    path = _history_path(employee)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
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


def save_history(employee: Employee, history: Sequence[Mapping[str, Any]]) -> None:
    _write_history(employee, [_serialize_item(item) for item in history])


def has_unfinished_turn(employee: Employee) -> bool:
    """True if `history.json` is non-empty and doesn't end on a final assistant or compaction message."""
    history = get_history(employee)
    if not history:
        return False
    last = history[-1]
    if not isinstance(last, dict):
        return True
    if last.get("is_compaction"):
        return False
    return not (last.get("role") == "assistant" and last.get("phase") != "commentary")


def _extract_attention_note(text: str) -> str:
    """Extract the note under a `=== Need Action ===` or `=== Important ===` header, if present."""
    match = _ATTENTION_HEADER_RE.search(text or "")
    if match is None:
        return ""
    inline = match.group(1).strip()
    if inline:
        return inline[:240]
    rest = text[match.end() :].strip()
    next_section = re.search(r"^\s*===.+===\s*$", rest, re.MULTILINE)
    snippet = rest[: next_section.start()].strip() if next_section else rest
    lines = [
        line.strip().lstrip("-*• ").strip()
        for line in snippet.splitlines()
        if line.strip()
    ]
    return " ".join(lines)[:240] or "Needs your attention."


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


@asynccontextmanager
async def _open_model_client(ai_model: AIModel) -> AsyncGenerator[Any, None]:
    if ai_model.provider == "google":
        client = google.get_client(ai_model)
        try:
            yield client
        finally:
            await client.aio.aclose()
    else:
        async with get_client(ai_model) as client:
            yield client


async def get_response[T: BaseModel](
    employee: Employee,
    history: Sequence[Mapping[str, Any]],
    *,
    text_format: type[T] | None = None,
    # Set False for bookkeeping turns (e.g. `ask_next_checkin`) so they don't bump
    # `last_run_at` and make the 24h blogging check think real work happened.
    update_last_run: bool = True,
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
                _optimize_llm_input(base_history, employee),
            )

            is_google = ai_model.provider == "google"
            async with _open_model_client(ai_model) as client:
                if text_format is not None:
                    call_structured = (
                        google.get_structured_response
                        if is_google
                        else _callable_get_structured_response
                    )
                    gen = call_structured(
                        client=client,
                        ai_model=ai_model,
                        input=live_input,
                        tools=employee_tools,
                        text_format=text_format,
                        reasoning_effort=None,
                        prompt_cache_key=employee.id,
                        instructions=instructions,
                    )
                else:
                    call_plain = (
                        google.get_response if is_google else _callable_get_response
                    )
                    gen = call_plain(
                        client=client,
                        ai_model=ai_model,
                        input=live_input,
                        tools=employee_tools,
                        reasoning_effort=None,
                        prompt_cache_key=employee.id,
                        instructions=instructions,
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
                employee.last_error = err_text
                try:
                    latest = hr.get_employee(employee.id)
                    latest.last_error = err_text
                    hr.save_employee(latest)
                except ValueError:
                    pass
            raise

        employee.total_cost_usd += turn_spend
        if is_hired:
            now_iso = utc_now_iso()
            attention_note = _extract_attention_note(
                getattr(final_response, "output_text", "") or ""
            )
            employee.status = "active"
            employee.last_error = ""
            if update_last_run:
                employee.last_run_at = now_iso
            if attention_note:
                employee.attention_note = attention_note
            try:
                # Reload before saving so concurrent permission/schedule edits aren't clobbered.
                latest = hr.get_employee(employee.id)
                latest.total_cost_usd += turn_spend
                latest.status = "active"
                latest.last_error = ""
                if update_last_run:
                    latest.last_run_at = now_iso
                if attention_note:
                    latest.attention_note = attention_note
                hr.save_employee(latest)
            except ValueError:
                pass
        else:
            hr.save_employee(employee)
        return final_response, turn_spend
