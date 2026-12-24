"""HR module: employee dataclasses, `employees/index.json` roster, workspaces, and blog journals."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from perfectcrew.core.config import get_app_root
from perfectcrew.core.utils import atomic_write_text, slugify, utc_now_iso

logger = logging.getLogger("perfectcrew.hr")

# Cache `(mtime_ns, size) -> last_input_tokens` per `history.json` so reading
# `employee.last_input_tokens` on every poll costs a single `stat()` call.
_token_cache: dict[Path, tuple[int, int, int]] = {}


@dataclass
class GrantedDirectory:
    id: str
    label: str
    why_needed: str = ""
    access_mode: Literal["read", "read_write"] = "read"
    path: str = ""
    granted: bool = False


@dataclass
class GrantedMCPServer:
    id: str
    name: str
    why_needed: str = ""
    # Remote Streamable HTTP MCP server endpoint and whether it uses browser OAuth login.
    url: str = ""
    oauth: bool = True
    enabled: bool = False
    connected: bool = False
    discovered_tools: list[str] = field(default_factory=list)
    last_error: str = ""


@dataclass
class GrantedBrowserLogin:
    id: str
    name: str
    url: str
    why_needed: str = ""
    granted: bool = False


@dataclass
class EmployeePermissions:
    summary: str = ""
    directories: list[GrantedDirectory] = field(default_factory=list)
    mcp_servers: list[GrantedMCPServer] = field(default_factory=list)
    browser_logins: list[GrantedBrowserLogin] = field(default_factory=list)


@dataclass
class Employee:
    id: str
    model_name: str
    avatar_id: int = 0
    name: str = ""
    role_title: str = ""
    permissions: EmployeePermissions = field(default_factory=EmployeePermissions)
    status: Literal["candidate", "onboarding", "active"] = "candidate"
    last_error: str = ""
    audition_batch_id: str = ""
    # Localhost Chrome DevTools Protocol (CDP) port for this employee's isolated Chrome profile
    # (0 = not allocated yet; assigned starting at 9223 the first time their browser is opened).
    browser_port: int = 0
    schedule_enabled: bool = True
    last_run_at: str | None = None
    next_run_at: str | None = None
    next_run_reason: str = ""
    attention_note: str = ""
    total_cost_usd: float = 0.0
    created_at: str = field(default_factory=lambda: utc_now_iso())

    @property
    def dir_path(self) -> Path:
        return _employees_root() / _validate_employee_id(self.id)

    @property
    def workspace_path(self) -> Path:
        path = self.dir_path / "workspace"
        (path / "blog" / "assets").mkdir(parents=True, exist_ok=True)
        return path

    @property
    def last_input_tokens(self) -> int:
        """Latest turn's input token count derived from `history.json` (cached by file stat)."""
        path = self.dir_path / "history.json"
        try:
            st = path.stat()
        except FileNotFoundError:
            return 0
        cached = _token_cache.get(path)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]
        tokens = 0
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for item in reversed(raw):
                    usage = item.get("usage") if isinstance(item, dict) else None
                    val = usage.get("input_tokens") if isinstance(usage, dict) else None
                    if isinstance(val, int) and val > 0:
                        tokens = val
                        break
        except (OSError, json.JSONDecodeError):
            return 0
        _token_cache[path] = (st.st_mtime_ns, st.st_size, tokens)
        return tokens

    @property
    def instructions(self) -> str:
        """System instructions computed dynamically from role & status (not persisted in index.json)."""
        if self.status == "candidate":
            return "You are a job candidate applying for a position in a small indie-organisation."
        return (
            f"You are {self.name}, an autonomous AI employee hired as {self.role_title} "
            "at a small indie-organisation, running locally on the user's Mac.\n\n"
            "Self-manage your work end-to-end. Because the user won't always be watching your replies, "
            "whenever you're genuinely blocked or need their input, approval, or action (such as signing "
            "into a website or granting access), add a `=== Need Action ===` or `=== Important ===` "
            "section in your response with a short, clear note.\n\n"
            f"Your dedicated working directory is `{self.workspace_path}`."
        )


def _employees_root() -> Path:
    path = get_app_root() / "employees"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _index_path() -> Path:
    return _employees_root() / "index.json"


def _make_employee_id(label: str) -> str:
    return f"{slugify(label)}-{uuid4().hex[:6]}"


def _employee_from_dict(raw: dict[str, Any]) -> Employee:
    data = dict(raw)
    perm_raw = data.get("permissions") or {}
    data["permissions"] = EmployeePermissions(
        summary=perm_raw.get("summary", ""),
        directories=[GrantedDirectory(**d) for d in perm_raw.get("directories", [])],
        mcp_servers=[GrantedMCPServer(**m) for m in perm_raw.get("mcp_servers", [])],
        browser_logins=[
            GrantedBrowserLogin(**b) for b in perm_raw.get("browser_logins", [])
        ],
    )
    return Employee(**data)


