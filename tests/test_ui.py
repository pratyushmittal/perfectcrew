"""Playwright + pytest-bdd end-to-end browser tests for the Perfect Crew Web UI."""

from __future__ import annotations

import asyncio
import re
import socket
import threading
import time
from collections.abc import Generator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.request import urlopen

import pytest
import uvicorn
from openai.types.responses.response_input_param import FunctionCallOutput
from playwright.sync_api import Browser, Page, Route, expect, sync_playwright
from pytest_bdd import given, parsers, scenarios, then, when

from perfectcrew import server
from perfectcrew.core import hr, work
from perfectcrew.core.config import Config, load_config, save_config
from perfectcrew.core.hr import Employee
from perfectcrew.core.llm_calls.auditions import CandidatePitch, PermissionsPlan

scenarios("features/office_ui.feature")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(base_url: str) -> None:
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            with urlopen(f"{base_url}/api/health", timeout=0.5) as resp:
                if resp.status == 200:
                    return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"Test server at {base_url} did not start in time.")


@pytest.fixture(scope="module")
def browser() -> Generator[Browser, None, None]:
    with sync_playwright() as pw:
        try:
            launched = pw.chromium.launch(headless=True, channel="chrome")
        except Exception:
            launched = pw.chromium.launch(headless=True)
        yield launched
        launched.close()


@pytest.fixture
def ui_ctx(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    browser: Browser,
) -> Generator[dict[str, Any], None, None]:
    home = tmp_path / "perfectcrew-ui-home"
    monkeypatch.setenv("PERFECTCREW_HOME", str(home))
    monkeypatch.setattr(server, "_ENABLE_SCHEDULER", False)

    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    uv_config = uvicorn.Config(
        server.app,
        host="127.0.0.1",
        port=port,
        log_level="error",
        lifespan="on",
    )
    uv_server = uvicorn.Server(uv_config)
    thread = threading.Thread(target=uv_server.run, daemon=True)
    thread.start()
    _wait_for_server(base_url)

    context = browser.new_context(viewport={"width": 1280, "height": 840})
    page = context.new_page()
    errors: list[str] = []

    def _on_page_error(exc: Exception) -> None:
        errors.append(f"pageerror: {exc}")

    def _on_console(msg: Any) -> None:
        if msg.type == "error" or "Alpine Expression Error" in msg.text:
            errors.append(f"console.{msg.type}: {msg.text}")

    page.on("pageerror", _on_page_error)
    page.on("console", _on_console)

    state: dict[str, Any] = {
        "base_url": base_url,
        "page": page,
        "errors": errors,
        "monkeypatch": monkeypatch,
        "home": home,
    }
    try:
        yield state
    finally:
        context.close()
        uv_server.should_exit = True
        thread.join(timeout=5)


def _install_mock_llms(
    monkeypatch: pytest.MonkeyPatch,
    *,
    slow_gate: threading.Event | None = None,
    slow_employee_name: str | None = None,
    slow_started: threading.Event | None = None,
    slow_finished: threading.Event | None = None,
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
        assert text_format is CandidatePitch
        pitch = CandidatePitch(
            employee_name="Maya" if "gpt" in ai_model.name else "Leo",
            role_title="Operations Lead",
            pitch_points=[
                "Audit workflows daily.",
                "Ship clean weekly summaries.",
                "Keep everything organized.",
            ],
            permissions=PermissionsPlan(summary="Grant access to local docs."),
        )
        input.append(
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": pitch.model_dump_json()}],
            }
        )
        yield SimpleNamespace(output_parsed=pitch), 0.002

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
        emp = hr.get_employee(prompt_cache_key)
        content = input[-1].get("content", "")
        if isinstance(content, list):
            # Confirm the model gets inline image bytes without echoing them into Markdown.
            parts = []
            for part in content:
                if part["type"] == "input_image":
                    header, encoded = part["image_url"].split(",", 1)
                    assert header.startswith("data:image/") and encoded
                    parts.append(header.split(";")[0].removeprefix("data:"))
                else:
                    parts.append(part["text"])
            last_user = " ".join(parts)
        else:
            last_user = str(content)
        if slow_gate is not None and emp.name == slow_employee_name:
            if slow_started is not None:
                slow_started.set()
            await asyncio.to_thread(slow_gate.wait, 10.0)
            reply = f"{emp.name} reply: {last_user}"
            if slow_finished is not None:
                slow_finished.set()
        else:
            reply = (
                f"{emp.name} reply: {last_user}\n\n"
                "Opened [PR #1872](https://github.com/example/repo/pull/1872).\n\n"
                "| Date | Extra |\n"
                "|---|---:|\n"
                "| Dec 22 | 2 |"
            )
        input.append(
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": reply}],
            }
        )
        yield SimpleNamespace(id="resp_ui", output_text=reply), 0.001

    monkeypatch.setattr(work, "get_client", fake_get_client)
    monkeypatch.setattr(
        work, "_callable_get_structured_response", fake_get_structured_response
    )
    monkeypatch.setattr(work, "_callable_get_response", fake_get_response)


