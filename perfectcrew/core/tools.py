"""Callable-AI compatible tools for Perfect Crew employees."""

import asyncio
import base64
import json
import mimetypes
import os
import subprocess
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from callable_ai import ToolCallResult
from openai import AsyncOpenAI
from openai.types.images_response import ImagesResponse

from perfectcrew.core.browser import cdp_url, open_employee_browser
from perfectcrew.core.config import get_api_key
from perfectcrew.core.hr import Employee, GrantedDirectory
from perfectcrew.core.mcp_client import call_mcp_tool, format_mcp_error, list_mcp_tools

_MAX_SHELL_OUTPUT = 12_000
_MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB cap for images loaded or edited by tools
_IMAGE_MODEL = "gpt-image-2.6-sunburst"
_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
_SUPPORTED_IMAGE_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def _clipped_text(value: str | bytes | None) -> str:
    """Decode tool output to text and trim the middle if it exceeds `_MAX_SHELL_OUTPUT` characters."""
    if isinstance(value, bytes):
        value = value.decode(errors="replace")
    value = value or ""
    if len(value) <= _MAX_SHELL_OUTPUT:
        return value
    half = _MAX_SHELL_OUTPUT // 2
    cut = len(value) - 2 * half
    return (
        f"{value[:half]}\n[... {cut:,} characters cut from the middle; "
        f"re-run with a narrower command ...]\n{value[-half:]}"
    )


def _granted_dirs(employee: Employee) -> list[GrantedDirectory]:
    return [d for d in employee.permissions.directories if d.granted and d.path.strip()]


def _is_sandbox_readable_path_dir(
    entry: str, *, home: Path, local_dir: Path, workspace: Path
) -> bool:
    """Keep system dirs, `~/.local/*`, and `workspace/*`, dropping blocked host `$HOME` venvs/shims."""
    try:
        resolved = Path(entry).expanduser().resolve()
    except OSError:
        return False
    if not resolved.is_relative_to(home):
        return True
    return resolved.is_relative_to(local_dir) or resolved.is_relative_to(workspace)


def _tool_env(workspace: Path, browser_cdp: str = "") -> dict[str, str]:
    """Build a minimal subprocess env for sandboxed bash (hiding host secrets; pointing HOME/TMPDIR at workspace)."""
    home = Path.home().resolve()
    local_dir = (home / ".local").resolve()
    ws = workspace.resolve()
    tmp_dir = ws / ".tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # Put the employee's own workspace venv (if created) ahead of Homebrew, `~/.local/bin`,
    # and standard macOS system bins so tools like `python`/`pip`/`playwright` resolve cleanly.
    preferred: list[str] = []
    ws_venv_bin = ws / ".venv" / "bin"
    if ws_venv_bin.is_dir():
        preferred.append(str(ws_venv_bin))
    preferred.extend(
        [
            "/opt/homebrew/bin",
            "/usr/local/bin",
            str(local_dir / "bin"),
            "/usr/bin",
            "/bin",
            "/usr/sbin",
            "/sbin",
        ]
    )

    # Usually the employee creates their own `.venv/bin/` inside their workspace (allowed).
    # The inherited `PATH` from the process running the app also includes entries outside the
    # workspace (such as the app repo's `.venv/bin/`), which the sandbox blocks from reading
    # or writing. Merge `preferred` with inherited `PATH`, deduplicating and dropping those
    # blocked `$HOME` paths.
    ordered: list[str] = []
    seen: set[str] = set()
    for p in preferred + [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]:
        if p in seen:
            continue
        if not _is_sandbox_readable_path_dir(
            p, home=home, local_dir=local_dir, workspace=ws
        ):
            continue
        seen.add(p)
        ordered.append(p)

    env = {
        "PATH": os.pathsep.join(ordered),
        "HOME": str(ws),
        "TMPDIR": str(tmp_dir),
        "LANG": "en_US.UTF-8",
        "PYTHONUNBUFFERED": "1",
    }
    if browser_cdp:
        env["BROWSER_CDP_URL"] = browser_cdp
    return env


