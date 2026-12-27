"""Playwright + pytest-bdd end-to-end browser tests for the Perfect Crew Web UI."""

from __future__ import annotations

import asyncio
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
from playwright.sync_api import Browser, Page, expect, sync_playwright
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
        raw_content = input[-1].get("content", "")
        if isinstance(raw_content, list):
            texts = [
                str(p.get("text", ""))
                for p in raw_content
                if isinstance(p, dict) and p.get("type") == "input_text"
            ]
            img_count = sum(
                1
                for p in raw_content
                if isinstance(p, dict)
                and p.get("type") == "input_image"
                and str(p.get("image_url", "")).startswith("data:image/")
            )
            joined = " ".join(t for t in texts if t).strip()
            suffix = (
                f"[{img_count} image{'s' if img_count != 1 else ''}]"
                if img_count
                else ""
            )
            last_user = f"{joined} {suffix}".strip()
        else:
            last_user = str(raw_content)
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


# --- Given steps ---


@given("an empty Perfect Crew office with no settings configured")
def given_empty_unconfigured(ui_ctx: dict[str, Any]) -> None:
    save_config(
        Config(openrouter_api_key="", openai_api_key="", gemini_api_key="", about="")
    )


@given("a configured Perfect Crew office with mocked LLM auditions")
def given_configured_mocked(ui_ctx: dict[str, Any]) -> None:
    save_config(
        Config(
            openrouter_api_key="sk-or-dummy-111111111111",
            openai_api_key="",
            gemini_api_key="AIza-dummy-111111111111",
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


@given(
    parsers.parse(
        'a Perfect Crew office with active employees "{first}" and "{second}" and mocked replies'
    )
)
def given_two_employees_mocked(
    ui_ctx: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    first: str,
    second: str,
) -> None:
    given_two_employees(ui_ctx, first, second)
    _install_mock_llms(monkeypatch)


@given(parsers.parse('"{name}" has an initial conversation'))
def given_initial_conversation(name: str) -> None:
    emp = next(e for e in hr.get_employees() if e.name == name)
    work.save_history(
        emp,
        [
            {"role": "user", "content": "Hello Maya", "is_automated": False},
            {
                "id": "msg_init",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Initial update ready.",
                        "annotations": [],
                    }
                ],
            },
        ],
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


@when(parsers.parse('I attach two images to "{name}"\'s chat and remove the first'))
def when_attach_two_and_remove_first(ui_ctx: dict[str, Any], name: str) -> None:
    import base64

    page: Page = ui_ctx["page"]
    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    page.locator('.chat-composer input[type="file"]').set_input_files(
        [
            {"name": "first.png", "mimeType": "image/png", "buffer": png_bytes},
            {"name": "second.png", "mimeType": "image/png", "buffer": png_bytes},
        ]
    )
    expect(page.locator(".draft-image")).to_have_count(2)
    page.get_by_role("button", name="Remove first.png").click()
    expect(page.locator(".draft-image")).to_have_count(1)


@when(parsers.parse('I click Compact chat for "{name}"'))
def when_click_compact_chat(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    page.get_by_role("button", name="Compact chat").click()


@when("I return to the crew with Escape")
def when_return_crew_escape(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    page.keyboard.press("Escape")
    expect(page.locator(".stage")).to_be_visible()


@when(parsers.parse('"{name}" posts a new update while I am away'))
def when_employee_posts_away(name: str) -> None:
    emp = next(e for e in hr.get_employees() if e.name == name)
    history = work.get_history(emp)
    history.extend(
        [
            {
                "role": "user",
                "content": "[Automated Check-In — 2026-12-24T10:00:00+05:30]\nQuick pulse check.",
                "is_automated": True,
            },
            {
                "id": "msg_away",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {
                        "type": "output_text",
                        "text": "Fresh autonomous update while you were away.",
                        "annotations": [],
                    }
                ],
            },
        ]
    )
    work.save_history(emp, history)


@when("I jump to the latest message and return to the crew with Escape")
def when_jump_latest_and_escape(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    jump = page.locator(".jump-latest")
    if jump.is_visible():
        jump.click()
    page.keyboard.press("Escape")
    expect(page.locator(".stage")).to_be_visible()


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


@then("the employee page opens in Chat with check-ins in the right sidebar")
def then_employee_layout_chat_and_sidebar(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".chat-panel")).to_be_visible()
    expect(page.locator(".profile .run-times")).to_be_visible()
    expect(page.locator(".profile .run-now")).to_be_visible()
    expect(page.get_by_label("Automatic check-ins")).to_have_count(0)


@then("clicking the sent image opens the lightbox and Escape closes it")
def then_image_lightbox_escape(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    thumb = page.locator(".user-message .message-images button").first
    expect(thumb).to_be_visible()
    thumb.click()
    viewer = page.locator("dialog.chat-image-viewer[open]")
    expect(viewer).to_be_visible()
    page.keyboard.press("Escape")
    expect(viewer).to_have_count(0)
    # Employee detail page is still open (Escape only closed the dialog)
    expect(page.locator(".detail")).to_be_visible()


@then(parsers.parse('the chat shows a Session hand-off card for "{name}"'))
def then_session_handoff_card(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    card = page.locator(".reply-context", has_text="Session hand-off")
    expect(card).to_be_visible(timeout=8000)


@then("the chat has no unread divider")
def then_no_unread_divider(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".unread-divider")).to_have_count(0)


@then(parsers.parse('I see the unread divider above "{name}"\'s new update'))
def then_see_unread_divider(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".unread-divider")).to_be_visible()
    expect(
        page.locator(
            ".msg-assistant", has_text="Fresh autonomous update while you were away."
        )
    ).to_be_visible()


@then("Escape blurs the focused composer before leaving the employee page")
def then_escape_blurs_composer_first(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    composer = page.locator(".chat-composer textarea")
    composer.focus()
    composer.fill("Unsent note")
    page.keyboard.press("Escape")
    # First Escape blurs the textarea while staying on the employee page
    expect(page.locator(".detail")).to_be_visible()
    expect(composer).not_to_be_focused()
    # Second Escape returns to the crew stage
    page.keyboard.press("Escape")
    expect(page.locator(".stage")).to_be_visible()


@when(parsers.parse('I select text in "{name}"\'s reply and click Quote'))
def when_select_and_quote(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    msg = page.locator(".msg-assistant p").first
    expect(msg).to_be_visible()
    selected = msg.evaluate(
        """(el) => {
            const range = document.createRange();
            range.selectNodeContents(el);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
            return sel.toString().trim();
        }"""
    )
    assert selected
    ui_ctx["quoted_text"] = selected
    quote_btn = page.locator(".quote-popover")
    expect(quote_btn).to_be_visible()
    before = quote_btn.bounding_box()
    assert before is not None
    cx = before["x"] + before["width"] / 2
    cy = before["y"] + before["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.wait_for_timeout(120)
    during = quote_btn.bounding_box()
    assert during is not None
    assert abs(during["x"] - before["x"]) < 4 and abs(during["y"] - before["y"]) < 4
    page.mouse.up()


@then(
    "the chat composer contains the quoted text followed by an empty line with cursor at the end"
)
def then_composer_has_quote_and_cursor(ui_ctx: dict[str, Any]) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".quote-popover")).to_be_hidden()
    composer = page.locator(".chat-composer textarea")
    expected = f"> {ui_ctx['quoted_text']}\n\n"
    expect(composer).to_have_value(expected)
    expect(composer).to_be_focused()
    cursor = composer.evaluate("(el) => [el.selectionStart, el.selectionEnd]")
    assert cursor == [len(expected), len(expected)]
    page.keyboard.type("My reply")
    expect(composer).to_have_value(f"{expected}My reply")


@when(parsers.parse('I drag "{name}" to a new spot on the scene stage'))
def when_drag_actor_on_scene(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    actor = page.locator(".scene-actor", has_text=name)
    expect(actor).to_be_visible()
    before = actor.bounding_box()
    assert before is not None
    ui_ctx["drag_before"] = before
    cx = before["x"] + before["width"] / 2
    cy = before["y"] + before["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + 160, cy + 70, steps=10)
    page.mouse.up()


@then(parsers.parse('"{name}" moved to the new spot without opening the detail page'))
def then_actor_moved_without_opening(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    expect(page.locator(".stage")).to_be_visible()
    expect(page.locator(".detail")).to_have_count(0)
    actor = page.locator(".scene-actor", has_text=name)
    after = actor.bounding_box()
    before = ui_ctx["drag_before"]
    assert after is not None
    assert after["x"] - before["x"] > 100
    assert after["y"] - before["y"] > 35
    ui_ctx["drag_pos"] = actor.evaluate("(el) => [el.style.left, el.style.top]")


@then(parsers.parse('"{name}" stays at the moved spot on the scene stage'))
def then_actor_stays_at_moved_spot(ui_ctx: dict[str, Any], name: str) -> None:
    page: Page = ui_ctx["page"]
    actor = page.locator(".scene-actor", has_text=name)
    expect(actor).to_be_visible()
    reloaded_pos = actor.evaluate("(el) => [el.style.left, el.style.top]")
    assert reloaded_pos == ui_ctx["drag_pos"]


@then("there are no browser console or page errors")
def then_no_errors(ui_ctx: dict[str, Any]) -> None:
    assert ui_ctx["errors"] == [], f"Browser errors: {ui_ctx['errors']}"