# --- Given steps ---


@given("an empty Perfect Crew office with no settings configured")
def given_empty_unconfigured(ui_ctx: dict[str, Any]) -> None:
    save_config(Config(openrouter_api_key="", openai_api_key="", about=""))


@given("employee replies are mocked")
@given("a configured Perfect Crew office with mocked LLM auditions")
def given_configured_mocked(ui_ctx: dict[str, Any]) -> None:
    save_config(
        Config(
            openrouter_api_key="sk-or-dummy-111111111111",
            openai_api_key="",
            about="Small indie studio.",
        )
    )
    _install_mock_llms(ui_ctx["monkeypatch"])


@given(
    parsers.parse(
        'a Perfect Crew office with active employees "{first}" and "{second}"'
    )
)
def given_two_employees(ui_ctx: dict[str, Any], first: str, second: str) -> None:
    save_config(
        Config(
            openrouter_api_key="sk-or-dummy-111111111111",
            about="Small indie studio.",
        )
    )
    for idx, name in enumerate([first, second]):
        emp = Employee(
            id=f"emp-{name.lower()}",
            name=name,
            role_title=f"{name} Role",
            avatar_id=idx,
            model_name="openai/gpt-6.3-astra",
            status="active",
        )
        hr.save_employee(emp)


@given(
    parsers.parse(
        'a Perfect Crew office with active employees "{first}" and "{second}" and a slow chat for "{slow_name}"'
    )
)
def given_two_employees_with_slow_chat(
    ui_ctx: dict[str, Any], first: str, second: str, slow_name: str
) -> None:
    given_two_employees(ui_ctx, first, second)
    gate = threading.Event()
    started = threading.Event()
    finished = threading.Event()
    ui_ctx["slow_gate"] = gate
    ui_ctx["slow_started"] = started
    ui_ctx["slow_finished"] = finished
    _install_mock_llms(
        ui_ctx["monkeypatch"],
        slow_gate=gate,
        slow_employee_name=slow_name,
        slow_started=started,
        slow_finished=finished,
    )


@given(parsers.parse('"{name}" is flagged with attention note "{note}"'))
def given_attention_note(name: str, note: str) -> None:
    emp = next(e for e in hr.get_employees() if e.name == name)
    emp.attention_note = note
    hr.save_employee(emp)


# --- When steps ---


@when("I open the app in the browser")
def when_open_app(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.goto(ui_ctx["base_url"], wait_until="networkidle")
    expect(page.locator(".stage")).to_be_visible()


@when(parsers.parse('I open Settings and save "{about}" with an OpenRouter key'))
def when_save_settings_with_key(ui_ctx: dict[str, Any], about: str) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="Settings").click()
    dialog = page.locator("dialog[open]")
    expect(dialog).to_be_visible()
    dialog.locator("textarea").fill(about)
    dialog.locator('input[type="password"]').first.fill("sk-or-dummy-000000000000")
    dialog.get_by_role("button", name="Save settings").click()
    expect(dialog).to_be_hidden()


@when(parsers.parse('I reopen Settings and update About to "{about}" with blank keys'))
def when_reopen_settings_blank_keys(ui_ctx: dict[str, Any], about: str) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="Settings").click()
    dialog = page.locator("dialog[open]")
    expect(dialog).to_be_visible()
    expect(dialog.locator('input[type="password"]').first).to_have_value("")
    dialog.locator("textarea").fill(about)
    dialog.get_by_role("button", name="Save settings").click()
    expect(dialog).to_be_hidden()