def _sandbox_quote(path: Path) -> str:
    """Resolve symlinks and escape a filesystem path for embedding in a Seatbelt Scheme string literal."""
    return str(path.resolve()).replace("\\", "\\\\").replace('"', '\\"')


def _sandbox_profile(workspace: Path, granted_dirs: list[GrantedDirectory]) -> str:
    """Build a macOS Seatbelt (`sandbox-exec`) policy scoping bash to workspace + granted dirs.

    What this sandbox allows and blocks:
    - Filesystem writes: denied everywhere except `/dev`, the employee's `workspace`, and
      explicitly granted `read_write` directories.
    - Filesystem reads: system paths (`/bin`, `/usr`, `/System`, `/opt/homebrew`, etc.) are
      readable so standard binaries work, while the user's entire `$HOME` (SSH keys,
      `~/.perfectcrew/config.json`, other employees, Documents, browser profiles) is denied
      except `~/.local` (read-only), `workspace`, and granted `read` / `read_write` dirs.
    - Network & env: outbound network is allowed (`curl`, `git`, `uv`, etc.), while env vars
      are stripped to a minimal set with `HOME` and `TMPDIR` pointed at `workspace`.
    - CLI tools available: macOS system tools (`/bin`, `/usr/bin`), Homebrew (`/opt/homebrew/bin`,
      `/usr/local/bin`), and read-only `~/.local/bin` (e.g. `uv`). Toolchains living in other
      `$HOME` dotfiles (`~/.nvm`, `~/.cargo`, `~/.pyenv`) and user credentials (`~/.ssh`,
      `~/.config/gh`) are not visible inside the sandbox.
    - Browsers (Chrome / Playwright): cannot launch Chrome directly inside this sandbox
      (blocked by design to protect your personal profile in `~/Library/Application Support/Google/Chrome`).
      Instead, Perfect Crew launches a dedicated per-employee Chrome profile outside the sandbox
      with CDP enabled, and the sandboxed shell connects to it over localhost (`$BROWSER_CDP_URL`).
    """
    home = Path.home().resolve()
    lines = [
        "(version 1)",
        "(allow default)",
        # Block all writes globally except /dev, the employee's workspace, and read_write granted dirs.
        "(deny file-write*)",
        '(allow file-write* (subpath "/dev"))',
        # Hide the user's home directory (SSH keys, config.json, other employees) by default.
        f'(deny file-read* (subpath "{_sandbox_quote(home)}"))',
        "(allow file-read-metadata)",
        # Keep user-installed CLI tools (e.g. uv in ~/.local/bin) readable.
        f'(allow file-read* (subpath "{_sandbox_quote(home / ".local")}"))',
        # Full read/write inside the employee's own workspace.
        f'(allow file-read* (subpath "{_sandbox_quote(workspace)}"))',
        f'(allow file-write* (subpath "{_sandbox_quote(workspace)}"))',
    ]
    for directory in granted_dirs:
        target = Path(directory.path).expanduser().resolve()
        lines.append(f'(allow file-read* (subpath "{_sandbox_quote(target)}"))')
        if directory.access_mode == "read_write":
            lines.append(f'(allow file-write* (subpath "{_sandbox_quote(target)}"))')
    return "\n".join(lines)


