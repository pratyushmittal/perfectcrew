"""Audition configured models in parallel (pitch + requested permissions)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass
from typing import Any, Literal, cast
from uuid import uuid4

from openai.types.responses import ParsedResponse
from pydantic import BaseModel, Field

from perfectcrew.core import ai_models, hr, work
from perfectcrew.core.avatars import choose_avatars
from perfectcrew.core.config import load_config
from perfectcrew.core.hr import (
    EmployeePermissions,
    GrantedBrowserLogin,
    GrantedDirectory,
    GrantedMCPServer,
)

logger = logging.getLogger("perfectcrew.llm_calls.auditions")


@dataclass
class JobBrief:
    job_description: str
    current_struggle: str
    success_definition: str


class DirectoryPermissionRequest(BaseModel):
    id: str = Field(..., description="Short snake_case identifier, e.g. 'app_logs'.")
    label: str = Field(..., description="Human-friendly name, e.g. 'Application Logs'.")
    why_needed: str = Field(
        ..., description="One sentence explaining why this folder is needed."
    )
    access_mode: Literal["read", "read_write"] = "read"


class MCPPermissionRequest(BaseModel):
    id: str = Field(
        ..., description="Short snake_case identifier, e.g. 'github' or 'gmail'."
    )
    name: str = Field(..., description="Display name of the service / MCP server.")
    why_needed: str = Field(
        ..., description="One sentence explaining why this MCP is needed."
    )
    url: str = Field(
        ...,
        description="Remote Streamable HTTP MCP server URL (e.g. 'https://api.githubcopilot.com/mcp/').",
    )
    oauth: bool = Field(
        default=True,
        description="True if the remote HTTP MCP server uses OAuth browser login.",
    )


class BrowserLoginRequest(BaseModel):
    id: str = Field(
        ..., description="Short snake_case identifier, e.g. 'x_twitter' or 'linkedin'."
    )
    name: str = Field(..., description="Website or service name, e.g. 'X (Twitter)'.")
    url: str = Field(
        ...,
        description="Website login or homepage URL for the user to sign in, e.g. 'https://x.com/login'.",
    )
    why_needed: str = Field(
        ..., description="One sentence explaining why browser access is needed."
    )


class PermissionsPlan(BaseModel):
    """Structured permissions the candidate will need once hired."""

    summary: str = Field(
        ...,
        description="One short paragraph summarizing what you need to start Day 1.",
    )
    directories: list[DirectoryPermissionRequest] = Field(default_factory=list)
    mcp_servers: list[MCPPermissionRequest] = Field(default_factory=list)
    browser_logins: list[BrowserLoginRequest] = Field(default_factory=list)


class CandidatePitch(BaseModel):
    """Structured pitch + permissions request returned by each auditioning model."""

    employee_name: str = Field(
        ..., description="Short, memorable first name for yourself."
    )
    role_title: str = Field(
        ...,
        description="Concise job title that you'd like to have, e.g. 'X Hyper', 'Security Officer 007' or 'Creative Writer'.",
    )
    pitch_points: list[str] = Field(
        ...,
        description="3 to 5 crisp bullet points explaining how you would approach the role, your top ideas, and the concrete value/outcomes you will bring.",
    )
    permissions: PermissionsPlan = Field(
        ...,
        description="Minimal essential permissions (MCPs, browser logins, or local folders) you would need on Day 1 if hired.",
    )


def _interview_user_prompt(brief: JobBrief, about: str) -> str:
    # Note: `compact._extract_job_brief` slices between `## About Us` and `\n\nCan you please tell us:`.
    return (
        "Hey, thanks for showing your interest in working with us. These are the details:\n\n"
        f"## About Us\n{about}\n\n"
        f"## Job Description\n{brief.job_description}\n\n"
        f"## Current Struggle\n{brief.current_struggle}\n\n"
        f"## Definition of Success\n{brief.success_definition}\n\n"
        "Can you please tell us:\n"
        "1. What would you do if we hire you and how will you add value? Basically, how will you approach it, "
        "what outcomes do you see, and throw the ideas on top of your mind. Pick a short first name and role title, "
        "and keep it short and crisp (3 to 5 bullets), because we need to go through dozens of applications.\n"
        "2. What permissions (`permissions`) you would need on Day 1 to actually do the job:\n"
        "   - `mcp_servers`: Prefer real, well-known remote HTTP/OAuth MCP servers (you have `web_search` available if you want to verify an MCP URL).\n"
        "   - `browser_logins`: If no good MCP server exists for a web service you need (e.g. X/Twitter, LinkedIn, dashboards), "
        "request a browser login with the site URL so we can sign in inside your dedicated Chrome profile.\n"
        "   - `directories`: Local folders or git repos on this Mac that you need to read or edit "
        "(just name/describe what folder you need — we'll pick the actual path on our Mac)."
    )


def _permissions_from_plan(plan: PermissionsPlan) -> EmployeePermissions:
    return EmployeePermissions(
        summary=plan.summary,
        directories=[GrantedDirectory(**d.model_dump()) for d in plan.directories],
        mcp_servers=[GrantedMCPServer(**m.model_dump()) for m in plan.mcp_servers],
        browser_logins=[
            GrantedBrowserLogin(**b.model_dump()) for b in plan.browser_logins
        ],
    )


async def _audition_candidate(
    *,
    brief: JobBrief,
    about: str,
    model_name: str,
    avatar_id: int,
    batch_id: str,
) -> dict[str, Any]:
    employee = hr.create_employee(
        model_name=model_name,
        avatar_id=avatar_id,
        audition_batch_id=batch_id,
    )

    pitch_dict: dict[str, Any] | None = None
    try:
        resp, _ = await work.get_response(
            employee,
            [
                {
                    "role": "user",
                    "content": _interview_user_prompt(brief, about),
                    "is_automated": True,
                }
            ],
            text_format=CandidatePitch,
        )
        parsed = cast(ParsedResponse[CandidatePitch], resp).output_parsed
        if parsed is None:
            employee.last_error = "Model returned an empty structured response."
        else:
            employee.name = parsed.employee_name
            employee.role_title = parsed.role_title
            employee.permissions = _permissions_from_plan(parsed.permissions)
            employee.last_error = ""
            pitch_dict = parsed.model_dump()
        hr.save_employee(employee)
    except Exception as exc:
        logger.warning("Audition failed for model %s: %s", model_name, exc)
        employee.last_error = f"{type(exc).__name__}: {exc}"
        hr.save_employee(employee)

    return {**asdict(employee), "pitch": pitch_dict}


async def audition_candidates(brief: JobBrief) -> list[dict[str, Any]]:
    if not ai_models.AUDITION_MODELS:
        raise ValueError("No models configured in core/ai_models.py.")
    about = load_config().about.strip()
    if not about:
        raise ValueError(
            "Please add a short 'About Your Organisation' description in Settings before auditioning candidates."
        )
    # Discard stale unhired candidates from any previous abandoned audition.
    hr.cleanup_candidates()
    batch_id = uuid4().hex[:8]
    avatar_ids = choose_avatars(
        (emp.avatar_id for emp in hr.get_employees()),
        len(ai_models.AUDITION_MODELS),
    )
    tasks = [
        _audition_candidate(
            brief=brief,
            about=about,
            model_name=model.name,
            avatar_id=avatar_id,
            batch_id=batch_id,
        )
        for model, avatar_id in zip(ai_models.AUDITION_MODELS, avatar_ids, strict=True)
    ]
    return list(await asyncio.gather(*tasks))