@when("I switch to the next scene backdrop")
def when_next_scene(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    ui_ctx["prev_bg"] = page.locator(".stage-bg").get_attribute("src")
    page.get_by_role("button", name="Next background").click()


@when(parsers.parse('I press and click "{name}" on the scene stage'))
def when_press_and_click_actor(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    actor = page.locator(".scene-actor", has_text=name)
    before = actor.bounding_box()
    assert before is not None
    cx = before["x"] + before["width"] / 2
    cy = before["y"] + before["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    during = actor.bounding_box()
    page.mouse.up()
    assert during is not None
    ui_ctx["actor_shift"] = (
        abs((during["x"] + during["width"] / 2) - cx),
        abs((during["y"] + during["height"] / 2) - cy),
    )


@when("I return to the crew view and switch to the Roster layout")
def when_return_and_roster(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="Crew").click()
    page.get_by_role("button", name="Roster").click()
    expect(page.locator(".roster")).to_be_visible()


@when(parsers.parse('I filter the roster by "{query}"'))
def when_filter_roster(ui_ctx: dict[str, Any], query: str) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_label("Search roster").fill(query)


@when("I submit a job brief to interview candidates")
def when_submit_brief(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="Hire an agent").click()
    expect(page.locator(".brief")).to_be_visible()
    areas = page.locator(".brief textarea")
    areas.nth(0).fill("Own weekly operations and reporting.")
    areas.nth(1).fill("Manual updates slip every week.")
    areas.nth(2).fill("Crisp weekly updates and alerts.")
    page.get_by_role("button", name="Interview candidates").click()
    expect(page.locator(".interviews")).to_be_visible()


@when(parsers.parse('I hire candidate "{name}"'))
def when_hire_candidate(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    card = page.locator("article.candidate", has_text=name)
    card.get_by_role("button", name="Hire").click()
    expect(page.locator(".permissions")).to_be_visible()


@when("I discard the hire from onboarding")
def when_discard_hire(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="Discard hire").click()
    dialog = page.locator("dialog[open]")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Remove agent").click()
    expect(page.locator(".stage")).to_be_visible()


@when(parsers.parse('I add and remove a custom MCP "{name}" on onboarding'))
def when_add_and_remove_mcp(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="+ Add Custom MCP").click()
    page.get_by_placeholder("Server name (e.g. GitHub)").fill(name)
    page.get_by_placeholder("https://mcp.example.com/mcp").fill(
        "https://wrong.example/mcp"
    )
    page.get_by_role("button", name="Add MCP").click()
    mcp_row = page.locator(".perm-row", has_text=name)
    expect(mcp_row).to_be_visible()
    page.get_by_role("button", name=f"Remove {name}").click()
    expect(mcp_row).to_have_count(0)


@when(parsers.parse('I add a custom local folder "{label}" at "{path}" on onboarding'))
def when_add_custom_folder(ui_ctx: dict[str, Any], label: str, path: str) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="+ Add Folder").click()
    page.get_by_placeholder("Label (e.g. App Repo)").fill(label)
    page.get_by_placeholder("/Users/.../myproject").fill(path)
    page.get_by_role("button", name="Add Folder", exact=True).click()
    expect(page.locator(".perm-name", has_text=label)).to_be_visible()


@when("I start Day 1")
def when_start_day1(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="Start day one").click()
    expect(page.locator(".stage")).to_be_visible()


@when("I reload the page")
def when_reload_page(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.reload(wait_until="networkidle")
    expect(page.locator(".stage")).to_be_visible()


@when(parsers.parse('I open "{name}" from the scene stage'))
def when_open_from_stage(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    page.locator(".scene-actor", has_text=name).click()
    expect(page.locator(".detail")).to_be_visible()


@when("I dismiss the attention banner")
def when_dismiss_attention(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.locator(".attention-banner").get_by_role("button", name="Dismiss").click()


@when(parsers.parse("I pick avatar {avatar_id:d} in the avatar picker modal"))
def when_pick_avatar(ui_ctx: dict[str, Any], avatar_id: int) -> None:
    page: Page = ui_ctx["page"]
    page.locator(".profile .portrait").click()
    dialog = page.locator("dialog.picker[open]")
    expect(dialog).to_be_visible()
    dialog.locator(".avatar-grid button").nth(avatar_id).click()
    expect(dialog).to_be_hidden()


@when(parsers.parse('I copy the SSH key for "{name}"'))
def when_copy_ssh_key(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="Copy SSH key").click()


@when(parsers.parse('I click "{name}" on the scene stage and open the Chat tab'))
def when_click_actor_and_chat(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    page.locator(".scene-actor", has_text=name).click()
    expect(page.locator(".detail")).to_be_visible()
    page.locator(".tabs").get_by_role("button", name="Chat").click()
    expect(page.locator(".chat-panel")).to_be_visible()


@when(parsers.parse('I send the chat message "{message}"'))
def when_send_chat(ui_ctx: dict[str, Any], message: str) -> None:
    page: Page = ui_ctx["page"]
    page.locator(".chat-composer textarea").fill(message)
    page.get_by_role("button", name="Send message").click()


@when(parsers.parse('I navigate back to the crew and open "{name}"\'s Chat tab'))
def when_switch_to_other_chat(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    assert ui_ctx["slow_started"].wait(timeout=5.0)
    page.get_by_role("button", name="Crew").click()
    page.locator(".scene-actor", has_text=name).click()
    expect(page.locator(".detail")).to_be_visible()
    page.locator(".tabs").get_by_role("button", name="Chat").click()
    expect(page.locator(".chat-panel")).to_be_visible()


@when(parsers.parse('the slow chat for "{name}" finishes'))
def when_slow_chat_finishes(ui_ctx: dict[str, Any], name: str) -> None:
    ui_ctx["slow_gate"].set()
    assert ui_ctx["slow_finished"].wait(timeout=5.0)
    # Give the browser a moment to receive and process the background fetch response.
    ui_ctx["page"].wait_for_timeout(300)


# --- Then steps ---


@then(
    parsers.parse(
        'the saved config still has OpenRouter configured and About "{about}"'
    )
)
def then_config_persisted(about: str) -> None:
    cfg = load_config()
    assert cfg.openrouter_api_key == "sk-or-dummy-000000000000"
    assert cfg.about == about


@then(parsers.parse('I see "{first}" and "{second}" on the scene stage'))
def then_see_two_on_scene(ui_ctx: dict[str, Any], first: str, second: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".scene-actor", has_text=first)).to_be_visible()
    expect(page.locator(".scene-actor", has_text=second)).to_be_visible()


@then("the active scene backdrop changes")
def then_backdrop_changed(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    assert page.locator(".stage-bg").get_attribute("src") != ui_ctx["prev_bg"]


@then(parsers.parse('"{name}" did not shift position on mouse press'))
def then_actor_no_shift(ui_ctx: dict[str, Any], name: str) -> None:
    dx, dy = ui_ctx["actor_shift"]
    assert dx < 5 and dy < 5, f"Actor shifted on mousedown by ({dx:.1f}, {dy:.1f})px"


@then(parsers.parse('I am on the detail page for "{name}"'))
def then_on_detail(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".profile h1")).to_have_text(name)


@then(parsers.parse('the roster shows only "{name}"'))
def then_roster_shows_only(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    members = page.locator(".directory .member")
    expect(members).to_have_count(1)
    expect(members.first).to_contain_text(name)


@then(parsers.parse('I see candidate "{name}" in the interview list'))
def then_see_candidate(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator("article.candidate", has_text=name)).to_be_visible()


@then(parsers.parse('I am on the onboarding screen for "{name}"'))
def then_on_onboarding(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".permissions h1")).to_contain_text(name)


@then("I return to the crew view with no hired employees")
def then_no_employees(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".scene-actor")).to_have_count(0)
    assert hr.get_employees() == []


@then(parsers.parse('"{name}" appears on the scene stage'))
def then_actor_on_stage(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".scene-actor", has_text=name)).to_be_visible()


@then(parsers.parse('"{name}" shows the attention bubble "{note}" without hovering'))
def then_attention_bubble_visible(ui_ctx: dict[str, Any], name: str, note: str) -> None:
    page: Page = ui_ctx["page"]
    # Park the mouse at the top-left corner so the actor is definitely not hovered.
    page.mouse.move(0, 0)
    bubble = page.locator(".scene-actor", has_text=name).locator(".agent-detail")
    expect(bubble).to_be_visible()
    expect(bubble).to_contain_text(note)


@then(parsers.parse('I see the attention banner "{note}"'))
def then_see_attention(ui_ctx: dict[str, Any], note: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".attention-banner")).to_be_visible()
    expect(page.locator(".attention-banner")).to_contain_text(note)


@then("the attention banner is hidden")
def then_attention_hidden(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".attention-banner")).to_be_hidden()


@then(parsers.parse('"{name}" has avatar {avatar_id:d} persisted'))
def then_avatar_persisted(name: str, avatar_id: int) -> None:
    emp = next(e for e in hr.get_employees() if e.name == name)
    assert emp.avatar_id == avatar_id


@then(parsers.parse('a toast confirms "{name}"\'s SSH public key was copied'))
def then_ssh_toast(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".toast")).to_contain_text(f"Copied {name}'s SSH public key")


@then(parsers.parse('the chat view shows "{text}"'))
def then_chat_shows_pending(ui_ctx: dict[str, Any], text: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".msg.pending")).to_contain_text(text)


@then(parsers.parse('the chat composer for "{name}" is enabled and not marked working'))
def then_chat_composer_enabled(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".profile h1")).to_have_text(name)
    expect(page.locator(".chat-composer textarea")).to_be_enabled()
    expect(page.locator(".msg.pending")).to_have_count(0)