def _read_index() -> dict[str, dict[str, Any]]:
    path = _index_path()
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return raw
        raise ValueError("index.json root is not a JSON object")
    except Exception as exc:
        backup = path.with_suffix(".json.corrupt")
        try:
            shutil.copy2(path, backup)
        except OSError:
            pass
        logger.warning("Failed to parse %s (%s); backed up to %s.", path, exc, backup)
        return {}


def _write_index(index: dict[str, dict[str, Any]]) -> None:
    atomic_write_text(_index_path(), json.dumps(index, indent=2) + "\n")


def _validate_employee_id(employee_id: str) -> str:
    if (
        not employee_id
        or "/" in employee_id
        or "\\" in employee_id
        or employee_id in {".", ".."}
    ):
        raise ValueError(f"Invalid employee_id: {employee_id!r}")
    return employee_id


def get_employees(*, include_candidates: bool = False) -> list[Employee]:
    records: list[Employee] = []
    for raw in _read_index().values():
        try:
            employee = _employee_from_dict(raw)
        except Exception:
            continue
        if not include_candidates and employee.status == "candidate":
            continue
        records.append(employee)
    records.sort(key=lambda r: r.created_at)
    return records


def get_employee(employee_id: str) -> Employee:
    raw = _read_index().get(employee_id)
    if raw is None:
        raise ValueError(f"Employee '{employee_id}' not found.")
    employee = _employee_from_dict(raw)
    if not employee.name:
        raise ValueError(f"Employee '{employee_id}' has no valid name or pitch.")
    return employee


def create_employee(
    *,
    model_name: str,
    avatar_id: int = 0,
    audition_batch_id: str = "",
) -> Employee:
    """Create a new candidate employee in `index.json` with its workspace and an empty `history.json`."""
    employee = Employee(
        id=_make_employee_id(model_name.split("/")[-1]),
        model_name=model_name,
        avatar_id=avatar_id,
        status="candidate",
        audition_batch_id=audition_batch_id,
    )
    save_employee(employee)
    atomic_write_text(employee.dir_path / "history.json", "[]\n")
    return employee


def save_employee(employee: Employee) -> None:
    _ = employee.workspace_path
    index = _read_index()
    index[employee.id] = asdict(employee)
    _write_index(index)


def delete_employee(employee_id: str) -> bool:
    emp_dir = _employees_root() / _validate_employee_id(employee_id)
    _token_cache.pop(emp_dir / "history.json", None)
    index = _read_index()
    existed = index.pop(employee_id, None) is not None
    if existed:
        _write_index(index)
    if emp_dir.exists():
        shutil.rmtree(emp_dir)
        existed = True
    return existed


def cleanup_candidates(
    *, batch_id: str | None = None, keep_id: str | None = None
) -> None:
    """Remove temporary candidate employees and their folders."""
    for employee in get_employees(include_candidates=True):
        if employee.status != "candidate":
            continue
        if keep_id and employee.id == keep_id:
            continue
        if batch_id is not None and employee.audition_batch_id != batch_id:
            continue
        delete_employee(employee.id)


def save_next_run(
    employee: Employee, next_run_at: str | None, reason: str = ""
) -> None:
    """Persist `next_run_at` and `next_run_reason` without clobbering concurrent edits."""
    employee.next_run_at = next_run_at
    employee.next_run_reason = reason
    try:
        latest = get_employee(employee.id)
        latest.next_run_at = next_run_at
        latest.next_run_reason = reason
        save_employee(latest)
    except ValueError:
        pass


def ensure_ssh_public_key(employee: Employee) -> str:
    """Return this employee's workspace SSH public key, generating an ed25519 keypair on first use."""
    ssh_dir = employee.workspace_path / ".ssh"
    priv_path = ssh_dir / "id_ed25519"
    pub_path = ssh_dir / "id_ed25519.pub"
    if not (priv_path.is_file() and pub_path.is_file()):
        ssh_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(ssh_dir, 0o700)
        priv_path.unlink(missing_ok=True)
        pub_path.unlink(missing_ok=True)
        comment = f"{slugify(employee.name or employee.id)}@perfectcrew"
        subprocess.run(
            [
                "ssh-keygen",
                "-t",
                "ed25519",
                "-N",
                "",
                "-C",
                comment,
                "-f",
                str(priv_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        os.chmod(priv_path, 0o600)
    return pub_path.read_text(encoding="utf-8").strip()


def get_blog_entries(employee: Employee, limit: int = 10) -> list[dict[str, str]]:
    """Read latest dated markdown blog entries from `workspace/blog/*.md`."""
    blog_dir = employee.dir_path / "workspace" / "blog"
    if not blog_dir.exists():
        return []
    files = sorted(
        (p for p in blog_dir.glob("*.md") if p.is_file()),
        key=lambda p: (p.name, p.stat().st_mtime),
        reverse=True,
    )
    entries: list[dict[str, str]] = []
    for path in files[:limit]:
        try:
            content = path.read_text(encoding="utf-8").strip()
            mtime = datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat()
        except OSError:
            continue
        title = path.stem
        for line in content.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
        entries.append(
            {
                "filename": path.name,
                "title": title,
                "content": content,
                "updated_at": mtime,
            }
        )
    return entries
