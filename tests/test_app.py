"""End-to-end tests for Perfect Crew v1 POC."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from callable_ai.responses import _get_response_tools_definition
from fastapi.testclient import TestClient

from perfectcrew import server
from perfectcrew.core import ai_models, hr, tools, work
from perfectcrew.core.config import Config, load_config, save_config
from perfectcrew.core.hr import (
    Employee,
    EmployeePermissions,
    GrantedDirectory,
    GrantedMCPServer,
)
from perfectcrew.core.llm_calls.auditions import (
    BrowserLoginRequest,
    CandidatePitch,
    DirectoryPermissionRequest,
    MCPPermissionRequest,
    PermissionsPlan,
)


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "perfectcrew-home"
    monkeypatch.setenv("PERFECTCREW_HOME", str(home))
    monkeypatch.setattr(server, "_ENABLE_SCHEDULER", False)
    save_config(
        Config(
            openrouter_api_key="sk-or-dummy-000000000000",
            openai_api_key="",
            gemini_api_key="AIza-dummy-000000000000",
            about="Small indie studio building fast local-first tools.",
        )
    )
    return home


def test_static_ui_and_config_redaction(isolated_env: Path) -> None:
    with TestClient(server.app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}

        html = client.get("/")
        assert html.status_code == 200
        assert "Perfect Crew" in html.text
        assert "/static/alpine.min.js" in html.text

        alpine = client.get("/static/alpine.min.js")
        assert alpine.status_code == 200
        assert len(alpine.content) > 10_000
        assert client.get("/static/fonts/mona-sans.css").status_code == 200
        assert client.get("/static/fonts/mona-sans.woff2").status_code == 200
        assert client.get("/static/avatars.js").status_code == 200
        assert client.get("/static/icons.svg").status_code == 200
        assert client.get("/static/favicon.svg").status_code == 200
        assert client.get("/static/scenes/cove.webp").status_code == 200

        cfg_resp = client.get("/api/config").json()
        assert cfg_resp["configured"]["openrouter"] is True
        assert cfg_resp["configured"]["gemini"] is True
        assert cfg_resp["configured"]["about"] is True
        assert "indie studio" in cfg_resp["about"]
        assert "000000000000" not in cfg_resp["openrouter_api_key"]
        assert "000000000000" not in cfg_resp["gemini_api_key"]
        assert len(cfg_resp["models"]) == len(ai_models.AUDITION_MODELS)

        # Updating `about` with blank API key fields keeps existing saved keys intact.
        updated = client.put(
            "/api/config",
            json={
                "openrouter_api_key": "",
                "openai_api_key": "",
                "gemini_api_key": "",
                "about": "Updated studio bio.",
            },
        )
        assert updated.status_code == 200
        assert updated.json()["configured"]["openrouter"] is True
        assert updated.json()["configured"]["gemini"] is True
        assert updated.json()["about"] == "Updated studio bio."

        # Saving a new Gemini key persists and redacts it while leaving other keys untouched.
        updated_gemini = client.put(
            "/api/config",
            json={"gemini_api_key": "AIza-new-secret-999999"},
        )
        assert updated_gemini.status_code == 200
        assert "999999" not in updated_gemini.json()["gemini_api_key"]
        assert load_config().gemini_api_key == "AIza-new-secret-999999"


def test_full_hiring_permissions_day1_and_chat_flow(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @asynccontextmanager
    async def fake_get_client(_ai_model: Any):
        yield SimpleNamespace()

    async def fake_get_structured_response(
        *,
        ai_model: Any,
        input: Any,
        tools: Any,
        text_format: Any,
        client: Any,
        reasoning_effort: Any,
        prompt_cache_key: str,
        instructions: str | None = None,
    ):
        assert instructions
        if text_format is CandidatePitch:
            assert "indie studio" in str(input[0].get("content", ""))
            pitch = CandidatePitch(
                employee_name="Maya" if "gpt" in ai_model.name else "Leo",
                role_title="Security Officer 007",
                pitch_points=[
                    "I audit logs daily with structured scripts.",
                    "I spot leaked secrets before deployment.",
                    "I summarize risks in plain English with zero silent errors.",
                ],
                permissions=PermissionsPlan(
                    summary="Grant me read access to your app repo and optionally connect GitHub MCP.",
                    directories=[
                        DirectoryPermissionRequest(
                            id="app_repo",
                            label="Application Repo",
                            why_needed="Scan configs and logs for anomalies.",
                            access_mode="read",
                        )
                    ],
                    mcp_servers=[
                        MCPPermissionRequest(
                            id="github",
                            name="GitHub",
                            why_needed="Check open security alerts and PRs.",
                            url="https://api.githubcopilot.com/mcp/",
                            oauth=True,
                        )
                    ],
                    browser_logins=[
                        BrowserLoginRequest(
                            id="x_twitter",
                            name="X (Twitter)",
                            url="https://x.com/login",
                            why_needed="Post updates and monitor mentions via Chrome.",
                        )
                    ],
                ),
            )
            # Simulate encrypted reasoning + assistant message appended by Responses API.
            input.append(
                {
                    "type": "reasoning",
                    "id": "rs_audition",
                    "encrypted_content": "ENC_THINKING_BLOB",
                    "summary": [],
                }
            )
            input.append(
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {"type": "output_text", "text": pitch.model_dump_json()}
                    ],
                }
            )
            yield SimpleNamespace(output_parsed=pitch), 0.0042
        else:
            raise AssertionError(f"Unexpected text_format: {text_format}")

    async def fake_get_response(
        *,
        ai_model: Any,
        input: Any,
        tools: Any,
        client: Any,
        reasoning_effort: Any,
        prompt_cache_key: str,
        instructions: str | None = None,
    ):
        assert instructions and "Maya" in instructions
        # Metadata keys saved in history.json are stripped before replaying back to the LLM.
        for item in input:
            assert "timestamp" not in item
            assert "response_id" not in item
            assert "usage" not in item
        # Encrypted reasoning from Turn 1 stays intact across Day 1 and chat!
        assert any(
            item.get("type") == "reasoning"
            and item.get("encrypted_content") == "ENC_THINKING_BLOB"
            for item in input
        )
        tool_map = {getattr(t, "__name__", ""): t for t in tools}
        if "run_shell_call" in tool_map:
            cmd = (
                "cat <<'EOF' > blog/2026-12-19.md\n"
                "# Day 1 Security Audit\n\n"
                "- Audited granted folder successfully.\n"
                "- No exposed `.env` keys found.\n"
                "EOF"
            )
            input.append(
                {
                    "type": "function_call",
                    "call_id": "call_1",
                    "name": "run_shell_call",
                    "arguments": json.dumps({"command": cmd}),
                }
            )
            out = await tool_map["run_shell_call"](cmd, "write day 1 blog entry", 5)
            input.append(
                {
                    "type": "function_call_output",
                    "call_id": "call_1",
                    "output": out["content"],
                }
            )
        reply = (
            "Day 1 complete! I audited your folder and posted my Day 1 journal entry."
        )
        input.append(
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": reply}],
            }
        )
        yield (
            SimpleNamespace(
                id="resp_day1",
                output_text=reply,
                usage={"input_tokens": 120, "output_tokens": 35},
            ),
            0.0055,
        )

    async def fake_connect_mcp(server: Any, employee_root: Path) -> list[str]:
        return ["list_alerts", "get_repository"]

    def fake_open_browser(
        employee: Employee, *, url: str | None = None
    ) -> dict[str, Any]:
        employee.browser_port = 9229
        hr.save_employee(employee)
        return {"cdp_url": "http://127.0.0.1:9229", "profile_dir": "/tmp/chrome"}

    async def _fake_aclose() -> None:
        return None

    fake_google_client = SimpleNamespace(aio=SimpleNamespace(aclose=_fake_aclose))

    monkeypatch.setattr(work, "get_client", fake_get_client)
    monkeypatch.setattr(
        work, "_callable_get_structured_response", fake_get_structured_response
    )
    monkeypatch.setattr(work, "_callable_get_response", fake_get_response)
    monkeypatch.setattr(work.google, "get_client", lambda _m: fake_google_client)
    monkeypatch.setattr(
        work.google, "get_structured_response", fake_get_structured_response
    )
    monkeypatch.setattr(work.google, "get_response", fake_get_response)
    monkeypatch.setattr("perfectcrew.server.connect_mcp_server", fake_connect_mcp)
    monkeypatch.setattr("perfectcrew.server.open_employee_browser", fake_open_browser)

    brief = {
        "job_description": "Monitor logs and audit repos for security issues.",
        "current_struggle": "Nobody reviews logs until incidents happen.",
        "success_definition": "Daily log digest and urgent alerts.",
    }

    with TestClient(server.app) as client:
        # 1. Audition creates candidate employees with live histories
        audition_resp = client.post("/api/hire/audition", json=brief)
        assert audition_resp.status_code == 200
        candidates = audition_resp.json()["candidates"]
        assert len(candidates) == len(ai_models.AUDITION_MODELS)
        assert candidates[0]["pitch"]["employee_name"] == "Maya"
        assert candidates[1]["pitch"]["employee_name"] == "Leo"
        assert candidates[0]["avatar_id"] != candidates[1]["avatar_id"]

        # Candidates don't clutter the office list before hiring
        assert client.get("/api/employees").json()["employees"] == []

        # 2. Hire first candidate -> discards unhired candidates & plans permissions on SAME history
        hire_resp = client.post(
            "/api/hire/select",
            json={"employee_id": candidates[0]["id"]},
        )
        assert hire_resp.status_code == 200
        emp = hire_resp.json()["employee"]
        emp_id = emp["id"]
        assert emp["name"] == "Maya"
        assert emp["status"] == "onboarding"
        assert len(emp["permissions"]["directories"]) == 1
        assert len(emp["permissions"]["mcp_servers"]) == 1
        assert len(emp["permissions"]["browser_logins"]) == 1
        # Unhired candidates were removed from index.json and disk
        assert len(hr.get_employees(include_candidates=True)) == 1
        # Instructions live on employee.instructions, never duplicated in history.json
        hired = hr.get_employee(emp_id)
        assert all(item.get("role") != "system" for item in work.get_history(hired))

        # 3. Grant directory & connect MCP
        emp["permissions"]["directories"][0]["granted"] = True
        emp["permissions"]["directories"][0]["path"] = str(isolated_env)
        perm_resp = client.put(
            f"/api/employees/{emp_id}/permissions",
            json=emp["permissions"],
        )
        assert perm_resp.status_code == 200

        mcp_resp = client.post(f"/api/employees/{emp_id}/mcp/github/connect")
        assert mcp_resp.status_code == 200
        assert mcp_resp.json()["connected"] is True
        assert mcp_resp.json()["tools"] == ["list_alerts", "get_repository"]

        # 3b. Open employee's isolated Chrome profile for the requested browser login
        browser_resp = client.post(
            f"/api/employees/{emp_id}/browser/open",
            json={"login_id": "x_twitter"},
        )
        assert browser_resp.status_code == 200
        browser_data = browser_resp.json()
        assert browser_data["cdp_url"] == "http://127.0.0.1:9229"
        assert browser_data["employee"]["browser_port"] == 9229
        assert (
            browser_data["employee"]["permissions"]["browser_logins"][0]["granted"]
            is True
        )

        # 4. Run Day 1 synchronously & verify markdown blog entry in workspace/blog/
        day1_resp = client.post(f"/api/employees/{emp_id}/day1?sync=true")
        assert day1_resp.status_code == 200
        day1_data = day1_resp.json()
        assert day1_data["employee"]["status"] == "active"
        assert len(day1_data["blog_entries"]) == 1
        assert day1_data["blog_entries"][0]["filename"] == "2026-12-19.md"
        assert day1_data["blog_entries"][0]["title"] == "Day 1 Security Audit"
        hired_after_day1 = hr.get_employee(emp_id)
        assert any(
            "https://x.com/login" in str(item.get("content", ""))
            for item in work.get_history(hired_after_day1)
        )
        shell_tool = next(
            t
            for t in work._build_employee_tools(hired_after_day1)
            if getattr(t, "__name__", "") == "run_shell_call"
        )
        shell_defn = _get_response_tools_definition(shell_tool)
        assert shell_defn["type"] == "function"
        shell_desc = shell_defn["description"]
        assert shell_desc and "http://127.0.0.1:9229" in shell_desc
        assert str(isolated_env) in shell_desc

        # 5. Chat follow-up & verify raw history is returned (with no system message stored)
        chat_resp = client.post(
            f"/api/employees/{emp_id}/chat",
            json={"message": "Any updates?"},
        )
        assert chat_resp.status_code == 200
        history = chat_resp.json()["history"]
        assert len(history) >= 6
        assert all(item.get("role") != "system" for item in history)
        assert all("timestamp" in item for item in history)
        assert any(
            item.get("response_id") == "resp_day1"
            and item.get("usage", {}).get("input_tokens") == 120
            for item in history
        )
        assert any(item.get("type") == "function_call" for item in history)

        # 6. Office list shows hired employee & avatar switching works
        office = client.get("/api/employees").json()["employees"]
        assert len(office) == 1
        assert office[0]["id"] == emp_id
        assert 0 <= office[0]["avatar_id"] < 24

        avatar_resp = client.patch(
            f"/api/employees/{emp_id}/avatar", json={"avatar_id": 5}
        )
        assert avatar_resp.status_code == 200
        assert avatar_resp.json()["employee"]["avatar_id"] == 5
        assert (
            client.patch(
                f"/api/employees/{emp_id}/avatar", json={"avatar_id": 99}
            ).status_code
            == 400
        )


@pytest.mark.asyncio
async def test_shell_tool_and_blog_entries(isolated_env: Path, tmp_path: Path) -> None:
    ro_dir = tmp_path / "ro-data"
    rw_dir = tmp_path / "rw-data"
    ro_dir.mkdir()
    rw_dir.mkdir()
    (ro_dir / "note.txt").write_text("read-only-ok", encoding="utf-8")

    emp = Employee(
        id="test-emp",
        model_name="openai/gpt-6.3-astra",
        avatar_id=0,
        permissions=EmployeePermissions(
            directories=[
                GrantedDirectory(
                    id="ro",
                    label="RO",
                    access_mode="read",
                    path=str(ro_dir),
                    granted=True,
                ),
                GrantedDirectory(
                    id="rw",
                    label="RW",
                    access_mode="read_write",
                    path=str(rw_dir),
                    granted=True,
                ),
            ]
        ),
    )
    workspace = emp.workspace_path

    res = await tools.run_shell_call(
        "echo hello-perfectcrew > hello.txt && cat hello.txt",
        "write in workspace",
        5,
        employee=emp,
    )
    payload = json.loads(res["content"])
    assert payload["exit_code"] == 0
    assert "hello-perfectcrew" in payload["stdout"]

    # Granted read-only directory: read succeeds, write is blocked by macOS Seatbelt
    ro_read = json.loads(
        (
            await tools.run_shell_call(
                f"cat {ro_dir}/note.txt", "read ro", 5, employee=emp
            )
        )["content"]
    )
    assert ro_read["exit_code"] == 0
    assert "read-only-ok" in ro_read["stdout"]

    ro_write = json.loads(
        (
            await tools.run_shell_call(
                f"echo nope > {ro_dir}/blocked.txt", "write ro", 5, employee=emp
            )
        )["content"]
    )
    assert ro_write["exit_code"] != 0
    assert not (ro_dir / "blocked.txt").exists()

    # Granted read_write directory: write succeeds
    rw_write = json.loads(
        (
            await tools.run_shell_call(
                f"echo ok > {rw_dir}/allowed.txt", "write rw", 5, employee=emp
            )
        )["content"]
    )
    assert rw_write["exit_code"] == 0
    assert (rw_dir / "allowed.txt").read_text(encoding="utf-8").strip() == "ok"

    # Real $HOME is blocked from writes by the sandbox
    home_write = json.loads(
        (
            await tools.run_shell_call(
                f"touch {Path.home()}/.perfectcrew-sandbox-probe",
                "probe home",
                5,
                employee=emp,
            )
        )["content"]
    )
    assert home_write["exit_code"] != 0

    # load_image works on workspace & granted dirs, and blocks outside paths
    png_bytes = b"\x89PNG\r\n\x1a\n"
    (workspace / "shot.png").write_bytes(png_bytes)
    outside = tmp_path / "secret.png"
    outside.write_bytes(png_bytes)

    loaded = await tools.load_image("shot.png", employee=emp)
    assert isinstance(loaded["content"], list)
    assert loaded["content"][0]["type"] == "input_image"
    assert loaded["content"][0]["image_url"].startswith("data:image/png;base64,")

    blocked = await tools.load_image(str(outside), employee=emp)
    assert "outside" in blocked["content"]

    (workspace / "blog" / "2026-12-18.md").write_text(
        "# Earlier Note\n\n- Old item\n", encoding="utf-8"
    )
    (workspace / "blog" / "2026-12-19.md").write_text(
        "# Latest Note\n\n- Fresh discovery\n", encoding="utf-8"
    )
    entries = hr.get_blog_entries(emp)
    assert [e["filename"] for e in entries] == ["2026-12-19.md", "2026-12-18.md"]
    assert entries[0]["title"] == "Latest Note"


def test_all_tools_compatible_with_callable_ai_schema(isolated_env: Path) -> None:
    emp = Employee(
        id="schema-emp",
        model_name="openai/gpt-6.3-astra",
        avatar_id=0,
        browser_port=9229,
        permissions=EmployeePermissions(
            mcp_servers=[
                GrantedMCPServer(
                    id="github",
                    name="GitHub",
                    url="https://api.githubcopilot.com/mcp/",
                    enabled=True,
                )
            ]
        ),
    )

    employee_tools = work._build_employee_tools(emp)
    function_names = set()
    hosted_types = set()
    for tool in employee_tools:
        defn = _get_response_tools_definition(tool)
        if defn["type"] == "function":
            function_names.add(defn["name"])
            assert defn["strict"] is True
        else:
            hosted_types.add(defn["type"])

    assert "web_search" in hosted_types
    assert {
        "run_shell_call",
        "load_image",
        "generate_image",
        "open_browser",
        "mcp_list_tools",
        "mcp_call_tool",
    }.issubset(function_names)


def test_config_preserves_corrupted_file_and_permissions(isolated_env: Path) -> None:
    cfg_file = isolated_env / "config.json"
    assert (cfg_file.stat().st_mode & 0o777) == 0o600

    bad_content = "{ invalid json"
    cfg_file.write_text(bad_content, encoding="utf-8")
    loaded = load_config()
    assert loaded == Config()
    assert cfg_file.read_text(encoding="utf-8") == bad_content


def test_file_serving_blocks_prefix_traversal_and_missing_employee(
    isolated_env: Path,
) -> None:
    emp = Employee(
        id="stale-emp",
        name="Maya",
        role_title="Security Officer",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        status="active",
    )
    hr.save_employee(emp)

    sibling = emp.dir_path / "workspace2"
    sibling.mkdir(parents=True, exist_ok=True)
    (sibling / "secret.txt").write_text("top-secret", encoding="utf-8")

    with TestClient(server.app) as client:
        detail = client.get("/api/employees/stale-emp").json()
        assert detail["employee"]["status"] == "active"

        traversal = client.get(
            "/api/employees/stale-emp/files/../workspace2/secret.txt"
        )
        assert traversal.status_code == 404

        ghost = client.get("/api/employees/does-not-exist/files/a.txt")
        assert ghost.status_code == 404
        assert not (isolated_env / "employees" / "does-not-exist").exists()


def test_startup_resumes_interrupted_employee_when_scheduler_enabled(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resumed_calls: list[dict[str, Any]] = []

    async def fake_get_response(
        employee: Employee,
        history: Any,
        **kwargs: Any,
    ) -> tuple[Any, float]:
        resumed_calls.append({"employee_id": employee.id, "history": history, **kwargs})
        return SimpleNamespace(output_text="Resumed."), 0.0

    monkeypatch.setattr(server, "_ENABLE_SCHEDULER", True)
    monkeypatch.setattr(server.scheduler, "start", lambda: None)

    async def fake_stop() -> None:
        return None

    monkeypatch.setattr(server.scheduler, "stop", fake_stop)
    monkeypatch.setattr(work, "get_response", fake_get_response)

    emp = Employee(
        id="interrupted-emp",
        name="Maya",
        role_title="Security Officer",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        status="active",
    )
    hr.save_employee(emp)
    # Pending user turn on disk with no assistant reply -> detected as interrupted mid-turn.
    work.save_history(emp, [{"role": "user", "content": "Run a full audit."}])

    with TestClient(server.app) as client:
        assert client.get("/api/health").status_code == 200

    assert len(resumed_calls) == 1
    assert resumed_calls[0]["employee_id"] == "interrupted-emp"
    assert "disconnected" in resumed_calls[0]["history"][-1]["content"].lower()


@pytest.mark.asyncio
async def test_scheduler_triggers_checkin_reschedule_and_daily_blog(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import UTC, datetime, timedelta

    from perfectcrew.core import scheduler

    calls: list[str] = []

    async def fake_checkin(employee: Employee) -> tuple[Any, float]:
        calls.append(f"checkin:{employee.id}")
        employee.next_run_at = None
        hr.save_employee(employee)
        return SimpleNamespace(output_text="Checked in."), 0.0

    async def fake_ask_next(employee: Employee) -> tuple[Any, float]:
        calls.append(f"schedule:{employee.id}")
        employee.next_run_at = (datetime.now(UTC) + timedelta(hours=6)).isoformat()
        hr.save_employee(employee)
        return SimpleNamespace(output_text="Scheduled."), 0.0

    async def fake_blog(employee: Employee) -> tuple[Any, float]:
        calls.append(f"blog:{employee.id}")
        (employee.workspace_path / "blog" / "2026-12-20.md").write_text(
            "# Note\n\nAll good.\n", encoding="utf-8"
        )
        return SimpleNamespace(output_text="Blog updated."), 0.0

    monkeypatch.setattr(scheduler, "run_checkin", fake_checkin)
    monkeypatch.setattr(scheduler, "ask_next_checkin", fake_ask_next)
    monkeypatch.setattr(scheduler, "run_update_blog", fake_blog)

    now = datetime.now(UTC)
    emp = Employee(
        id="blog-emp",
        name="Maya",
        role_title="Security Officer",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        status="active",
        last_run_at=(now - timedelta(hours=1)).isoformat(),
        next_run_at=(now - timedelta(minutes=1)).isoformat(),
    )
    hr.save_employee(emp)

    # 1. Overdue next_run_at -> runs check-in nudge (which clears next_run_at)
    await scheduler._run_scheduled_employee("blog-emp")
    # 2. next_run_at is now None -> asks employee when to nudge next
    await scheduler._run_scheduled_employee("blog-emp")
    # 3. next_run_at is now in the future, worked within 24h & no blog -> runs daily blog
    await scheduler._run_scheduled_employee("blog-emp")
    # 4. Blog is fresh and next_run_at is in the future -> nothing to do
    await scheduler._run_scheduled_employee("blog-emp")

    assert calls == [
        "checkin:blog-emp",
        "schedule:blog-emp",
        "blog:blog-emp",
    ]

    # 5. If a blog run finishes without creating a file, cooldown prevents a 30s retry loop
    (emp.workspace_path / "blog" / "2026-12-20.md").unlink()

    async def fake_noop_blog(employee: Employee) -> tuple[Any, float]:
        calls.append(f"noop-blog:{employee.id}")
        return SimpleNamespace(output_text="Skipped."), 0.0

    monkeypatch.setattr(scheduler, "run_update_blog", fake_noop_blog)
    await scheduler._run_scheduled_employee("blog-emp")
    await scheduler._run_scheduled_employee("blog-emp")
    assert calls[-1] == "noop-blog:blog-emp"
    assert calls.count("noop-blog:blog-emp") == 1
    scheduler._blog_retry_after.clear()


@pytest.mark.asyncio
async def test_get_response_closes_dangling_tool_calls_before_replay(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_inputs: list[list[Any]] = []

    @asynccontextmanager
    async def fake_get_client(_ai_model: Any):
        yield SimpleNamespace()

    async def fake_get_response(
        *,
        ai_model: Any,
        input: Any,
        tools: Any,
        client: Any,
        reasoning_effort: Any,
        prompt_cache_key: str,
        instructions: str | None = None,
    ):
        captured_inputs.append(list(input))
        reply = "Recovered cleanly."
        input.append(
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": reply}],
            }
        )
        yield SimpleNamespace(id="resp_rec", output_text=reply), 0.001

    monkeypatch.setattr(work, "get_client", fake_get_client)
    monkeypatch.setattr(work, "_callable_get_response", fake_get_response)

    emp = Employee(
        id="crash-emp",
        name="Maya",
        role_title="Security Officer",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        status="active",
    )
    hr.save_employee(emp)

    # Simulate crash right after a tool call was recorded, followed by a resume user turn.
    dangling_history = cast(
        Any,
        [
            {"role": "user", "content": "Check logs."},
            {
                "type": "function_call",
                "call_id": "call_interrupted",
                "name": "run_shell_call",
                "arguments": '{"command": "ls"}',
            },
            {"role": "user", "content": "[Automated Resume]\nPlease continue."},
        ],
    )
    await work.get_response(emp, dangling_history)

    assert len(captured_inputs) == 1
    sent = captured_inputs[0]
    assert [item.get("type") or item.get("role") for item in sent] == [
        "user",
        "function_call",
        "function_call_output",
        "user",
    ]
    assert sent[2]["call_id"] == "call_interrupted"
    assert "Interrupted" in sent[2]["output"]


@pytest.mark.asyncio
async def test_self_scheduled_checkin_and_nudge_cycle(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import UTC, datetime, timedelta

    from perfectcrew.core.llm_calls.ask_next_checkin import (
        _NextCheckin,
        ask_next_checkin,
    )
    from perfectcrew.core.llm_calls.checkin import run_checkin

    emp = Employee(
        id="sched-emp",
        name="Maya",
        role_title="Security Officer",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        status="active",
    )
    hr.save_employee(emp)

    scripted_schedules = iter(
        [
            _NextCheckin(
                next_checkin_minutes=5, reason="clamped floor"
            ).model_dump_json(),
            f'Note {{ignored}} and {{"ok": true}} then ```json\n{_NextCheckin(next_checkin_minutes=20 * 24 * 60, reason="clamped ceiling").model_dump_json()}\n```',
            _NextCheckin(next_checkin_minutes=0, reason=None).model_dump_json(),
            _NextCheckin(
                next_checkin_minutes=180,
                reason="Check replies on today's post",
            ).model_dump_json(),
            _NextCheckin(
                next_checkin_minutes=90,
                reason="Follow up after check-in",
            ).model_dump_json(),
        ]
    )
    captured_nudge_prompts: list[str] = []

    @asynccontextmanager
    async def fake_get_client(_ai_model: Any):
        yield SimpleNamespace()

    async def fake_get_response(
        *,
        ai_model: Any,
        input: Any,
        tools: Any,
        client: Any,
        reasoning_effort: Any,
        prompt_cache_key: str,
        instructions: str | None = None,
    ):
        last_prompt = str(input[-1].get("content", ""))
        if "[Automated Schedule Check" in last_prompt:
            reply = next(scripted_schedules)
        else:
            captured_nudge_prompts.append(last_prompt)
            reply = "Checked replies, all good."
        input.append(
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": reply}],
            }
        )
        yield SimpleNamespace(id="resp_nudge", output_text=reply), 0.001

    monkeypatch.setattr(work, "get_client", fake_get_client)
    monkeypatch.setattr(work, "_callable_get_response", fake_get_response)

    # 1. Floor clamp (5m -> >= 15m); schedule decision is persisted in history without bumping last_run_at
    await ask_next_checkin(emp)
    saved = hr.get_employee(emp.id)
    assert datetime.fromisoformat(saved.next_run_at or "") >= datetime.now(
        UTC
    ) + timedelta(minutes=14)
    assert len(work.get_history(saved)) == 2
    assert saved.last_run_at is None

    # 2. Ceiling clamp (20d -> <= 7d)
    await ask_next_checkin(saved)
    saved = hr.get_employee(emp.id)
    assert datetime.fromisoformat(saved.next_run_at or "") <= datetime.now(
        UTC
    ) + timedelta(days=7, minutes=1)

    # 3. Invalid/non-positive minutes (0) falls back to 24h with empty reason
    await ask_next_checkin(saved)
    saved = hr.get_employee(emp.id)
    assert datetime.fromisoformat(saved.next_run_at or "") >= datetime.now(
        UTC
    ) + timedelta(hours=23)
    assert saved.next_run_reason == ""

    # 4. Normal minutes + reason is persisted
    await ask_next_checkin(saved)
    saved = hr.get_employee(emp.id)
    scheduled_at = saved.next_run_at
    assert scheduled_at is not None
    assert (
        datetime.now(UTC) + timedelta(minutes=175)
        <= datetime.fromisoformat(scheduled_at)
        <= datetime.now(UTC) + timedelta(minutes=185)
    )
    assert saved.next_run_reason == "Check replies on today's post"

    # 5. Regular user chat preserves the future self-scheduled reminder
    await work.get_response(saved, [{"role": "user", "content": "Quick question"}])
    after_chat = hr.get_employee(emp.id)
    assert after_chat.next_run_at == scheduled_at
    assert after_chat.next_run_reason == "Check replies on today's post"

    # 6. Nudge passes the reminder reason in plain prose and immediately schedules the next run
    await run_checkin(after_chat)
    assert "Check replies on today's post" in captured_nudge_prompts[-1]
    after_nudge = hr.get_employee(emp.id)
    assert after_nudge.next_run_at is not None
    assert (
        datetime.now(UTC) + timedelta(minutes=85)
        <= datetime.fromisoformat(after_nudge.next_run_at)
        <= datetime.now(UTC) + timedelta(minutes=95)
    )
    assert after_nudge.next_run_reason == "Follow up after check-in"

    # 7. When automatic check-ins are disabled, manual run_checkin does not auto-reschedule
    after_nudge.schedule_enabled = False
    hr.save_employee(after_nudge)
    await run_checkin(after_nudge)
    after_manual = hr.get_employee(emp.id)
    assert after_manual.next_run_at is None
    assert after_manual.next_run_reason == ""


@pytest.mark.asyncio
async def test_browser_headless_tool_and_visible_restart(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from perfectcrew.core import browser

    emp = Employee(
        id="browser-emp",
        name="Maya",
        role_title="Researcher",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        browser_port=9235,
        status="active",
    )
    hr.save_employee(emp)

    # 1. `open_browser` tool requests headless mode
    tool_calls: list[dict[str, Any]] = []

    def fake_open_for_tool(
        employee: Employee, *, url: str | None = None, headless: bool = False
    ) -> dict[str, Any]:
        tool_calls.append({"url": url, "headless": headless})
        return {"cdp_url": "http://127.0.0.1:9235", "profile_dir": "/tmp/p"}

    monkeypatch.setattr(tools, "open_employee_browser", fake_open_for_tool)
    res = await tools.open_browser("https://example.com", employee=emp)
    assert "http://127.0.0.1:9235" in res["content"]
    assert tool_calls == [{"url": "https://example.com", "headless": True}]

    # 2. Opening visibly when already running headless stops the headless PID and relaunches visibly
    events: list[str] = []
    monkeypatch.setattr(browser, "_CHROME_APP", isolated_env)
    monkeypatch.setattr(browser, "_CHROME_BIN", isolated_env)
    monkeypatch.setattr(browser, "_cdp_is_running", lambda port: True)
    monkeypatch.setattr(browser, "_wait_for_cdp", lambda port: events.append("wait"))
    monkeypatch.setattr(
        browser,
        "_stop_browser_process",
        lambda pid, port: events.append(f"stop:{pid}:{port}"),
    )
    monkeypatch.setattr(
        browser,
        "_open_tab",
        lambda port, url: events.append(f"tab:{url}"),
    )

    def fake_run(cmd: list[str], **kwargs: Any) -> Any:
        events.append(f"run:{cmd[0]}")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(browser.subprocess, "run", fake_run)

    # Running headless (pid 4242) -> user clicks Open Browser (headless=False) -> stops & relaunches
    monkeypatch.setattr(browser, "_find_profile_process", lambda port, p: (4242, True))
    info = browser.open_employee_browser(emp, url="https://x.com", headless=False)
    assert info["already_running"] is False
    assert info["headless"] is False
    assert events == ["stop:4242:9235", "run:open", "wait"]

    # Running visibly (pid 4243) -> employee calls headless=True -> reuses visible browser without stopping
    events.clear()
    monkeypatch.setattr(browser, "_find_profile_process", lambda port, p: (4243, False))
    reused = browser.open_employee_browser(
        emp, url="https://news.ycombinator.com", headless=True
    )
    assert reused["already_running"] is True
    assert reused["headless"] is False
    assert events == ["tab:https://news.ycombinator.com"]

    # Starting fresh in headless mode overrides the HeadlessChrome User-Agent with desktop Chrome
    popen_cmds: list[list[str]] = []
    monkeypatch.setattr(browser, "_cdp_is_running", lambda port: False)
    monkeypatch.setattr(
        browser.subprocess,
        "Popen",
        lambda cmd, **kwargs: popen_cmds.append(cmd),
    )
    fresh = browser.open_employee_browser(emp, headless=True)
    assert fresh["already_running"] is False
    assert fresh["headless"] is True
    assert len(popen_cmds) == 1
    ua_arg = next(a for a in popen_cmds[0] if a.startswith("--user-agent="))
    assert "Chrome/" in ua_arg and "HeadlessChrome" not in ua_arg


@pytest.mark.asyncio
async def test_sandbox_env_compact_mcp_and_replay_pruning(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from perfectcrew.core import mcp_client

    emp = Employee(
        id="polish-emp",
        name="Ziggy",
        role_title="Researcher",
        avatar_id=0,
        model_name="anthropic/claude-opus-5.5",
        browser_port=9236,
        permissions=EmployeePermissions(
            mcp_servers=[
                GrantedMCPServer(
                    id="canva",
                    name="Canva",
                    url="https://mcp.canva.com/mcp",
                    enabled=True,
                    connected=True,
                )
            ]
        ),
        status="active",
    )
    ws = emp.workspace_path
    ws_venv = ws / ".venv" / "bin"
    ws_venv.mkdir(parents=True)

    # 1. `_tool_env` strips blocked host `$HOME` venvs from PATH and isolates TMPDIR in workspace/.tmp
    blocked_host_venv = str(Path.home() / "Websites" / "perfectcrew" / ".venv" / "bin")
    monkeypatch.setenv(
        "PATH",
        f"{blocked_host_venv}:/opt/homebrew/bin:{Path.home() / '.local' / 'bin'}:/usr/bin:/bin",
    )
    env = tools._tool_env(ws, "http://127.0.0.1:9236")
    path_parts = env["PATH"].split(":")
    assert blocked_host_venv not in path_parts
    assert path_parts[0] == str(ws_venv.resolve())
    assert env["HOME"] == str(ws.resolve())
    assert env["TMPDIR"] == str((ws / ".tmp").resolve())
    assert (ws / ".tmp").is_dir()

    # 2. `shell_context` stays cache-stable (static hint without probing CDP on every turn)
    ctx = tools.shell_context(emp)
    assert "http://127.0.0.1:9236" in ctx
    assert "open_browser" in ctx

    # 3. `mcp_list_tools` returns compact list by default and full schemas only when requested
    fake_tools = [
        SimpleNamespace(
            name="create-design",
            title="Create",
            description="Create a design.\nLong details here.",
            input_schema={
                "type": "object",
                "properties": {"title": {"type": "string"}},
            },
        ),
        SimpleNamespace(
            name="export-design",
            title="Export",
            description="Export a design.",
            input_schema={"type": "object", "properties": {"id": {"type": "string"}}},
        ),
    ]

    async def fake_list_mcp_tools(_srv: Any, _root: Path) -> list[Any]:
        return fake_tools

    monkeypatch.setattr(tools, "list_mcp_tools", fake_list_mcp_tools)

    compact = json.loads(
        (await tools.mcp_list_tools("canva", "", employee=emp))["content"]
    )
    assert len(compact["canva"]) == 2
    assert "input_schema" not in compact["canva"][0]
    assert compact["canva"][0]["description"] == "Create a design."

    detailed = json.loads(
        (await tools.mcp_list_tools("canva", "export-design", employee=emp))["content"]
    )
    assert [t["name"] for t in detailed["canva"]] == ["export-design"]
    assert "input_schema" in detailed["canva"][0]

    typo = json.loads(
        (await tools.mcp_list_tools("canva", "missing-tool", employee=emp))["content"]
    )
    assert "Available: create-design, export-design" in typo["canva"]

    # 4. `format_mcp_error` unwraps nested TaskGroup ExceptionGroups
    nested = ExceptionGroup(
        "unhandled errors in a TaskGroup",
        [RuntimeError("HTTP 404 Not Found")],
    )
    assert mcp_client.format_mcp_error(nested) == "RuntimeError: HTTP 404 Not Found"

    # 5. `_optimize_llm_input` omits images older than 1h, keeps all recent images, and trims oversized legacy tool outputs
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    stale_ts = (now - timedelta(hours=2)).isoformat()
    recent_ts = (now - timedelta(minutes=5)).isoformat()
    history_items: list[dict[str, Any]] = [
        {
            "type": "function_call_output",
            "call_id": "big_mcp",
            "timestamp": stale_ts,
            "output": "x" * 40_000,
        },
        {
            "type": "function_call_output",
            "call_id": "big_recent",
            "timestamp": recent_ts,
            "output": "y" * 40_000,
        },
        {
            "type": "function_call_output",
            "call_id": "img_stale",
            "timestamp": stale_ts,
            "output": [
                {"type": "input_image", "image_url": "data:image/png;base64,OLD"}
            ],
        },
        {
            "type": "function_call_output",
            "call_id": "img_recent_1",
            "timestamp": recent_ts,
            "output": [
                {"type": "input_image", "image_url": "data:image/png;base64,AAA"}
            ],
        },
        {
            "type": "function_call_output",
            "call_id": "img_recent_2",
            "timestamp": recent_ts,
            "output": [
                {"type": "input_image", "image_url": "data:image/png;base64,BBB"}
            ],
        },
        {
            "type": "function_call_output",
            "call_id": "img_recent_3",
            "timestamp": recent_ts,
            "output": [
                {"type": "input_image", "image_url": "data:image/png;base64,CCC"}
            ],
        },
    ]
    prepared = work._optimize_llm_input(history_items)
    assert len(prepared[0]["output"]) < 25_000
    assert "omitted from older tool output" in prepared[0]["output"]
    assert len(prepared[1]["output"]) == 40_000
    assert isinstance(prepared[2]["output"], str)
    assert "Previously viewed image omitted" in prepared[2]["output"]
    assert isinstance(prepared[3]["output"], list)
    assert isinstance(prepared[4]["output"], list)
    assert isinstance(prepared[5]["output"], list)


@pytest.mark.asyncio
async def test_attention_header_flag_dismiss_and_auto_clear(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emp = Employee(
        id="attn-emp",
        name="Maya",
        role_title="Social Media Manager",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        status="active",
    )
    hr.save_employee(emp)

    replies = iter(
        [
            "Drafted 3 posts.\n\n=== Need Action ===\nPlease sign into X (2FA expired).",
            "=== Important ===\nNeed login again.",
        ]
    )

    @asynccontextmanager
    async def fake_get_client(_ai_model: Any):
        yield SimpleNamespace()

    async def fake_get_response(
        *,
        ai_model: Any,
        input: Any,
        tools: Any,
        client: Any,
        reasoning_effort: Any,
        prompt_cache_key: str,
        instructions: str | None = None,
    ):
        reply = next(replies)
        input.append(
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": reply}],
            }
        )
        yield SimpleNamespace(id="resp_attn", output_text=reply), 0.001

    monkeypatch.setattr(work, "get_client", fake_get_client)
    monkeypatch.setattr(work, "_callable_get_response", fake_get_response)

    await work.get_response(emp, [{"role": "user", "content": "Check X."}])

    with TestClient(server.app) as client:
        listed = client.get("/api/employees").json()["employees"]
        assert listed[0]["status"] == "attention"
        assert listed[0]["attention_note"] == "Please sign into X (2FA expired)."

        dismissed = client.delete(f"/api/employees/{emp.id}/attention")
        assert dismissed.status_code == 200
        assert dismissed.json()["employee"]["status"] == "active"
        assert dismissed.json()["employee"]["attention_note"] == ""

        # Re-flag via `=== Important ===` and verify opening the browser auto-clears it
        await work.get_response(emp, [{"role": "user", "content": "Try again."}])
        assert hr.get_employee(emp.id).attention_note == "Need login again."
        monkeypatch.setattr(
            "perfectcrew.server.open_employee_browser",
            lambda _e, *, url=None: {
                "cdp_url": "http://127.0.0.1:9240",
                "profile_dir": "/tmp/chrome",
            },
        )
        opened = client.post(f"/api/employees/{emp.id}/browser/open", json={})
        assert opened.status_code == 200
        assert opened.json()["employee"]["status"] == "active"
        assert opened.json()["employee"]["attention_note"] == ""


def test_employee_ssh_public_key_endpoint(isolated_env: Path) -> None:
    emp = Employee(
        id="ssh-emp",
        name="Astra",
        role_title="Engineer",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        status="active",
    )
    hr.save_employee(emp)

    with TestClient(server.app) as client:
        first = client.post(f"/api/employees/{emp.id}/ssh-key")
        assert first.status_code == 200
        pub_key = first.json()["public_key"]
        assert pub_key.startswith("ssh-ed25519 ")
        assert pub_key.endswith("astra@perfectcrew")

        ssh_dir = emp.workspace_path / ".ssh"
        priv_key = ssh_dir / "id_ed25519"
        assert (ssh_dir.stat().st_mode & 0o777) == 0o700
        assert (priv_key.stat().st_mode & 0o777) == 0o600

        # Subsequent calls reuse the same keypair instead of regenerating
        second = client.post(f"/api/employees/{emp.id}/ssh-key")
        assert second.status_code == 200
        assert second.json()["public_key"] == pub_key


def test_removing_mcp_server_cleans_up_auth_file(isolated_env: Path) -> None:
    emp = Employee(
        id="mcp-emp",
        name="Ziggy",
        role_title="Growth",
        avatar_id=1,
        model_name="openai/gpt-6.3-astra",
        status="active",
        permissions=EmployeePermissions(
            mcp_servers=[
                GrantedMCPServer(
                    id="wrong_mcp",
                    name="Wrong MCP",
                    url="https://wrong.example/mcp",
                    oauth=True,
                    connected=True,
                ),
                GrantedMCPServer(
                    id="keep_mcp",
                    name="Keep MCP",
                    url="https://keep.example/mcp",
                    oauth=True,
                    connected=True,
                ),
            ]
        ),
    )
    hr.save_employee(emp)
    auth_dir = emp.dir_path / "mcp-auth"
    auth_dir.mkdir(parents=True, exist_ok=True)
    wrong_auth = auth_dir / "wrong-mcp.json"
    keep_auth = auth_dir / "keep-mcp.json"
    wrong_auth.write_text('{"tokens": {}}', encoding="utf-8")
    keep_auth.write_text('{"tokens": {}}', encoding="utf-8")

    with TestClient(server.app) as client:
        resp = client.put(
            f"/api/employees/{emp.id}/permissions",
            json={
                "mcp_servers": [
                    {
                        "id": "keep_mcp",
                        "name": "Keep MCP",
                        "url": "https://keep.example/mcp",
                        "oauth": True,
                        "connected": True,
                    }
                ],
                "directories": [],
                "browser_logins": [],
                "summary": "",
            },
        )
        assert resp.status_code == 200
        remaining = resp.json()["employee"]["permissions"]["mcp_servers"]
        assert [s["id"] for s in remaining] == ["keep_mcp"]

    assert not wrong_auth.exists()
    assert keep_auth.exists()


def test_has_unfinished_turn_detects_commentary_phase(isolated_env: Path) -> None:
    emp = Employee(
        id="phase-emp",
        name="Astra",
        role_title="Growth",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        status="active",
    )
    hr.save_employee(emp)

    # Intermediate GPT-6.3 commentary message means the turn did NOT finish yet
    work.save_history(
        emp,
        [
            {"role": "user", "content": "Investigate bug"},
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "phase": "commentary",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Replaying in MySQL…",
                        "annotations": [],
                    }
                ],
            },
        ],
    )
    assert work.has_unfinished_turn(emp) is True

    # Final answer (with or without explicit phase) marks the turn complete
    work.save_history(
        emp,
        [
            {"role": "user", "content": "Investigate bug"},
            {
                "id": "msg_2",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "phase": "final_answer",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Opened PR #1872.",
                        "annotations": [],
                    }
                ],
            },
        ],
    )
    assert work.has_unfinished_turn(emp) is False


@pytest.mark.asyncio
async def test_chat_images_and_history_update_time(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import base64
    from datetime import UTC, datetime, timedelta

    from perfectcrew.core import chat_images

    emp = Employee(
        id="img-emp",
        name="Maya",
        role_title="Designer",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        status="active",
    )
    hr.save_employee(emp)

    # Minimal valid 1x1 PNG
    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    png_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

    captured_inputs: list[Any] = []

    @asynccontextmanager
    async def fake_get_client(_ai_model: Any):
        yield SimpleNamespace()

    async def fake_get_response(
        *,
        ai_model: Any,
        input: Any,
        tools: Any,
        client: Any,
        reasoning_effort: Any,
        prompt_cache_key: str,
        instructions: str | None = None,
    ):
        captured_inputs.append(json.loads(json.dumps(list(input))))
        reply = "Looks clean!"
        input.append(
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": reply}],
            }
        )
        yield SimpleNamespace(id="resp_img", output_text=reply), 0.001

    monkeypatch.setattr(work, "get_client", fake_get_client)
    monkeypatch.setattr(work, "_callable_get_response", fake_get_response)

    with TestClient(server.app) as client:
        # 1. Validation: bad MIME / bad magic bytes / >4 images rejected
        bad = client.post(
            f"/api/employees/{emp.id}/chat",
            json={"message": "", "images": ["data:image/png;base64,bm90YXBuZw=="]},
        )
        assert bad.status_code == 400
        too_many = client.post(
            f"/api/employees/{emp.id}/chat",
            json={"message": "", "images": [png_url] * (chat_images.MAX_IMAGES + 1)},
        )
        assert too_many.status_code == 400

        # 2. Valid image + caption saved under workspace/chat-images/ and expanded for LLM
        ok = client.post(
            f"/api/employees/{emp.id}/chat",
            json={"message": "Check this screenshot", "images": [png_url]},
        )
        assert ok.status_code == 200
        body = ok.json()
        updated_at = body["history_update_time"]
        assert updated_at > 0
        user_item = next(it for it in body["history"] if it.get("role") == "user")
        assert user_item["is_automated"] is False
        img_part = next(
            p for p in user_item["content"] if p.get("type") == "input_image"
        )
        rel_path = img_part["image_url"]
        assert rel_path.startswith("chat-images/")
        assert (emp.workspace_path / rel_path).is_file()

        # The LLM received base64 data URL (not raw path) and no `is_automated` metadata
        sent_user = captured_inputs[-1][0]
        assert "is_automated" not in sent_user
        assert sent_user["content"][1]["image_url"].startswith("data:image/png;base64,")

        # 3. Saved image is servable via `/files/{rel_path}`
        img_resp = client.get(f"/api/employees/{emp.id}/files/{rel_path}")
        assert img_resp.status_code == 200
        assert img_resp.content == png_bytes

        # 4. history_update_time skips history payload when unchanged
        unchanged = client.get(
            f"/api/employees/{emp.id}", params={"history_update_time": updated_at}
        ).json()
        assert unchanged["history_update_time"] == updated_at
        assert "history" not in unchanged

        # 5. Stale (>1h) chat image collapses to a `load_image` hint for the LLM
        raw_hist: list[dict[str, Any]] = json.loads(
            (emp.dir_path / "history.json").read_text(encoding="utf-8")
        )
        raw_hist[0]["timestamp"] = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        optimized = work._optimize_llm_input(raw_hist, emp)
        assert optimized[0]["content"][1]["type"] == "input_text"
        assert rel_path in optimized[0]["content"][1]["text"]

        # 6. Deleting while busy returns 409
        server._active_bg_turns.add(emp.id)
        try:
            busy_del = client.delete(f"/api/employees/{emp.id}")
            assert busy_del.status_code == 409
        finally:
            server._active_bg_turns.discard(emp.id)


@pytest.mark.asyncio
async def test_chat_compaction_auto_manual_and_repeat(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from datetime import UTC, datetime, timedelta

    from perfectcrew.core import scheduler
    from perfectcrew.core.llm_calls import compact

    emp = Employee(
        id="compact-emp",
        name="Astra",
        role_title="Growth",
        avatar_id=0,
        model_name="openai/gpt-6.3-astra",
        status="active",
        next_run_at=(datetime.now(UTC) + timedelta(hours=4)).isoformat(),
    )
    hr.save_employee(emp)

    # Empty history cannot be compacted manually
    with TestClient(server.app) as client:
        empty_resp = client.post(f"/api/employees/{emp.id}/compact")
        assert empty_resp.status_code == 400

    # Seed a realistic history with human messages, automated check-in, base64 tool output, and >=180k usage
    (emp.workspace_path / "important.txt").write_text(
        "do not lose me", encoding="utf-8"
    )
    ssh_dir = emp.workspace_path / ".ssh"
    ssh_dir.mkdir(exist_ok=True)
    (ssh_dir / "id_ed25519").write_text("PRIVATE KEY", encoding="utf-8")
    nested = emp.workspace_path / "growth"
    nested.mkdir(exist_ok=True)
    (nested / ".git").mkdir(exist_ok=True)
    (nested / "repo.txt").write_text("nested repo file", encoding="utf-8")

    work.save_history(
        emp,
        [
            {
                "role": "user",
                "content": (
                    "Hey, thanks for showing your interest in working with us. These are the details:\n\n"
                    "## About Us\nIndie investing portal.\n\n"
                    "## Job Description\nOwn growth.\n\n"
                    "## Current Struggle\nFlat traffic.\n\n"
                    "## Definition of Success\nDouble active users.\n\n"
                    "Can you please tell us:\n1. What would you do?"
                ),
                "is_automated": True,
            },
            {"role": "user", "content": "Audit circuit limits.", "is_automated": False},
            {
                "type": "function_call",
                "call_id": "call_img",
                "name": "load_image",
                "arguments": '{"image_path": "shot.png"}',
            },
            {
                "type": "function_call_output",
                "call_id": "call_img",
                "output": [
                    {
                        "type": "input_image",
                        "image_url": "data:image/png;base64,AAAA",
                        "detail": "auto",
                    }
                ],
            },
            {
                "role": "assistant",
                "content": "Done auditing.",
                "usage": {"input_tokens": 185_000, "output_tokens": 400},
            },
            {
                "role": "user",
                "content": "[Automated Check-In — 2026-12-24T10:00:00+05:30]\nPulse check.",
                "is_automated": True,
            },
            {
                "role": "assistant",
                "content": "All quiet.",
                "usage": {"input_tokens": 190_000, "output_tokens": 50},
            },
        ],
    )

    # Derived directly from history.json (stat-cached) without storing duplicate state in index.json
    assert emp.last_input_tokens == 190_000
    assert compact.needs_compaction(emp) is True
    assert (
        scheduler._pick_scheduled_action(emp, datetime.now(UTC))
        is compact.run_compaction
    )

    summaries = iter(["First hand-off summary.", "Second hand-off summary."])
    seen_tools_count: list[int] = []

    @asynccontextmanager
    async def fake_get_client(_ai_model: Any):
        yield SimpleNamespace()

    async def fake_get_response(
        *,
        ai_model: Any,
        input: Any,
        tools: Any,
        client: Any,
        reasoning_effort: Any,
        prompt_cache_key: str,
        instructions: str | None = None,
    ):
        seen_tools_count.append(len(tools))
        # Simulate the agent accidentally deleting a workspace file during compaction cleanup.
        (emp.workspace_path / "important.txt").unlink(missing_ok=True)
        reply = next(summaries)
        input.append(
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": reply}],
            }
        )
        yield (
            SimpleNamespace(
                id="resp_compact",
                output_text=reply,
                usage={"input_tokens": 192_000, "output_tokens": 300},
            ),
            0.002,
        )

    monkeypatch.setattr(work, "get_client", fake_get_client)
    monkeypatch.setattr(work, "_callable_get_response", fake_get_response)

    # First compaction
    await compact.run_compaction(emp)
    assert seen_tools_count[-1] >= 4  # full tools available for workspace cleanup
    # Workspace was snapshotted in git before the agent deleted `important.txt`, without committing `.ssh` or nested repos
    assert (emp.workspace_path / ".git").is_dir()
    assert not (emp.workspace_path / "important.txt").exists()
    import subprocess

    tracked = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "HEAD"],
        cwd=emp.workspace_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert "important.txt" in tracked
    assert ".ssh/id_ed25519" not in tracked
    assert not any(path.startswith("growth") for path in tracked)
    recovered = subprocess.run(
        ["git", "show", "HEAD:important.txt"],
        cwd=emp.workspace_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert recovered == "do not lose me"
    reloaded = hr.get_employee(emp.id)
    assert reloaded.last_input_tokens == 0
    assert reloaded.last_run_at is None  # update_last_run=False preserved
    assert compact.needs_compaction(reloaded) is False
    assert work.has_unfinished_turn(reloaded) is False

    new_hist = work.get_history(reloaded)
    assert len(new_hist) == 1
    assert new_hist[0]["is_compaction"] is True
    assert new_hist[0]["is_automated"] is True
    handoff1 = str(new_hist[0]["content"])
    assert "## About Us\nIndie investing portal." in handoff1
    assert "## Job Description\nOwn growth." in handoff1
    assert "## Current Struggle\nFlat traffic." in handoff1
    assert "## Definition of Success\nDouble active users." in handoff1
    assert "Can you please tell us:" not in handoff1
    assert "Audit circuit limits." in handoff1
    assert "Pulse check." not in handoff1
    assert "<summary>\nFirst hand-off summary.\n</summary>" in handoff1

    archives = sorted((emp.workspace_path / "chat-archives").glob("history-*.json"))
    assert len(archives) == 1
    archived_data = json.loads(archives[0].read_text(encoding="utf-8"))
    assert any(
        it.get("output") == "[Image omitted from archive]" for it in archived_data
    )

    # Second compaction after another human message preserves both requests and both archives
    new_hist.append(
        {"role": "user", "content": "Now check Plausible.", "is_automated": False}
    )
    work.save_history(reloaded, new_hist)
    await compact.run_compaction(reloaded)

    handoff2 = str(work.get_history(reloaded)[0]["content"])
    assert "## Job Description\nOwn growth." in handoff2
    assert "Audit circuit limits." in handoff2
    assert "Now check Plausible." in handoff2
    assert "<summary>\nSecond hand-off summary.\n</summary>" in handoff2
    archives2 = sorted((emp.workspace_path / "chat-archives").glob("history-*.json"))
    assert len(archives2) == 2
    for archive_file in archives2:
        assert f"chat-archives/{archive_file.name}" in handoff2

    # Manual API endpoint starts compaction in background
    with TestClient(server.app) as client:
        monkeypatch.setattr(
            "perfectcrew.server.run_compaction",
            lambda _e: asyncio.sleep(0),
        )
        manual_resp = client.post(f"/api/employees/{emp.id}/compact")
        assert manual_resp.status_code == 200
        assert manual_resp.json()["started"] is True


async def test_google_gemini_direct_provider_flow(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from google.genai import types as genai_types

    # Both Gemini Neon and Helium resolve to direct Google provider with GEMINI_API_KEY fallback.
    save_config(Config(openrouter_api_key="", openai_api_key="", gemini_api_key=""))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        ai_models.resolve_ai_model("gemini-4-neon")

    monkeypatch.setenv("GEMINI_API_KEY", "AIza-env-000000000000")
    helium = ai_models.resolve_ai_model("gemini-helium")
    neon = ai_models.resolve_ai_model("gemini-4-neon")
    assert helium.provider == "google" and helium.api_key == "AIza-env-000000000000"
    assert neon.provider == "google" and neon.api_key == "AIza-env-000000000000"
    assert neon.base_url is None

    # Exercise work.get_response -> callable_ai.google.get_response across 2 turns,
    # verifying client cleanup, USD costing, and thought_signature preservation via history.json.
    sig = b"\x01\x02neon-sig"
    responses = [
        genai_types.GenerateContentResponse(
            response_id="g-resp-1",
            model_version="gemini-4-neon",
            candidates=[
                genai_types.Candidate(
                    finish_reason=genai_types.FinishReason.STOP,
                    content=genai_types.Content(
                        role="model",
                        parts=[
                            genai_types.Part(
                                text="First direct Gemini reply.",
                                thought_signature=sig,
                            )
                        ],
                    ),
                )
            ],
            usage_metadata=genai_types.GenerateContentResponseUsageMetadata(
                prompt_token_count=100_000,
                cached_content_token_count=0,
                candidates_token_count=10_000,
                thoughts_token_count=0,
                total_token_count=110_000,
            ),
        ),
        genai_types.GenerateContentResponse(
            response_id="g-resp-2",
            model_version="gemini-4-neon",
            candidates=[
                genai_types.Candidate(
                    finish_reason=genai_types.FinishReason.STOP,
                    content=genai_types.Content(
                        role="model",
                        parts=[genai_types.Part(text="Second reply with context.")],
                    ),
                )
            ],
            usage_metadata=genai_types.GenerateContentResponseUsageMetadata(
                prompt_token_count=120_000,
                cached_content_token_count=100_000,
                candidates_token_count=5_000,
                thoughts_token_count=0,
                total_token_count=125_000,
            ),
        ),
    ]
    calls: list[dict[str, Any]] = []
    closed_count = 0

    async def fake_generate_content(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return responses.pop(0)

    async def fake_aclose() -> None:
        nonlocal closed_count
        closed_count += 1

    fake_client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(generate_content=fake_generate_content),
            aclose=fake_aclose,
        )
    )
    monkeypatch.setattr(work.google, "get_client", lambda _m: fake_client)

    emp = hr.create_employee(
        model_name="gemini-4-neon", avatar_id=0, audition_batch_id="g1"
    )
    emp.status = "active"
    emp.name = "Neon"
    emp.role_title = "Researcher"
    hr.save_employee(emp)

    resp1, spend1 = await work.get_response(
        emp, [{"role": "user", "content": "Hello Neon."}]
    )
    assert resp1.output_text == "First direct Gemini reply."
    # 100k input @ $3/M ($0.30) + 10k output @ $15/M ($0.15) = $0.45
    assert spend1 == pytest.approx(0.45)
    assert closed_count == 1
    assert calls[0]["model"] == "gemini-4-neon"
    assert calls[0]["config"].system_instruction == emp.instructions

    # Turn 2 replays persisted history.json and preserves thought_signature in google_parts.
    hist = work.get_history(emp)
    assert hist[-1].get("google_parts")
    hist.append({"role": "user", "content": "Follow up."})
    resp2, _spend2 = await work.get_response(emp, hist)
    assert resp2.output_text == "Second reply with context."
    assert closed_count == 2
    replayed_model_parts = calls[1]["contents"][1].parts
    assert replayed_model_parts[0].thought_signature == sig