@then(parsers.parse('the chat feed for "{name}" shows the reply "{reply}"'))
def then_chat_feed_reply(ui_ctx: dict[str, Any], name: str, reply: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".profile h1")).to_have_text(name)
    expect(page.locator(".msg-assistant", has_text=reply)).to_be_visible()


@then(parsers.parse('the chat feed renders a Markdown link and table for "{name}"'))
def then_chat_markdown_link_and_table(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    link = page.locator(
        '.chat-feed .msg-assistant a[href="https://github.com/example/repo/pull/1872"]'
    )
    expect(link).to_be_visible()
    expect(link).to_have_text("PR #1872")
    expect(link).to_have_attribute("target", "_blank")
    table = page.locator(".chat-feed .msg-assistant .md-table-wrap table")
    expect(table).to_be_visible()
    expect(table.locator("th")).to_have_count(2)
    expect(table.locator("td")).to_have_count(2)


@then(parsers.parse('I am still viewing "{name}" with reply "{reply}"'))
def then_still_viewing(ui_ctx: dict[str, Any], name: str, reply: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".profile h1")).to_have_text(name)
    expect(page.locator(".msg-assistant", has_text=reply)).to_be_visible()


@then("there are no browser console or page errors")
def then_no_errors(ui_ctx: dict[str, Any]) -> None:
    assert ui_ctx["errors"] == [], f"Browser errors: {ui_ctx['errors']}"


