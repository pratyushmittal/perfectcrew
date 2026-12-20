"""Per-employee Chrome browser profile launched outside the sandbox and controlled over CDP."""

from __future__ import annotations

import json
import shlex
import socket
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from perfectcrew.core import hr
from perfectcrew.core.hr import Employee

_CHROME_APP = Path("/Applications/Google Chrome.app")
_CDP_PORT_START = 9223
_CDP_WAIT_SECONDS = 15


def cdp_url(employee: Employee) -> str:
    return f"http://127.0.0.1:{employee.browser_port}" if employee.browser_port else ""


def _cdp_is_running(port: int) -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1) as resp:
            return isinstance(json.loads(resp.read().decode("utf-8")), dict)
    except (OSError, URLError, json.JSONDecodeError):
        return False


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _allocate_port() -> int:
    used = {
        emp.browser_port
        for emp in hr.get_employees(include_candidates=True)
        if emp.browser_port
    }
    port = _CDP_PORT_START
    while port in used or _port_in_use(port):
        port += 1
    return port


def _command_uses_profile(command: str, profile_dir: Path) -> bool:
    expected = str(profile_dir.expanduser().resolve())
    try:
        parts = shlex.split(command)
    except ValueError:
        parts = command.split()
    for idx, part in enumerate(parts):
        if part == "--user-data-dir" and idx + 1 < len(parts):
            raw = parts[idx + 1]
        elif part.startswith("--user-data-dir="):
            raw = part.split("=", 1)[1]
        else:
            continue
        try:
            actual = str(Path(raw.strip("\"'")).expanduser().resolve())
        except OSError:
            actual = raw
        return actual == expected
    return False


def _cdp_profile_matches(port: int, profile_dir: Path) -> bool:
    try:
        proc = subprocess.run(
            ["ps", "-axo", "command="],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return False
    marker = f"--remote-debugging-port={port}"
    return any(
        marker in line and _command_uses_profile(line, profile_dir)
        for line in proc.stdout.splitlines()
    )


def _open_tab(port: int, url: str) -> None:
    encoded = quote(url, safe="")
    req = Request(f"http://127.0.0.1:{port}/json/new?{encoded}", method="PUT")
    try:
        with urlopen(req, timeout=2):
            return
    except OSError:
        return


def _wait_for_cdp(port: int) -> None:
    for _ in range(_CDP_WAIT_SECONDS * 2):
        if _cdp_is_running(port):
            return
        time.sleep(0.5)
    raise RuntimeError(
        f"Chrome did not expose CDP on http://127.0.0.1:{port} within {_CDP_WAIT_SECONDS}s."
    )


def open_employee_browser(
    employee: Employee, *, url: str | None = None
) -> dict[str, Any]:
    """Open (or reuse) this employee's isolated Chrome profile with CDP enabled."""
    if not _CHROME_APP.exists():
        raise RuntimeError(
            "Google Chrome was not found at /Applications/Google Chrome.app."
        )

    if not employee.browser_port:
        employee.browser_port = _allocate_port()
        hr.save_employee(employee)

    port = employee.browser_port
    profile_dir = (employee.dir_path / "chrome-profile").resolve()
    profile_dir.mkdir(parents=True, exist_ok=True)

    if _cdp_is_running(port):
        if not _cdp_profile_matches(port, profile_dir):
            raise RuntimeError(
                f"Another browser is already listening on port {port} with a different profile."
            )
        if url:
            _open_tab(port, url)
        return {
            "cdp_url": cdp_url(employee),
            "profile_dir": str(profile_dir),
            "already_running": True,
        }

    args = [
        f"--user-data-dir={profile_dir}",
        f"--remote-debugging-port={port}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if url:
        args.append(url)

    # Launch via macOS `open` so Chrome runs in the user's desktop session with Keychain access
    # for encrypting/persisting this profile's own cookies & logins across restarts.
    subprocess.run(["open", "-na", str(_CHROME_APP), "--args", *args], check=True)
    _wait_for_cdp(port)
    return {
        "cdp_url": cdp_url(employee),
        "profile_dir": str(profile_dir),
        "already_running": False,
    }
