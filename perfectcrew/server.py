"""FastAPI local backend and entry point for Perfect Crew."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import subprocess
import webbrowser
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from openai.types.responses import Response

from perfectcrew.core import ai_models, avatars, chat_images, hr, scheduler, work
from perfectcrew.core.browser import open_employee_browser
from perfectcrew.core.config import load_config, redacted_config, save_config
from perfectcrew.core.hr import Employee, EmployeePermissions, GrantedMCPServer
from perfectcrew.core.llm_calls.auditions import JobBrief, audition_candidates
from perfectcrew.core.llm_calls.checkin import run_checkin
from perfectcrew.core.llm_calls.compact import run_compaction
from perfectcrew.core.llm_calls.day_1 import hire_candidate, run_day1
from perfectcrew.core.mcp_client import (
    connect_mcp_server,
    delete_mcp_auth,
    format_mcp_error,
)

__all__ = ["app", "main"]

logger = logging.getLogger("perfectcrew.server")

_STATIC_DIR = Path(__file__).parent / "static"
_ENABLE_SCHEDULER = True
_background_tasks: set[asyncio.Task[Any]] = set()
_active_bg_turns: set[str] = set()


@dataclass
class _HireSelectRequest:
    employee_id: str


@dataclass
class _ChatRequest:
    message: str = ""
    images: list[str] = field(default_factory=list)


@dataclass
class _AvatarPatchRequest:
    avatar_id: int


@dataclass
class _SchedulePatchRequest:
    schedule_enabled: bool


@dataclass
class _ConfigUpdateRequest:
    openrouter_api_key: str | None = None
    openai_api_key: str | None = None
    about: str | None = None


@dataclass
class _MCPConnectRequest:
    server: GrantedMCPServer | None = None


@dataclass
class _BrowserOpenRequest:
    login_id: str | None = None
    url: str | None = None


def _require_employee(employee_id: str) -> Employee:
    try:
        return hr.get_employee(employee_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _spawn(coro: Any) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def _is_working(employee_id: str) -> bool:
    return work.is_working(employee_id) or employee_id in _active_bg_turns


def _ensure_idle(employee: Employee) -> None:
    if _is_working(employee.id):
        raise HTTPException(
            status_code=409,
            detail=f"{employee.name} is already working on a task.",
        )


def _employee_payload(employee: Employee) -> dict[str, Any]:
    data = asdict(employee)
    data["last_input_tokens"] = employee.last_input_tokens
    if _is_working(employee.id):
        data["status"] = "working"
    elif employee.last_error and employee.status != "candidate":
        data["status"] = "error"
    elif employee.attention_note and employee.status == "active":
        data["status"] = "attention"
    return data


def _turn_payload(
    employee: Employee, response: Response, turn_cost_usd: float
) -> dict[str, Any]:
    return {
        "employee": _employee_payload(employee),
        "reply": (response.output_text or "").strip(),
        "turn_cost_usd": turn_cost_usd,
        "blog_entries": hr.get_blog_entries(employee),
    }


def _start_background_turn(
    employee: Employee,
    runner: Callable[[], Awaitable[Any]],
) -> dict[str, Any]:
    _ensure_idle(employee)
    _active_bg_turns.add(employee.id)

    async def _bg() -> None:
        try:
            await runner()
        except Exception as exc:
            logger.warning("Background turn failed for %s", employee.id, exc_info=True)
            # Record failures that occur before `work.get_response` handles them.
            try:
                latest = hr.get_employee(employee.id)
                err = f"{type(exc).__name__}: {exc}"
                if latest.last_error != err:
                    latest.last_error = err
                    hr.save_employee(latest)
            except (ValueError, OSError):
                pass
        finally:
            _active_bg_turns.discard(employee.id)

    _spawn(_bg())
    return {"started": True, "employee": _employee_payload(employee)}


# Note: `static/app.js` (`historyToMessages`) matches `[Automated Resume]` to fold resumes into Activity.
_RESUME_PROMPT = (
    "[Automated Resume]\n"
    "The machine disconnected while you were working and is back now. "
    "Please check your workspace/progress and continue where you left off."
)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """FastAPI startup/shutdown lifecycle hook.

    Lifecycle phases:
    1. **Startup (before `yield`):**
       - Deletes any leftover audition candidates from previous runs (`hr.cleanup_candidates()`).
       - Scans hired employees for turns cut off mid-flight by a quit/crash/sleep
         (`work.has_unfinished_turn` with no `last_error`) and queues an `[Automated Resume]`
         background turn so they can pick up where they left off.
       - Starts the background `scheduler` loop that polls every 30s for due check-ins/blogs.
    2. **Running (`yield`):**
       - FastAPI serves HTTP requests and UI traffic while paused here.
    3. **Shutdown (in `finally` after `yield`):**
       - Stops the background scheduler and cancels any still-running background turn tasks
         so the server exits cleanly when the Mac app quits (or Ctrl+C is pressed).
    """
    hr.cleanup_candidates()
    if _ENABLE_SCHEDULER:
        for employee in hr.get_employees():
            if not employee.last_error and work.has_unfinished_turn(employee):
                _start_background_turn(
                    employee,
                    lambda emp=employee: work.get_response(
                        emp,
                        [
                            *work.get_history(emp),
                            {
                                "role": "user",
                                "content": _RESUME_PROMPT,
                                "is_automated": True,
                            },
                        ],
                    ),
                )
        scheduler.start()
    try:
        yield
    finally:
        if _ENABLE_SCHEDULER:
            await scheduler.stop()
        for t in list(_background_tasks):
            t.cancel()


app = FastAPI(title="Perfect Crew", lifespan=_lifespan)


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


def _config_payload() -> dict[str, Any]:
    return {
        **redacted_config(),
        "models": [m.name for m in ai_models.AUDITION_MODELS],
        "chat_images": {
            "count": chat_images.MAX_IMAGES,
            "bytes": chat_images.MAX_BYTES,
        },
    }


@app.get("/api/config")
async def get_config() -> dict[str, Any]:
    return _config_payload()


@app.put("/api/config")
async def update_config(payload: _ConfigUpdateRequest) -> dict[str, Any]:
    cfg = load_config()
    if payload.openrouter_api_key is not None:
        val = payload.openrouter_api_key.strip()
        if val and "..." not in val and "••••" not in val:
            cfg.openrouter_api_key = val
    if payload.openai_api_key is not None:
        val = payload.openai_api_key.strip()
        if val and "..." not in val and "••••" not in val:
            cfg.openai_api_key = val
    if payload.about is not None:
        cfg.about = payload.about.strip()
    save_config(cfg)
    return _config_payload()


@app.get("/api/employees")
async def list_employees() -> dict[str, Any]:
    return {"employees": [_employee_payload(emp) for emp in hr.get_employees()]}


@app.post("/api/hire/audition")
async def api_audition(brief: JobBrief) -> dict[str, Any]:
    if (
        not brief.job_description.strip()
        or not brief.current_struggle.strip()
        or not brief.success_definition.strip()
    ):
        raise HTTPException(
            status_code=400, detail="All 3 job brief fields are required."
        )
    try:
        candidates = await audition_candidates(brief)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"candidates": candidates}


@app.post("/api/hire/select")
async def api_hire_select(payload: _HireSelectRequest) -> dict[str, Any]:
    try:
        emp = hire_candidate(payload.employee_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"employee": _employee_payload(emp)}


def _history_payload(
    employee: Employee, known_update_time: int | None = None
) -> dict[str, Any]:
    """Return `history_update_time`, omitting `history` when unchanged since `known_update_time`."""
    update_time = work.get_history_update_time(employee)
    if known_update_time is not None and update_time == known_update_time:
        return {"history_update_time": update_time}
    return {
        "history_update_time": update_time,
        "history": work.get_history(employee),
    }


@app.get("/api/employees/{employee_id}")
async def get_employee_detail(
    employee_id: str, history_update_time: int | None = None
) -> dict[str, Any]:
    employee = _require_employee(employee_id)
    return {
        "employee": _employee_payload(employee),
        "blog_entries": hr.get_blog_entries(employee),
        **_history_payload(employee, history_update_time),
        "workspace_path": str(employee.workspace_path),
    }


@app.post("/api/employees/{employee_id}/open-workspace")
async def open_employee_workspace(employee_id: str) -> dict[str, str]:
    employee = _require_employee(employee_id)
    workspace = employee.workspace_path
    subprocess.Popen(["open", str(workspace)])
    return {"opened": str(workspace)}


@app.post("/api/employees/{employee_id}/ssh-key")
async def api_employee_ssh_key(employee_id: str) -> dict[str, str]:
    employee = _require_employee(employee_id)
    try:
        public_key = await asyncio.to_thread(hr.ensure_ssh_public_key, employee)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to prepare SSH key: {exc}"
        ) from exc
    return {"public_key": public_key}


@app.delete("/api/employees/{employee_id}")
async def delete_employee(employee_id: str) -> dict[str, bool]:
    _ensure_idle(_require_employee(employee_id))
    if not hr.delete_employee(employee_id):
        raise HTTPException(status_code=404, detail="Employee not found")
    return {"deleted": True}


@app.put("/api/employees/{employee_id}/permissions")
async def save_permissions(
    employee_id: str, permissions: EmployeePermissions
) -> dict[str, Any]:
    employee = _require_employee(employee_id)
    removed_mcp_ids = {s.id for s in employee.permissions.mcp_servers} - {
        s.id for s in permissions.mcp_servers
    }
    employee.permissions = permissions
    employee.attention_note = ""
    hr.save_employee(employee)
    for server_id in removed_mcp_ids:
        delete_mcp_auth(employee.dir_path, server_id)
    return {"employee": _employee_payload(employee)}


@app.post("/api/employees/{employee_id}/mcp/{server_id}/connect")
async def api_connect_mcp(
    employee_id: str,
    server_id: str,
    payload: _MCPConnectRequest | None = None,
) -> dict[str, Any]:
    employee = _require_employee(employee_id)

    target_idx = next(
        (
            idx
            for idx, s in enumerate(employee.permissions.mcp_servers)
            if s.id == server_id
        ),
        None,
    )
    if payload and payload.server is not None:
        srv = payload.server
        if target_idx is not None:
            employee.permissions.mcp_servers[target_idx] = srv
        else:
            employee.permissions.mcp_servers.append(srv)
            target_idx = len(employee.permissions.mcp_servers) - 1
    elif target_idx is not None:
        srv = employee.permissions.mcp_servers[target_idx]
    else:
        raise HTTPException(status_code=404, detail="MCP server not found")

    try:
        tools = await connect_mcp_server(srv, employee.dir_path)
        srv.enabled = True
        srv.connected = True
        srv.discovered_tools = tools
        srv.last_error = ""
        employee.permissions.mcp_servers[target_idx] = srv
        employee.attention_note = ""
        hr.save_employee(employee)
        return {
            "connected": True,
            "tools": tools,
            "server": asdict(srv),
            "employee": _employee_payload(employee),
        }
    except Exception as exc:
        err_msg = format_mcp_error(exc)
        srv.connected = False
        srv.last_error = err_msg
        employee.permissions.mcp_servers[target_idx] = srv
        hr.save_employee(employee)
        raise HTTPException(
            status_code=400,
            detail=f"Failed to connect MCP '{srv.name}': {err_msg}",
        ) from exc


@app.post("/api/employees/{employee_id}/browser/open")
async def api_open_browser(
    employee_id: str,
    payload: _BrowserOpenRequest | None = None,
) -> dict[str, Any]:
    employee = _require_employee(employee_id)
    login_id = payload.login_id if payload else None
    target_url = payload.url.strip() if payload and payload.url else None

    matched_login = next(
        (b for b in employee.permissions.browser_logins if b.id == login_id),
        None,
    )
    if matched_login is not None and not target_url:
        target_url = matched_login.url.strip() or None

    try:
        info = await asyncio.to_thread(open_employee_browser, employee, url=target_url)
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Failed to open browser: {exc}",
        ) from exc

    # Mark the requested browser login as granted and clear any pending attention banner
    # (since the user just opened the browser), saving only if something actually changed.
    dirty = False
    if matched_login is not None:
        if target_url:
            matched_login.url = target_url
        matched_login.granted = True
        dirty = True
    if employee.attention_note:
        employee.attention_note = ""
        dirty = True
    if dirty:
        hr.save_employee(employee)

    return {
        "opened": True,
        "cdp_url": info["cdp_url"],
        "employee": _employee_payload(employee),
    }


@app.post("/api/employees/{employee_id}/day1")
async def api_start_day1(employee_id: str, sync: bool = False) -> dict[str, Any]:
    employee = _require_employee(employee_id)
    if sync:
        response, cost = await run_day1(employee)
        return _turn_payload(employee, response, cost)

    return _start_background_turn(employee, lambda: run_day1(employee))


@app.post("/api/employees/{employee_id}/chat")
async def api_chat(employee_id: str, payload: _ChatRequest) -> dict[str, Any]:
    employee = _require_employee(employee_id)
    _ensure_idle(employee)
    if not payload.message.strip() and not payload.images:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    content: Any = payload.message
    if payload.images:
        try:
            decoded = await asyncio.to_thread(chat_images.decode_images, payload.images)
            employee = _require_employee(employee_id)
            _ensure_idle(employee)
            saved_paths = chat_images.save_images(employee, decoded)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(
                status_code=500, detail="Could not save attached images."
            ) from exc
        parts: list[dict[str, Any]] = []
        if payload.message.strip():
            parts.append({"type": "input_text", "text": payload.message})
        for rel_path in saved_paths:
            parts.append(
                {"type": "input_image", "image_url": rel_path, "detail": "auto"}
            )
        content = parts

    if employee.attention_note:
        employee.attention_note = ""
        hr.save_employee(employee)
    history = work.get_history(employee)
    history.append({"role": "user", "content": content, "is_automated": False})
    try:
        response, cost = await work.get_response(employee, history)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        **_turn_payload(employee, response, cost),
        **_history_payload(employee),
    }


@app.post("/api/employees/{employee_id}/checkin")
async def api_trigger_checkin(employee_id: str) -> dict[str, Any]:
    employee = _require_employee(employee_id)
    return _start_background_turn(employee, lambda: run_checkin(employee))


@app.post("/api/employees/{employee_id}/compact")
async def api_compact_employee(employee_id: str) -> dict[str, Any]:
    employee = _require_employee(employee_id)
    if not work.get_history(employee):
        raise HTTPException(
            status_code=400, detail="No conversation history to compact yet."
        )
    return _start_background_turn(employee, lambda: run_compaction(employee))


@app.patch("/api/employees/{employee_id}/avatar")
async def api_patch_avatar(
    employee_id: str, payload: _AvatarPatchRequest
) -> dict[str, Any]:
    employee = _require_employee(employee_id)
    if not 0 <= payload.avatar_id < avatars.AVATAR_COUNT:
        raise HTTPException(status_code=400, detail="Invalid avatar_id.")
    employee.avatar_id = payload.avatar_id
    hr.save_employee(employee)
    return {"employee": _employee_payload(employee)}


@app.delete("/api/employees/{employee_id}/attention")
async def api_dismiss_attention(employee_id: str) -> dict[str, Any]:
    employee = _require_employee(employee_id)
    employee.attention_note = ""
    hr.save_employee(employee)
    return {"employee": _employee_payload(employee)}


@app.patch("/api/employees/{employee_id}/schedule")
async def api_patch_schedule(
    employee_id: str, payload: _SchedulePatchRequest
) -> dict[str, Any]:
    employee = _require_employee(employee_id)
    employee.schedule_enabled = payload.schedule_enabled
    hr.save_employee(employee)
    return {"employee": _employee_payload(employee)}


@app.get("/api/employees/{employee_id}/files/{filepath:path}")
async def serve_employee_file(employee_id: str, filepath: str) -> FileResponse:
    employee = _require_employee(employee_id)
    workspace = employee.workspace_path.resolve()
    candidate = (workspace / filepath).resolve()
    if not candidate.is_relative_to(workspace) or not candidate.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(candidate)


if _STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    index_file = _STATIC_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h1>Perfect Crew UI missing</h1>", status_code=500)
    return HTMLResponse(index_file.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Perfect Crew local server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("PERFECTCREW_PORT", "8765"))
    )
    parser.add_argument(
        "--open", action="store_true", help="Open the UI in the default browser."
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    if args.open:
        webbrowser.open(f"http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