@given(parsers.parse('"{name}" has a long reply with tool calls and a schedule update'))
def given_long_chat(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    page.set_viewport_size({"width": 1120, "height": 780})
    emp = next(e for e in hr.get_employees() if e.name == name)
    emp.last_run_at = "2026-12-23T10:30:00"
    emp.next_run_at = "2026-12-23T11:30:00"
    hr.save_employee(emp)
    work.save_history(
        emp,
        [
            {"role": "user", "content": "How did the launch go?"},
            {"role": "assistant", "phase": "commentary", "content": "Checking."},
            {
                "type": "function_call",
                "name": "run_shell_call",
                "call_id": "one",
                "arguments": '{"intent":"Read the report"}',
            },
            FunctionCallOutput(type="function_call_output", call_id="one", output="OK"),
            {
                "role": "assistant",
                "content": "## Launch report\n\n" + "Results\n\n" * 80,
            },
            {"role": "user", "content": "[Automated Schedule Check — Dec 23]"},
            {"role": "assistant", "content": '{"next_checkin_minutes": 60}'},
        ],
    )


@then("the reader opens on the reply with the activity collapsed")
def then_reader_shows_latest(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    reader = page.locator(".chat-feed")
    expect(reader).to_have_count(1)
    expect(reader.get_by_role("heading", name="Launch report")).to_be_in_viewport()
    expect(reader.locator(".user-message")).to_contain_text("How did the launch go?")
    expect(reader.locator(".chat-entry")).to_have_count(2)
    expect(reader.locator(".unread-divider")).to_have_count(0)
    expect(page.locator(".chat-composer")).to_be_in_viewport()
    assert (
        reader.evaluate(
            "el => el.clientHeight * el.clientWidth / (innerHeight * innerWidth)"
        )
        > 0.5
    )
    tool = reader.get_by_text("run_shell_call — Read the report")
    expect(tool).to_be_hidden()
    reader.get_by_text("Activity (4)").click()
    expect(tool).to_be_visible()
    reader.get_by_text("Activity (4)").click()


@then("I see run times and a check-in button in Chat and Journal")
def then_run_times(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    for tab in ("Journal", "Chat"):
        page.locator(".tabs").get_by_role("button", name=tab).click()
        times = page.locator(".profile .run-times")
        expect(times).to_be_in_viewport()
        expect(times.locator("dt")).to_have_text(["Last run", "Next run"])
        expect(times.locator("dd").first).to_contain_text("10:30")
        expect(times.locator("dd").last).to_contain_text("11:30")
        expect(times.get_by_role("button", name="Run check-in now")).to_be_enabled()
        expect(page.get_by_role("checkbox", name="Automatic check-ins")).to_have_count(
            0
        )


@when(parsers.parse('I scroll down the reply and "{name}" checks in again'))
def when_new_checkin(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    page.locator(".chat-feed").evaluate("el => el.scrollTop = 500")
    emp = next(e for e in hr.get_employees() if e.name == name)
    history = work.get_history(emp)
    history.append(
        {
            "role": "user",
            "content": "[Automated Check-In — Dec 24]\nAnything to follow up on?",
        }
    )
    history.append({"role": "assistant", "content": "All quiet."})
    work.save_history(emp, history)


@then("the reader keeps my place")
def then_reader_position(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".chat-entry")).to_have_count(4, timeout=8000)
    expect(page.get_by_text("New messages", exact=True)).to_be_visible()
    expect(page.locator(".chat-feed")).to_have_js_property("scrollTop", 500)
    expect(page.locator(".chat-composer")).to_be_in_viewport()


@then("I can scroll to new messages without losing my draft")
def then_scroll_to_new_messages(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    reader = page.locator(".chat-feed")
    composer = page.locator(".chat-composer textarea")
    composer.press_sequentially("plan [next]")
    page.get_by_role("button", name="Jump to latest").click()
    expect(reader.locator(".unread-divider")).to_be_in_viewport()
    expect(reader.locator(".reply-context strong")).to_have_text("Automated check-in")
    expect(reader.locator(".prompt-preview")).to_have_text("Anything to follow up on?")
    expect(reader.get_by_text("All quiet.")).to_be_in_viewport()
    expect(composer).to_have_value("plan [next]")
    expect(page.get_by_role("button", name="Jump to latest")).to_be_hidden()


@then("I resume at the latest message without an unread divider")
def then_at_latest(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.get_by_text("All quiet.")).to_be_in_viewport()
    expect(page.locator(".unread-divider")).to_have_count(0)


@given(parsers.parse('"{name}" resumed a scheduled reminder'))
def given_resumed_reminder(name: str) -> None:
    emp = next(e for e in hr.get_employees() if e.name == name)
    work.save_history(
        emp,
        [
            {"role": "user", "content": "What changed yesterday?"},
            {"role": "assistant", "content": "Signups increased."},
            {
                "role": "user",
                "content": "[Scheduled Reminder — Dec 24]\nYou asked to be nudged now for: Check today's signups.\nCompare with the previous week.",
            },
            {"role": "user", "content": "[Automated Resume]\nContinue your work."},
            {"role": "assistant", "content": "Signups are steady this week."},
        ],
    )


@then("I can expand the original reminder above the resumed reply")
def then_resumed_reminder(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    context = page.locator(".reply-context")
    expect(context.locator("strong")).to_have_text("Scheduled reminder · Resumed")
    expect(context.locator(".prompt-preview")).to_have_text(
        "Check today's signups. Compare with the previous week."
    )
    context.locator("summary").click()
    expect(context.locator("div")).to_be_visible()
    expect(context.locator("div")).to_contain_text("[Scheduled Reminder — Dec 24]")
    expect(context.locator("div")).to_contain_text("Compare with the previous week.")
    expect(page.get_by_text("Signups are steady this week.")).to_be_in_viewport()
    expect(page.locator(".user-message")).to_contain_text("What changed yesterday?")


@when("I read part of the long reply")
def when_read_part(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.locator(".chat-feed").evaluate("el => el.scrollTop = 500")
    expect(page.get_by_role("button", name="Jump to latest")).to_be_visible()
    page.wait_for_function(
        "JSON.parse(localStorage.getItem('perfectcrew.chat.emp-maya'))?.offset > 0"
    )


@then("I resume partway through the long reply")
def then_resume_part(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".chat-feed")).to_have_js_property("scrollTop", 500)


@when("I jump to the bottom and return to the crew")
def when_read_to_end(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="Jump to latest").click()
    page.get_by_role("button", name="Crew", exact=True).click()


@when(parsers.parse('"{name}" sends two updates while I am away'))
def when_two_updates(name: str) -> None:
    emp = next(e for e in hr.get_employees() if e.name == name)
    history = work.get_history(emp)
    for day in (24, 25):
        history.append(
            {
                "role": "user",
                "content": f"[Automated Check-In — Dec {day}]\nAny news on day {day}?",
            }
        )
        history.append(
            {
                "role": "assistant",
                "content": f"## Update {day}\n\n" + "Results\n\n" * 30,
            }
        )
    work.save_history(emp, history)


@then("I see the unread divider and the first new update")
def then_first_unread(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".unread-divider")).to_be_in_viewport()
    expect(page.get_by_text("Any news on day 24?", exact=True)).to_be_in_viewport()
    expect(page.get_by_role("heading", name="Update 24")).to_be_in_viewport()
    expect(page.get_by_role("heading", name="Update 25")).not_to_be_in_viewport()


@then(
    "Escape backs out of dialogs, activity and permissions before leaving the employee"
)
def then_escape_layers(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    for name in ("Settings", "Choose avatar", "Remove agent"):
        page.get_by_role("button", name=name, exact=True).click()
        expect(page.locator("dialog[open]")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("dialog[open]")).to_have_count(0)
        expect(page.locator(".detail")).to_be_visible()

    activity = page.locator(".activity")
    activity.locator(":scope > summary").click()
    activity.locator(".msg-tool summary").first.click()
    page.keyboard.press("Escape")
    expect(activity.locator(".msg-tool[open]")).to_have_count(0)
    expect(activity).to_have_js_property("open", True)
    page.keyboard.press("Escape")
    expect(activity).to_have_js_property("open", False)

    page.get_by_role("button", name="Permissions", exact=True).click()
    page.get_by_role("button", name="+ Add Folder").click()
    field = page.get_by_placeholder("Label (e.g. App Repo)")
    field.fill("Docs")
    page.keyboard.press("Escape")
    expect(field).to_have_count(0)
    expect(page.locator(".permissions")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".detail")).to_be_visible()


@then("Escape leaves my draft with the right employee")
def then_escape_draft(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    composer = page.locator(".chat-composer textarea")
    composer.fill("Unsent question for Maya")
    page.keyboard.press("Escape")
    expect(composer).not_to_be_focused()
    expect(composer).to_have_value("Unsent question for Maya")
    page.keyboard.press("Escape")
    expect(page.locator(".stage")).to_be_visible()
    expect(page.locator(".scene-actor", has_text="Maya")).to_be_focused()
    page.locator(".scene-actor", has_text="Leo").click()
    expect(composer).to_have_value("")
    page.get_by_role("button", name="Journal").click()
    page.keyboard.press("Escape")
    page.locator(".scene-actor", has_text="Maya").click()
    expect(composer).to_have_value("Unsent question for Maya")


@then("Escape closes the narrow profile before returning to the crew")
def then_escape_profile(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.set_viewport_size({"width": 390, "height": 800})
    page.get_by_role("button", name="Show profile").click()
    expect(page.locator(".profile")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".chat-panel")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".stage")).to_be_visible()


@then("Escape returns to my brief and then the crew")
def then_escape_brief(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.keyboard.press("Escape")
    expect(page.locator(".brief")).to_be_visible()
    expect(page.locator(".brief textarea").first).not_to_have_value("")
    page.keyboard.press("Escape")
    expect(page.locator(".stage .hire")).to_be_focused()


@given(parsers.parse('"{name}" has a scheduled reminder'))
def given_scheduled_reminder(name: str) -> None:
    emp = next(e for e in hr.get_employees() if e.name == name)
    hr.save_next_run(emp, "2030-01-01T11:30:00", "Review the launch results")


@when("I run the check-in now")
def when_run_checkin(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    requests: list[Route] = []
    page.route("**/checkin", lambda route: requests.append(route))
    button = page.locator(".run-now")
    with page.expect_request("**/checkin"):
        button.click()
    expect(button).to_have_text("Starting…")
    expect(button).to_be_disabled()
    requests[0].continue_()
    expect(button).to_have_text("Running…")
    expect(button.locator(".spinner")).to_be_visible()
    assert ui_ctx["slow_started"].wait(timeout=5)
    expect(button).to_be_disabled()
    expect(page.locator(".chat-composer textarea")).to_be_disabled()
    expect(page.locator(".profile .danger")).to_be_disabled()
    assert (
        page.request.delete(f"{ui_ctx['base_url']}/api/employees/emp-maya").status
        == 409
    )


@then("the reminder runs once and the button becomes available again")
def then_checkin_finished(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    ui_ctx["slow_gate"].set()
    expect(page.get_by_role("button", name="Run check-in now")).to_be_enabled(
        timeout=9000
    )
    expect(page.locator(".prompt-preview")).to_have_text("Review the launch results")
    expect(page.locator(".msg-assistant")).to_have_count(1)
    expect(page.locator(".chat-composer textarea")).to_be_enabled()
    expect(page.locator(".next-run")).not_to_contain_text("Scheduling…")
    expect(page.locator(".toast")).to_contain_text("Maya finished the check-in.")


@given("check-ins fail before reaching the model")
def given_failed_checkin(ui_ctx: dict[str, Any]) -> None:
    async def fail(_employee: Employee) -> None:
        raise RuntimeError("Unable to load reminder")

    ui_ctx["monkeypatch"].setattr(server, "run_checkin", fail)


@when("I start a check-in from Journal")
def when_journal_checkin(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.locator(".tabs").get_by_role("button", name="Journal").click()
    page.get_by_role("button", name="Run check-in now").click()
    expect(page.locator(".run-now")).to_have_text("Running…")


@then("I see the check-in error and can retry")
def then_checkin_error(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".toast.failure")).to_contain_text(
        "Unable to load reminder", timeout=9000
    )
    expect(page.locator(".profile .alert")).to_contain_text("Unable to load reminder")
    expect(page.get_by_role("button", name="Run check-in now")).to_be_enabled()


_TINY_PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="


def _transfer_images(page: Page, *, paste: bool = False) -> None:
    page.locator(".chat-composer textarea").evaluate(
        """(target, {png, paste}) => {
          const data = new DataTransfer();
          const bytes = Uint8Array.from(atob(png), c => c.charCodeAt(0));
          for (const name of paste ? ["paste.png"] : ["first.png", "second.png"]) {
            data.items.add(new File([bytes], name, {type: "image/png"}));
          }
          for (const type of paste ? ["paste"] : ["dragover", "drop"]) {
            const event = new Event(type, {bubbles: true, cancelable: true});
            Object.defineProperty(event, paste ? "clipboardData" : "dataTransfer", {value: data});
            target.dispatchEvent(event);
            if (!event.defaultPrevented) throw new Error(type + " not handled");
          }
        }""",
        {"png": _TINY_PNG, "paste": paste},
    )


@when("I drop two images and remove one")
def when_drop_images(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    _transfer_images(page)
    expect(page.locator(".draft-image")).to_have_count(2)
    page.get_by_role("button", name="Remove first.png").click()
    expect(page.locator(".draft-image img")).to_have_attribute("alt", "second.png")
    expect(page.locator(".user-message")).to_have_count(0)


@then("the image draft stays with Maya")
def then_image_draft(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="Crew", exact=True).click()
    when_open_from_stage(ui_ctx, "Leo")
    expect(page.locator(".draft-image")).to_have_count(0)
    expect(page.get_by_role("button", name="Send message")).to_be_disabled()
    page.get_by_role("button", name="Crew", exact=True).click()
    when_open_from_stage(ui_ctx, "Maya")
    expect(page.locator(".draft-image")).to_have_count(1)


@then("the employee receives the caption and image")
def then_captioned_image(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".draft-image")).to_have_count(0)
    expect(page.locator(".user-message")).to_contain_text("What do you see?")
    expect(page.locator(".msg-assistant")).to_contain_text("What do you see? image/png")


@when("I paste an image and choose another to send without text")
def when_paste_and_pick(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    _transfer_images(page, paste=True)
    expect(page.locator(".draft-image")).to_have_count(1)
    with page.expect_file_chooser() as picker:
        page.get_by_role("button", name="Attach images").click()
    picker.value.set_files(Path("perfectcrew/static/scenes/cove.webp"))
    expect(page.locator(".draft-image")).to_have_count(2)
    expect(page.locator(".chat-composer textarea")).to_have_value("")
    page.get_by_role("button", name="Send message").click()
    expect(page.locator(".msg-assistant")).to_have_count(2)
    expect(page.locator(".msg-assistant").last).to_contain_text("image/png image/webp")


@then("I can open the saved images in chat")
def then_saved_images(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".message-images img")).to_have_count(3)
    expect(page.locator(".user-message")).to_have_count(2)
    page.locator(".message-images button").last.click()
    viewer = page.locator(".chat-image-viewer")
    expect(viewer).to_be_visible()
    expect(viewer.locator("img")).to_have_attribute(
        "src", re.compile(r"/files/chat-images/.+\.webp$")
    )
    page.wait_for_function(
        "document.querySelector('.chat-image-viewer img').naturalWidth > 0"
    )
    page.keyboard.press("Escape")
    expect(viewer).to_be_hidden()
    expect(page.locator(".chat-panel")).to_be_visible()


@when("the server rejects my captioned image")
def when_reject_image(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.route(
        "**/chat",
        lambda route: route.fulfill(
            status=400, json={"detail": "Choose a still image."}
        ),
    )
    when_send_chat(ui_ctx, "Look at this screenshot")


@then("my caption and image are ready to retry")
def then_retry_image(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".toast.failure")).to_contain_text("Choose a still image.")
    expect(page.locator(".draft-image img")).to_have_attribute("alt", "second.png")
    expect(page.locator(".chat-composer textarea")).to_have_value(
        "Look at this screenshot"
    )
    expect(page.get_by_role("button", name="Send message")).to_be_enabled()
    expect(page.locator(".user-message")).to_have_count(0)
    assert not work.get_history(hr.get_employee("emp-maya"))


@when("I open Leo while Maya is still loading")
def when_open_during_load(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    pending: list[Route] = []
    page.route("**/api/employees/emp-maya", lambda route: pending.append(route))
    with page.expect_request("**/api/employees/emp-maya"):
        page.locator(".scene-actor", has_text="Maya").click()
    when_open_from_stage(ui_ctx, "Leo")
    with page.expect_response("**/api/employees/emp-maya"):
        pending[0].continue_()
    page.wait_for_load_state("networkidle")
