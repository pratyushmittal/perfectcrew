"""Per-employee Chrome browser profile launched outside the sandbox and controlled over CDP."""

from __future__ import annotations

import json
import os
import plistlib
import shlex
import signal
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
_CHROME_BIN = _CHROME_APP / "Contents/MacOS/Google Chrome"
_CDP_PORT_START = 9223
_CDP_WAIT_SECONDS = 15
_STOP_WAIT_SECONDS = 5


def cdp_url(employee: Employee) -> str:
    return f"http://127.0.0.1:{employee.browser_port}" if employee.browser_port else ""


def _chrome_user_agent() -> str:
    """Build a normal macOS Chrome User-Agent matching the installed Chrome major version."""
    major = "130"
    info_plist = _CHROME_APP / "Contents" / "Info.plist"
    try:
        data = plistlib.loads(info_plist.read_bytes())
        version = str(data.get("CFBundleShortVersionString") or "").strip()
        if version and version.split(".", 1)[0].isdigit():
            major = version.split(".", 1)[0]
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    return (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        f"AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"
    )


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


def _find_profile_process(port: int, profile_dir: Path) -> tuple[int, bool] | None:
    """Return `(pid, is_headless)` for the main Chrome process using `port` and `profile_dir`."""
    try:
        proc = subprocess.run(
            ["ps", "-axo", "pid=,command="],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    marker = f"--remote-debugging-port={port}"
    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line or marker not in line or "--type=" in line:
            continue
        pid_str, _, command = line.partition(" ")
        if not command or not _command_uses_profile(command, profile_dir):
            continue
        try:
            pid = int(pid_str)
        except ValueError:
            continue
        is_headless = "--headless" in command
        return pid, is_headless
    return None


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _stop_browser_process(pid: int, port: int) -> None:
    """Gracefully stop a headless Chrome instance so the profile lock & port are released."""
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return

    deadline = time.monotonic() + _STOP_WAIT_SECONDS
    while time.monotonic() < deadline:
        if not _pid_alive(pid) and not _port_in_use(port):
            return
        time.sleep(0.15)

    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    for _ in range(20):
        if not _pid_alive(pid) and not _port_in_use(port):
            return
        time.sleep(0.1)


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
    employee: Employee, *, url: str | None = None, headless: bool = False
) -> dict[str, Any]:
    """Open (or reuse) this employee's isolated Chrome profile with CDP enabled.

    When `headless=True` (used by the employee's `open_browser` tool), Chrome launches
    silently via `--headless=new` without stealing screen focus, and reuses any already-
    running headless or visible browser for this profile.

    When `headless=False` (used when the user clicks Open Browser in the UI), any existing
    headless instance for this profile is cleanly closed and relaunched visibly so the user
    can inspect or sign into websites.
    """
    if not _CHROME_APP.exists() or not _CHROME_BIN.exists():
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
        found = _find_profile_process(port, profile_dir)
        if found is None:
            raise RuntimeError(
                f"Another browser is already listening on port {port} with a different profile."
            )
        pid, is_headless = found
        if not headless and is_headless:
            _stop_browser_process(pid, port)
        else:
            if url:
                _open_tab(port, url)
            return {
                "cdp_url": cdp_url(employee),
                "profile_dir": str(profile_dir),
                "already_running": True,
                "headless": is_headless,
            }

    args = [
        f"--user-data-dir={profile_dir}",
        f"--remote-debugging-port={port}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if url:
        args.append(url)

    if headless:
        # Launch Chrome directly with `--headless=new` in the user's login session (keeps Keychain
        # cookie access while avoiding any window, Dock bounce, or focus steal). Override the
        # default `HeadlessChrome/...` User-Agent with the installed desktop Chrome UA so sites
        # like X don't reject headless requests.
        subprocess.Popen(
            [
                str(_CHROME_BIN),
                "--headless=new",
                f"--user-agent={_chrome_user_agent()}",
                "--window-size=1440,900",
                *args,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    else:
        # Launch via macOS `open` so visible Chrome comes forward in the user's desktop session
        # with Keychain access for encrypting/persisting this profile's cookies & logins.
        subprocess.run(["open", "-na", str(_CHROME_APP), "--args", *args], check=True)

    _wait_for_cdp(port)
    return {
        "cdp_url": cdp_url(employee),
        "profile_dir": str(profile_dir),
        "already_running": False,
        "headless": headless,
    }
