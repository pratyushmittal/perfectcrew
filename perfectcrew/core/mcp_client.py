"""Stateless per-employee remote HTTP MCP client & OAuth 2.1 browser login."""

from __future__ import annotations

import asyncio
import json
import webbrowser
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Event, Thread
from typing import Any
from urllib.parse import parse_qs, urlparse

from mcp import Client, types
from mcp.client.auth import (
    AuthorizationCodeResult,
    OAuthClientProvider,
    OAuthFlowError,
    TokenStorage,
)
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
from mcp.shared.auth import (
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from pydantic import AnyUrl

from perfectcrew import __version__
from perfectcrew.core.hr import GrantedMCPServer
from perfectcrew.core.utils import atomic_write_text, slugify

_MCP_CALL_TIMEOUT_SECONDS = 60.0
_MCP_LOGIN_TIMEOUT_SECONDS = 180.0
_CALLBACK_PATH = "/callback"


def _flatten_exceptions(exc: BaseException) -> list[BaseException]:
    if isinstance(exc, BaseExceptionGroup):
        leaves: list[BaseException] = []
        for sub in exc.exceptions:
            leaves.extend(_flatten_exceptions(sub))
        return leaves
    return [exc]


def format_mcp_error(exc: BaseException) -> str:
    """Format an MCP error cleanly, unwrapping any TaskGroup `ExceptionGroup` wrapper."""
    leaves = _flatten_exceptions(exc)
    parts: list[str] = []
    for leaf in leaves:
        msg = str(leaf).strip()
        label = f"{type(leaf).__name__}: {msg}" if msg else type(leaf).__name__
        if label not in parts:
            parts.append(label)
    return "; ".join(parts) or f"{type(exc).__name__}: {exc}"


def _mcp_auth_file(employee_root: Path, server_id: str) -> Path:
    return employee_root / "mcp-auth" / f"{slugify(server_id, fallback='mcp')}.json"


def delete_mcp_auth(employee_root: Path, server_id: str) -> None:
    """Remove persisted OAuth tokens/client info for a removed MCP server, if any."""
    _mcp_auth_file(employee_root, server_id).unlink(missing_ok=True)


class _FileTokenStorage(TokenStorage):
    """Persist MCP OAuth tokens and client registration info per employee & server (`0o600`)."""

    def __init__(self, path: Path, *, fresh_login: bool = False) -> None:
        self._path = path
        # Kept separate because OAuth registration calls `set_client_info` before `get_tokens`.
        self._ignore_tokens = fresh_login
        self._ignore_client_info = fresh_login

    def _read(self) -> dict[str, Any]:
        if not self._path.exists():
            return {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _update(self, key: str, value: dict[str, Any]) -> None:
        data = self._read()
        data[key] = value
        atomic_write_text(self._path, json.dumps(data, indent=2) + "\n", mode=0o600)

    async def get_tokens(self) -> OAuthToken | None:
        if self._ignore_tokens:
            return None
        raw = self._read().get("tokens")
        return OAuthToken.model_validate(raw) if isinstance(raw, dict) else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self._ignore_tokens = False
        self._update("tokens", tokens.model_dump(mode="json", exclude_none=True))

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        if self._ignore_client_info:
            return None
        raw = self._read().get("client_info")
        if not isinstance(raw, dict):
            return None
        return OAuthClientInformationFull.model_validate(raw)

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._ignore_client_info = False
        self._update(
            "client_info", client_info.model_dump(mode="json", exclude_none=True)
        )


def _oauth_provider(
    server: GrantedMCPServer,
    employee_root: Path,
    *,
    redirect_uri: str = "http://127.0.0.1/callback",
    redirect_handler: Callable[[str], Awaitable[None]] | None = None,
    callback_handler: Callable[[], Awaitable[AuthorizationCodeResult]] | None = None,
) -> OAuthClientProvider:
    metadata = OAuthClientMetadata(
        client_name="Perfect Crew",
        redirect_uris=[AnyUrl(redirect_uri)],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
    )
    return OAuthClientProvider(
        server_url=server.url,
        client_metadata=metadata,
        storage=_FileTokenStorage(
            _mcp_auth_file(employee_root, server.id),
            fresh_login=redirect_handler is not None,
        ),
        redirect_handler=redirect_handler,
        callback_handler=callback_handler,
    )


def _convert_call_result(result: types.CallToolResult) -> str:
    parts: list[str] = []
    for block in result.content:
        if isinstance(block, types.TextContent):
            parts.append(block.text)
        elif isinstance(block, types.ImageContent):
            parts.append(
                f"[Image returned: {block.mime_type}, {len(block.data)} base64 bytes]"
            )
        elif isinstance(block, types.EmbeddedResource):
            res = block.resource
            parts.append(
                res.text
                if isinstance(res, types.TextResourceContents)
                else f"[Binary resource {res.uri}]"
            )
        elif isinstance(block, types.ResourceLink):
            parts.append(f"{block.name} ({block.uri})")
        else:
            parts.append(str(block))
    if not parts and result.structured_content is not None:
        text = json.dumps(result.structured_content, ensure_ascii=False)
        return f"Error: {text}" if result.is_error else text
    text = "\n".join(parts)
    return (
        f"Error: {text or 'tool returned an error'}"
        if result.is_error
        else (text or "(no output)")
    )


@asynccontextmanager
async def _open_client(
    server: GrantedMCPServer,
    employee_root: Path,
    *,
    oauth_provider: OAuthClientProvider | None = None,
    read_timeout_seconds: float = _MCP_CALL_TIMEOUT_SECONDS,
) -> AsyncGenerator[Client, None]:
    if not server.url:
        raise ValueError(f"MCP server '{server.name}' has no URL configured.")
    auth = oauth_provider or (
        _oauth_provider(server, employee_root) if server.oauth else None
    )
    async with create_mcp_http_client(auth=auth) as http_client:
        target = streamable_http_client(server.url, http_client=http_client)
        async with Client(
            target,
            mode="auto",
            client_info=types.Implementation(name="perfectcrew", version=__version__),
            read_timeout_seconds=read_timeout_seconds,
        ) as client:
            yield client


async def list_mcp_tools(
    server: GrantedMCPServer, employee_root: Path
) -> list[types.Tool]:
    """Fetch the tool definitions currently exposed by a remote MCP server."""
    async with _open_client(server, employee_root, read_timeout_seconds=30.0) as client:
        listed = await asyncio.wait_for(client.list_tools(), timeout=30.0)
        return list(listed.tools)


async def call_mcp_tool(
    server: GrantedMCPServer,
    employee_root: Path,
    tool_name: str,
    arguments: dict[str, Any],
) -> str:
    """Invoke a single tool on a remote MCP server and return its text result."""
    async with _open_client(server, employee_root) as client:
        result = await asyncio.wait_for(
            client.call_tool(tool_name, arguments or None),
            timeout=_MCP_CALL_TIMEOUT_SECONDS,
        )
        return _convert_call_result(result)


@dataclass(slots=True)
class _CallbackState:
    code: str = ""
    state: str | None = None
    iss: str | None = None
    error: str = ""
    done: Event = field(default_factory=Event)


def _start_callback_server(
    callback_state: _CallbackState,
) -> tuple[HTTPServer, Thread, str]:
    """Spin up a temporary localhost HTTP server to catch the OAuth redirect callback."""

    def _page(title: str, body: str) -> bytes:
        return (
            f"<html><body style='font-family:-apple-system,sans-serif;padding:40px;text-align:center'>"
            f"<h2>{title}</h2><p>{body}</p></body></html>"
        ).encode()

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != _CALLBACK_PATH:
                self._reply(
                    404, _page("MCP Connection Failed", "Invalid callback path.")
                )
                return

            params = parse_qs(parsed.query)
            err = next(iter(params.get("error", [])), "")
            if err:
                callback_state.error = (
                    next(iter(params.get("error_description", [])), "") or err
                )
            else:
                code = next(iter(params.get("code", [])), "")
                if not code:
                    callback_state.error = "Missing authorization code."
                else:
                    callback_state.code = code
                    callback_state.state = next(iter(params.get("state", [])), None)
                    callback_state.iss = next(iter(params.get("iss", [])), None)
            callback_state.done.set()

            if callback_state.error:
                self._reply(
                    400,
                    _page(
                        "MCP Connection Failed",
                        "You can close this tab and check Perfect Crew for details.",
                    ),
                )
            else:
                self._reply(
                    200,
                    _page(
                        "MCP Connected",
                        "You can close this tab and return to Perfect Crew.",
                    ),
                )

        def _reply(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), CallbackHandler)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{port}{_CALLBACK_PATH}"


async def connect_mcp_server(
    server: GrantedMCPServer,
    employee_root: Path,
) -> list[str]:
    """Connect (running OAuth browser login if enabled) and return discovered tool names."""
    if not server.url:
        raise ValueError(f"MCP server '{server.name}' has no URL configured.")

    http_server: HTTPServer | None = None
    thread: Thread | None = None
    provider: OAuthClientProvider | None = None
    read_timeout = 30.0

    if server.oauth:
        callback_state = _CallbackState()
        http_server, thread, redirect_uri = _start_callback_server(callback_state)

        async def redirect_handler(authorization_url: str) -> None:
            webbrowser.open(authorization_url)

        async def callback_handler() -> AuthorizationCodeResult:
            completed = await asyncio.to_thread(
                callback_state.done.wait, _MCP_LOGIN_TIMEOUT_SECONDS
            )
            if not completed:
                raise OAuthFlowError(
                    "MCP OAuth login timed out waiting for browser callback."
                )
            if callback_state.error:
                raise OAuthFlowError(callback_state.error)
            return AuthorizationCodeResult(
                code=callback_state.code,
                state=callback_state.state,
                iss=callback_state.iss,
            )

        provider = _oauth_provider(
            server,
            employee_root,
            redirect_uri=redirect_uri,
            redirect_handler=redirect_handler,
            callback_handler=callback_handler,
        )
        read_timeout = _MCP_LOGIN_TIMEOUT_SECONDS

    try:
        async with _open_client(
            server,
            employee_root,
            oauth_provider=provider,
            read_timeout_seconds=read_timeout,
        ) as client:
            listed = await asyncio.wait_for(client.list_tools(), timeout=30.0)
            return [t.name for t in listed.tools]
    finally:
        if http_server is not None:
            http_server.shutdown()
            http_server.server_close()
        if thread is not None:
            thread.join(timeout=1)