def _read_allowed_image(image_path: str, employee: Employee) -> tuple[Path, str, bytes]:
    workspace = employee.workspace_path.expanduser().resolve()
    allowed_roots = [
        workspace,
        *[Path(d.path).expanduser().resolve() for d in _granted_dirs(employee)],
    ]
    raw = Path(image_path).expanduser()
    target = (raw if raw.is_absolute() else workspace / raw).resolve()
    if not any(target.is_relative_to(root) for root in allowed_roots):
        raise ValueError(
            "image_path is outside your workspace and granted directories."
        )
    if not target.is_file():
        raise ValueError(f"image file not found: {image_path}")

    mime_type = (
        _SUPPORTED_IMAGE_MIMES.get(target.suffix.lower())
        or mimetypes.guess_type(target.name)[0]
    )
    if mime_type is None or mime_type not in _SUPPORTED_IMAGE_MIMES.values():
        raise ValueError(
            f"unsupported image format '{target.suffix}'. Use png, jpeg, gif, or webp."
        )
    data = target.read_bytes()
    if len(data) > _MAX_IMAGE_BYTES:
        raise ValueError(
            f"image is too large ({len(data):,} bytes; max {_MAX_IMAGE_BYTES:,})."
        )
    return target, mime_type, data


def shell_context(employee: Employee) -> str:
    """Build per-employee sandbox notes embedded into `run_shell_call`'s docstring."""
    workspace = employee.workspace_path.expanduser().resolve()
    granted_dirs = _granted_dirs(employee)
    browser_cdp = cdp_url(employee)

    notes = [
        f"Working directory (cwd & $HOME): {workspace} ($TMPDIR is {workspace / '.tmp'})."
    ]
    if granted_dirs:
        dir_list = ", ".join(f"{d.path} ({d.access_mode})" for d in granted_dirs)
        notes.append(f"Granted directories: {dir_list}.")
    if browser_cdp:
        notes.append(
            f"Browser CDP: {browser_cdp} ($BROWSER_CDP_URL; call `open_browser` first if not reachable)."
        )
    # Indent continuation lines by 4 spaces so `inspect.cleandoc` keeps `Args:` aligned.
    return "\n    ".join(notes)


