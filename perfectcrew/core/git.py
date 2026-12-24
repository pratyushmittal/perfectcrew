"""Git repository initialization and safety snapshots for employee workspaces."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from perfectcrew.core.hr import Employee

_WORKSPACE_GITIGNORE = """# Secrets & local auth
.ssh/
.gh/
.env
.env.*

# Dependencies & caches
.venv/
venv/
node_modules/
__pycache__/
*.pyc
.pytest_cache/
.DS_Store
"""
_SNAPSHOT_SKIP_DIRS = {".git", ".ssh", ".gh", ".venv", "venv", "node_modules"}
_SNAPSHOT_MAX_FILE_BYTES = 25 * 1024 * 1024  # skip huge local DB/binary blobs


def _init_workspace_repo(employee: Employee) -> Path:
    """Ensure `workspace/` is a git repository with a safe default `.gitignore`."""
    ws = employee.workspace_path
    gitignore = ws / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(_WORKSPACE_GITIGNORE, encoding="utf-8")
    if not (ws / ".git").exists():
        subprocess.run(
            ["git", "init", "-q"],
            cwd=ws,
            check=True,
            capture_output=True,
            text=True,
        )
    return ws


def _write_git_exclude(workspace: Path) -> None:
    """Write `.git/info/exclude` with safety ignores plus nested repos, sockets, and huge files.

    Using `.git/info/exclude` guarantees secrets/caches stay excluded even if the employee
    edits or deletes `workspace/.gitignore`, without triggering git pathspec-ignored errors.
    """
    dynamic: list[str] = []
    for root, dirs, files in os.walk(workspace):
        root_path = Path(root)
        kept_dirs: list[str] = []
        for name in dirs:
            if name in _SNAPSHOT_SKIP_DIRS:
                continue
            child = root_path / name
            if (child / ".git").exists():
                rel = child.relative_to(workspace).as_posix()
                dynamic.append(f"/{rel}/")
                continue
            kept_dirs.append(name)
        dirs[:] = kept_dirs

        for name in files:
            file_path = root_path / name
            try:
                st = file_path.lstat()
            except OSError:
                continue
            is_special = not (stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode))
            is_huge = stat.S_ISREG(st.st_mode) and st.st_size > _SNAPSHOT_MAX_FILE_BYTES
            if is_special or is_huge:
                rel = file_path.relative_to(workspace).as_posix()
                dynamic.append(f"/{rel}")

    exclude_file = workspace / ".git" / "info" / "exclude"
    exclude_file.parent.mkdir(parents=True, exist_ok=True)
    body = _WORKSPACE_GITIGNORE.rstrip() + "\n"
    if dynamic:
        body += "\n# Auto-excluded nested repos, sockets, and large files\n"
        body += "\n".join(sorted(dynamic)) + "\n"
    exclude_file.write_text(body, encoding="utf-8")


def snapshot_workspace(employee: Employee, message: str) -> bool:
    """Commit current `workspace/` state before destructive operations like compaction cleanup.

    Returns True if a new commit was created, False if the workspace had no changes to commit.
    """
    ws = _init_workspace_repo(employee)
    _write_git_exclude(ws)
    subprocess.run(
        ["git", "add", "-A"],
        cwd=ws,
        check=True,
        capture_output=True,
        text=True,
    )
    diff = subprocess.run(
        ["git", "diff", "--cached", "--quiet"],
        cwd=ws,
        capture_output=True,
    )
    if diff.returncode == 0:
        return False
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Perfect Crew",
            "-c",
            "user.email=perfectcrew@local",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "--no-verify",
            "-m",
            message,
        ],
        cwd=ws,
        check=True,
        capture_output=True,
        text=True,
    )
    return True
