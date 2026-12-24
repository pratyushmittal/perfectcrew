"""Chat history compaction: workspace tidy-up, archive, and session hand-off."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path

from openai.types.responses import Response

from perfectcrew.core import git, work
from perfectcrew.core.hr import Employee
from perfectcrew.core.utils import atomic_write_text, local_now_iso

# Auto-compact once the last turn's input token count reaches this threshold.
_COMPACT_TOKEN_THRESHOLD = 180_000
_MAX_USER_REQUESTS = 80

# Note: `static/app.js` (`describeAutomatedPrompt`) extracts the preview from `<summary>...</summary>`.
_COMPACTION_HEADER = "# Session Hand-Off (Compacted Chat)"

type _HistoryItem = Mapping[str, object]


def _build_compaction_prompt() -> str:
    return (
        f"[Automated Compaction — {local_now_iso()}]\n"
        "We need to hand over this chat to a new session due to context limits. "
        "Please prepare a hand-off summary that will help you continue work efficiently "
        "in your next blank session.\n\n"
        "Include details of:\n"
        "- Things you worked on and tasks you completed\n"
        "- Ongoing and pending tasks\n"
        "- Any pending reminders, preferences, or things to remember\n"
        "- Any crucial insights, commands, scripts, or paths that will help you warm up quickly\n\n"
        "You may also clean up your working directory before writing your summary:\n"
        "- Delete totally unneeded temporary files (or move them to a backup folder)\n"
        "- Move working files no longer actively required to an archive folder\n"
        "- Create or update a `README.md` in your workspace documenting how files are organised\n"
        "- Include a brief note about your workspace organisation in the summary\n\n"
        "Thanks for all your help! You were awesome."
    )


def _extract_user_text(content: object) -> str:
    """Extract text and workspace image paths from a `role: "user"` item's content."""
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for part in content:
        if not isinstance(part, Mapping):
            continue
        text = part.get("text")
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
        elif part.get("type") == "input_image":
            img_url = part.get("image_url")
            if isinstance(img_url, str) and img_url.startswith("chat-images/"):
                parts.append(f"[Attached image: {img_url}]")
    return "\n".join(parts)


def _extract_job_brief(text: str) -> str:
    """Extract the `## About Us ... ## Definition of Success` section from the interview prompt."""
    start = text.find("## About Us")
    if start == -1:
        return ""
    end = text.find("\n\nCan you please tell us:", start)
    return (text[start:end] if end != -1 else text[start:]).strip()


def _list_archive_files(employee: Employee) -> list[Path]:
    """List archived chat history JSON files in `workspace/chat-archives/` chronologically."""
    archive_dir = employee.workspace_path / "chat-archives"
    if not archive_dir.is_dir():
        return []
    return [p for p in sorted(archive_dir.glob("history-*.json")) if p.is_file()]


def _read_archive(path: Path) -> list[_HistoryItem]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return (
        [item for item in raw if isinstance(item, Mapping)]
        if isinstance(raw, list)
        else []
    )


def _collect_from_archives(archive_files: Sequence[Path]) -> tuple[str, list[str]]:
    """Read archived JSON histories to get the original job brief and last 80 human user messages."""
    job_brief = ""
    requests: list[str] = []
    for path in archive_files:
        for item in _read_archive(path):
            if item.get("role") != "user":
                continue
            if item.get("is_compaction"):
                continue
            text = _extract_user_text(item.get("content"))
            if not text:
                continue
            if not job_brief and "## Job Description" in text:
                job_brief = _extract_job_brief(text)
            if item.get("is_automated"):
                continue
            requests.append(text)
    return job_brief, requests[-_MAX_USER_REQUESTS:]


def _archive_history(employee: Employee, history: Sequence[_HistoryItem]) -> None:
    """Save a lightweight copy of `history` into `workspace/chat-archives/` (stripping base64 images)."""
    cleaned: list[dict[str, object]] = []
    for item in history:
        entry = dict(item)
        output = entry.get("output")
        if (
            entry.get("type") == "function_call_output"
            and isinstance(output, list)
            and any(
                isinstance(p, Mapping) and p.get("type") == "input_image"
                for p in output
            )
        ):
            entry["output"] = "[Image omitted from archive]"
        cleaned.append(entry)

    stamp = datetime.now().astimezone().strftime("%Y-%m-%d-%H%M%S")
    archive_dir = employee.workspace_path / "chat-archives"
    suffix = 1
    dest = archive_dir / f"history-{stamp}-{suffix:02d}.json"
    while dest.exists():
        suffix += 1
        dest = archive_dir / f"history-{stamp}-{suffix:02d}.json"
    atomic_write_text(dest, json.dumps(cleaned, indent=2) + "\n")


def _format_handoff_message(
    *,
    job_brief: str,
    user_requests: Sequence[str],
    summary: str,
    archive_paths: Sequence[str],
) -> str:
    sections = [
        f"{_COMPACTION_HEADER}\n\n"
        "You are continuing work in a fresh session after context compaction. "
        "Use your original role brief, prior user requests, and hand-off summary below to pick up seamlessly."
    ]
    if job_brief:
        sections.append(job_brief)
    if archive_paths:
        archive_lines = "\n".join(f"- `{path}`" for path in archive_paths)
        sections.append(
            "## Archived Chat History\n"
            "If you ever need exact details, commands, or earlier replies from previous "
            f"sessions, inspect the archived transcript(s) in your workspace:\n{archive_lines}"
        )
    if user_requests:
        formatted = "\n\n".join(
            f'<user_request index="{idx}">\n{req}\n</user_request>'
            for idx, req in enumerate(user_requests, start=1)
        )
        sections.append(
            "## User Requests\n"
            "Recent messages from the user in chronological order:\n\n"
            f"{formatted}"
        )
    sections.append(f"<summary>\n{summary.strip()}\n</summary>")
    return "\n\n".join(sections)


def needs_compaction(employee: Employee) -> bool:
    """True when the employee's latest turn reached the auto-compaction token threshold."""
    return employee.last_input_tokens >= _COMPACT_TOKEN_THRESHOLD


async def run_compaction(employee: Employee) -> tuple[Response, float]:
    """Snapshot `workspace/` in git, run a hand-off & cleanup turn, archive the old transcript, and reset `history.json`."""
    history = work.get_history(employee)
    if not history:
        raise ValueError("No conversation history to compact yet.")

    # Checkpoint the workspace before the employee deletes or reorganises any files.
    await asyncio.to_thread(
        git.snapshot_workspace,
        employee,
        f"Pre-compaction snapshot ({local_now_iso()})",
    )

    history.append(
        {
            "role": "user",
            "content": _build_compaction_prompt(),
            "is_automated": True,
        }
    )
    response, spend = await work.get_response(employee, history, update_last_run=False)
    summary = (response.output_text or "").strip()
    if not summary:
        raise RuntimeError("Model returned an empty compaction summary.")

    # Archive the full history (including any workspace-cleanup steps) inside `workspace/`.
    _archive_history(employee, work.get_history(employee))
    archive_files = _list_archive_files(employee)
    job_brief, user_requests = _collect_from_archives(archive_files)
    handoff_text = _format_handoff_message(
        job_brief=job_brief,
        user_requests=user_requests,
        summary=summary,
        archive_paths=[f"chat-archives/{p.name}" for p in archive_files],
    )

    work.save_history(
        employee,
        [
            {
                "role": "user",
                "content": handoff_text,
                "is_automated": True,
                "is_compaction": True,
            }
        ],
    )
    return response, spend