async def run_shell_call(
    command: str, intent: str, timeout_seconds: int, *, employee: Employee
) -> ToolCallResult:
    """Run a bash command inside your macOS sandbox and return stdout, stderr, and exit_code as JSON.
    {context}

    Args:
        - command: Bash command to execute.
        - intent: Short one-line summary of why you are running this command.
        - timeout_seconds: Timeout in seconds before killing the command (1 to 300).
    """
    workspace = employee.workspace_path.expanduser().resolve()
    profile = _sandbox_profile(workspace, _granted_dirs(employee))
    env = _tool_env(workspace, cdp_url(employee))
    timeout_sec = max(1, min(timeout_seconds, 300))

    def _run() -> dict[str, Any]:
        try:
            proc = subprocess.run(
                ["/usr/bin/sandbox-exec", "-p", profile, "/bin/bash", "-c", command],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                text=False,
                timeout=timeout_sec,
                cwd=str(workspace),
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            return {
                "stdout": _clipped_text(exc.stdout),
                "stderr": _clipped_text(exc.stderr),
                "exit_code": None,
                "timed_out": True,
            }
        except Exception as exc:
            return {
                "stdout": "",
                "stderr": f"{type(exc).__name__}: {exc}",
                "exit_code": None,
                "timed_out": False,
            }
        return {
            "stdout": _clipped_text(proc.stdout),
            "stderr": _clipped_text(proc.stderr),
            "exit_code": proc.returncode,
            "timed_out": False,
        }

    result = await asyncio.to_thread(_run)
    return {"content": json.dumps(result)}


async def load_image(image_path: str, *, employee: Employee) -> ToolCallResult:
    """Load a local image (png, jpeg, gif, or webp) from your workspace or granted folders so you can inspect screenshots and visuals.

    Args:
        - image_path: Relative path inside your workspace, or absolute path inside a granted directory.
    """
    try:
        _, mime_type, data = _read_allowed_image(image_path, employee)
    except ValueError as exc:
        return {"content": f"Error: {exc}"}

    encoded = base64.b64encode(data).decode("ascii")
    # OpenAI Responses API `function_call_output.output` accepts a list of input_image items.
    return cast(
        ToolCallResult,
        {
            "content": [
                {
                    "type": "input_image",
                    "image_url": f"data:{mime_type};base64,{encoded}",
                    "detail": "auto",
                }
            ]
        },
    )


async def generate_image(
    prompt: str, referenced_image_paths: str, *, employee: Employee
) -> ToolCallResult:
    """The `generate_image` tool enables image generation from descriptions and editing of existing images based on specific instructions. Use it when:

    - The user or your work requires an image based on a scene description, such as a diagram, portrait, comic, meme, or any other visual.
    - You want to modify an existing or previously generated image with specific changes, including adding or removing elements, altering colors, improving quality/resolution, or transforming the style (e.g., cartoon, oil painting).

    Guidelines:
    - Leave `referenced_image_paths` empty when generating a brand new image.
    - For edits, put the local file path of every target image in `referenced_image_paths`.
    - If you have not seen a local image yet, use `load_image` to inspect it before editing.
    - Directly generate the image without reconfirmation or clarification unless required images are missing.
    - Always use this tool for image editing unless explicitly asked otherwise. Do not use Python for image editing unless specifically instructed.

    Args:
        - prompt: Description of the image to create or the edit to make.
        - referenced_image_paths: Newline-separated local paths of images to edit; empty string for a new image.
    """
    openai_key = get_api_key("openai")
    openrouter_key = get_api_key("openrouter")
    if not openai_key and not openrouter_key:
        return {
            "content": (
                "Error: No OpenAI or OpenRouter API key is configured. "
                "Add one in Settings to use image generation."
            )
        }

    ref_paths = [
        line.strip() for line in referenced_image_paths.splitlines() if line.strip()
    ]
    ref_files: list[tuple[str, bytes, str]] = []
    for path_str in ref_paths:
        try:
            target, mime_type, data = _read_allowed_image(path_str, employee)
        except ValueError as exc:
            return {"content": f"Error reading reference image '{path_str}': {exc}"}
        ref_files.append((target.name, data, mime_type))

    client = (
        AsyncOpenAI(api_key=openai_key, timeout=120.0)
        if openai_key
        else AsyncOpenAI(
            api_key=openrouter_key,
            base_url=_OPENROUTER_BASE_URL,
            default_headers={"X-Title": "Perfect Crew"},
            timeout=120.0,
        )
    )
    try:
        if openai_key:
            if ref_files:
                response = await client.images.edit(
                    model=_IMAGE_MODEL,
                    image=ref_files,
                    prompt=prompt,
                    quality="high",
                )
            else:
                response = await client.images.generate(
                    model=_IMAGE_MODEL,
                    prompt=prompt,
                    quality="high",
                )
        else:
            body: dict[str, Any] = {
                "model": f"openai/{_IMAGE_MODEL}",
                "prompt": prompt,
                "quality": "high",
                "response_format": "b64_json",
            }
            if ref_files:
                body["input_references"] = [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
                        },
                    }
                    for _, raw, mime in ref_files
                ]
            response = await client.post("images", body=body, cast_to=ImagesResponse)
    except Exception as exc:
        return {"content": f"Error generating image: {type(exc).__name__}: {exc}"}
    finally:
        await client.close()

    if not response.data or not response.data[0].b64_json:
        return {"content": "Error: the image service returned no image."}

    workspace = employee.workspace_path.expanduser().resolve()
    out_dir = workspace / "blog" / "assets"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"generated_{uuid4().hex[:8]}.png"
    b64_data = response.data[0].b64_json.split(",", 1)[-1]
    out_path.write_bytes(base64.b64decode(b64_data))

    rel = out_path.relative_to(workspace).as_posix()
    url = f"/api/employees/{employee.id}/files/{rel}"
    return {
        "content": f"Generated image saved at `{out_path}`\n![{out_path.name}]({url})"
    }


