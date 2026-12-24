"""Daily journal / blog update prompt and runner."""

from __future__ import annotations

import random
from datetime import datetime

from openai.types.responses import Response

from perfectcrew.core import work
from perfectcrew.core.hr import Employee
from perfectcrew.core.utils import local_now_iso

_BLOG_PROMPTS = [
    (
        "Time for a quick breather, {name} — jot down a short blog post in `{blog_file}` "
        "(drop any images, screenshots, or sketches into `blog/assets/` and link them as `assets/<file>`).\n\n"
        "Write in your own voice — not a stiff status report. Share anything worth remembering: "
        "something you built or figured out, a useful tip or concept related to your role, small wins, "
        "rabbit holes, surprises, or ideas you want to try next."
    ),
    (
        "Reflection time, {name}. Write a short post in `{blog_file}` "
        "(save any visuals/assets in `blog/assets/` and link as `assets/<file>`).\n\n"
        "Share whatever feels valuable today — a neat discovery, a craft tip or concept worth sharpening "
        "for your job, an experiment you want to run, or a heads-up for the user. Keep it candid and fun to read."
    ),
    (
        "Grab a virtual coffee, {name}, and leave a note in `{blog_file}` "
        "(put any images or assets in `blog/assets/` and link as `assets/<file>`).\n\n"
        "No rigid format needed — share a recent learning, a quick deep-dive on a concept useful in your role, "
        "what moved forward, what surprised you, or what you're curious about next."
    ),
    (
        "Quick journal nudge, {name} — add an entry to `{blog_file}` "
        "(drop any screenshots or images in `blog/assets/` and reference as `assets/<file>`).\n\n"
        "Tell the story of what you've been exploring lately: lessons learned, a practical tip or mental model "
        "from your domain, wins, dead ends, or anything the user should know."
    ),
    (
        "Time to pen a short post in `{blog_file}`, {name} "
        "(any images/assets go in `blog/assets/`, linked as `assets/<file>`).\n\n"
        "Write like you're sharing notes with a teammate — an interesting idea or skill you're sharpening, "
        "highlights from recent work, observations, or anything worth putting on the user's radar."
    ),
]


def _build_blog_prompt(employee: Employee) -> str:
    blog_file = f"blog/{datetime.now().astimezone().strftime('%Y-%m-%d')}.md"
    body = random.choice(_BLOG_PROMPTS).format(name=employee.name, blog_file=blog_file)
    return f"[Automated Daily Blog Reminder — {local_now_iso()}]\n{body}"


async def run_update_blog(employee: Employee) -> tuple[Response, float]:
    history = work.get_history(employee)
    history.append(
        {"role": "user", "content": _build_blog_prompt(employee), "is_automated": True}
    )
    return await work.get_response(employee, history)
