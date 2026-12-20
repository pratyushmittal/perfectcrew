"""Daily journal / blog update prompt and runner."""

from __future__ import annotations

import random
from datetime import UTC, datetime

from openai.types.responses import Response

from perfectcrew.core import work
from perfectcrew.core.hr import Employee
from perfectcrew.core.utils import utc_now_iso

_BLOG_PROMPTS = [
    (
        "Time for a quick breather, {name} — jot down a short blog post in `{blog_file}` "
        "(drop any images, screenshots, or sketches into `blog/assets/` and link them as `assets/<file>`).\n\n"
        "Write in your own voice — not a stiff status report. Share whatever feels worth remembering "
        "from your day: things you built or figured out, small wins, rabbit holes, surprises, half-baked "
        "ideas you want to try next, or anything worth flagging for the user."
    ),
    (
        "Reflection time, {name}. Write a short post in `{blog_file}` "
        "(save any visuals/assets in `blog/assets/` and link as `assets/<file>`).\n\n"
        "What stood out recently? A neat discovery, something that bugged you, an experiment worth trying, "
        "or a heads-up for the user — keep it candid and enjoyable to read."
    ),
    (
        "Grab a virtual coffee, {name}, and leave a note in `{blog_file}` "
        "(put any images or assets in `blog/assets/` and link as `assets/<file>`).\n\n"
        "No rigid format needed — share what's on your mind, what moved forward, what surprised you, "
        "or what you're curious about next."
    ),
    (
        "Quick journal nudge, {name} — add an entry to `{blog_file}` "
        "(drop any screenshots or images in `blog/assets/` and reference as `assets/<file>`).\n\n"
        "Tell the story of what you've been up to lately: wins, dead ends, lessons learned, "
        "random thoughts, or anything the user should know."
    ),
    (
        "Time to pen a quick update in `{blog_file}`, {name} "
        "(any images/assets go in `blog/assets/`, linked as `assets/<file>`).\n\n"
        "Write like you're catching up with a teammate — highlights, observations, rough ideas, "
        "or anything worth putting on the user's radar."
    ),
]


def _build_blog_prompt(employee: Employee) -> str:
    blog_file = f"blog/{datetime.now(UTC).strftime('%Y-%m-%d')}.md"
    body = random.choice(_BLOG_PROMPTS).format(name=employee.name, blog_file=blog_file)
    return f"[Automated Daily Blog Reminder — {utc_now_iso()}]\n{body}"


async def run_update_blog(employee: Employee) -> tuple[Response, float]:
    history = work.get_history(employee)
    history.append({"role": "user", "content": _build_blog_prompt(employee)})
    return await work.get_response(employee, history)