async def open_browser(url: str, *, employee: Employee) -> ToolCallResult:
    """Start a headless CDP-enabled Chrome browser with logged-in sessions (or reuse one already running). Connect from shell using Playwright `connect_over_cdp` and reuse `browser.contexts[0]` (do not launch Chrome directly).

    Args:
        - url: URL to open in a tab, or empty string to just ensure Chrome is running.
    """
    try:
        info = await asyncio.to_thread(
            open_employee_browser, employee, url=url.strip() or None, headless=True
        )
    except Exception as exc:
        return {"content": f"Error opening browser: {type(exc).__name__}: {exc}"}
    return {
        "content": (
            f"Chrome is running with CDP at {info['cdp_url']} "
            "(connect with Playwright `connect_over_cdp` and reuse `browser.contexts[0]`)."
        )
    }


def _short_description(text: str, limit: int = 160) -> str:
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if len(first_line) <= limit:
        return first_line
    return first_line[: limit - 1].rstrip() + "…"


async def mcp_list_tools(
    server_name: str, tool_names: str, *, employee: Employee
) -> ToolCallResult:
    """List tools on a connected MCP server (connected: {available}). Pass empty `tool_names` for a compact name + summary list, or comma-separated tool names to fetch full JSON input schemas before calling `mcp_call_tool`.

    Args:
        - server_name: MCP server id, or 'all' to list all connected servers.
        - tool_names: Comma-separated tool names to inspect full input schemas for, or empty string for a compact summary list.
    """
    servers = {s.id: s for s in employee.permissions.mcp_servers if s.enabled}
    available = ", ".join(sorted(servers)) or "none"
    target_ids = (
        list(servers)
        if server_name == "all" or not server_name.strip()
        else [server_name]
    )
    requested = {name.strip() for name in tool_names.split(",") if name.strip()}
    result: dict[str, Any] = {}
    for sid in target_ids:
        srv = servers.get(sid)
        if srv is None:
            return {"content": f"Unknown MCP server '{sid}'. Connected: {available}"}
        try:
            listed = await list_mcp_tools(srv, employee.dir_path)
            if requested:
                matched = [t for t in listed if t.name in requested]
                if matched:
                    result[sid] = [
                        {
                            "name": t.name,
                            "description": t.description or t.title or "",
                            "input_schema": t.input_schema,
                        }
                        for t in matched
                    ]
                else:
                    names = ", ".join(t.name for t in listed) or "none"
                    result[sid] = (
                        f"No matching tools for {', '.join(sorted(requested))}. "
                        f"Available: {names}"
                    )
            else:
                result[sid] = [
                    {
                        "name": t.name,
                        "description": _short_description(
                            t.description or t.title or ""
                        ),
                    }
                    for t in listed
                ]
        except Exception as exc:
            result[sid] = f"Error: {format_mcp_error(exc)}"
    return {"content": _clipped_text(json.dumps(result, ensure_ascii=False, indent=2))}


async def mcp_call_tool(
    server_name: str, tool_name: str, arguments_json: str, *, employee: Employee
) -> ToolCallResult:
    """Invoke a tool on one of your connected MCP servers (connected: {available}).

    Args:
        - server_name: Connected MCP server id.
        - tool_name: Exact tool name on that MCP server.
        - arguments_json: JSON object string of arguments matching the tool's input_schema (use '{{}}' if none).
    """
    servers = {s.id: s for s in employee.permissions.mcp_servers if s.enabled}
    available = ", ".join(sorted(servers)) or "none"
    srv = servers.get(server_name)
    if srv is None:
        return {
            "content": f"Unknown MCP server '{server_name}'. Connected: {available}"
        }
    try:
        args = json.loads(arguments_json) if arguments_json.strip() else {}
        if not isinstance(args, dict):
            return {"content": "Error: arguments_json must decode to a JSON object."}
    except json.JSONDecodeError as exc:
        return {"content": f"Error: invalid JSON in arguments_json: {exc}"}

    try:
        output = await call_mcp_tool(srv, employee.dir_path, tool_name, args)
        return {"content": _clipped_text(output)}
    except Exception as exc:
        return {
            "content": f"Error calling MCP tool {server_name}.{tool_name}: {format_mcp_error(exc)}"
        }
