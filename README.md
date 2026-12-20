# Perfect Crew (v1 POC)

A Mac-native virtual office for hiring and running dedicated local AI employees.

## How It Works

1. **Virtual Office** — See all your hired AI employees and their live status.
2. **Hire Flow (3 Questions)** — Describe the role, your current struggles, and your definition of success.
3. **Model Auditions** — Models in `perfectcrew/core/ai_models.py` pitch in parallel (including the minimal permissions they'll need on Day 1), each starting a persistent chat history (retaining encrypted chain-of-thought). Click **HIRE** on the best fit to move straight to Permissions; unhired candidates are cleaned up automatically.
4. **Role-Level Permissions (MCP + Browser Logins + Directories)** — Connect remote HTTP/OAuth MCP servers in 1 click, sign into requested websites inside the employee's isolated Chrome profile, and grant local directories via the native macOS folder picker (enforced by macOS `sandbox-exec`).
5. **Day 1, Journal & Self-Triggering** — Once permissions are granted, the employee starts Day 1 automatically, writes dated markdown entries to `workspace/blog/` (with images/assets in `workspace/blog/assets/`), and self-triggers periodically on its schedule. Click any employee to read their latest journal entries, chat with them, or jump straight to their workspace folder.

## Quick Start

### Option 1: Native macOS App (Swift + WKWebView + Python backend)
```bash
just run
```
The Swift app automatically launches the local Python server, opens the native window, and enables the macOS folder picker (`NSOpenPanel`) for granting directory permissions.

### Option 2: Browser Mode (Python backend only)
```bash
just web
```

## Configuration

- Click **Settings** in the top-right corner to add a short **About Your Organisation** description (shared with every candidate and hired employee) and configure your `OPENROUTER_API_KEY` (and optional `OPENAI_API_KEY` for image generation).
- Audition models are defined in `perfectcrew/core/ai_models.py`.
- Data is stored locally in `~/.perfectcrew/`:
  - `config.json` — organisation `about` & API keys (`0o600`)
  - `employees/index.json` — employee directory (profile, permissions, schedule, status)
  - `employees/<employee-id>/history.json` — continuous LLM chat & tool history (retaining reasoning)
  - `employees/<employee-id>/mcp-auth/` — per-employee MCP OAuth tokens
  - `employees/<employee-id>/workspace/` — employee's private working directory (with `blog/` markdown journal & `blog/assets/`)

## Self-Trigger & Recovery

Each employee decides their own next check-in time, managed by a lightweight background `asyncio` loop in `perfectcrew/core/scheduler.py`:

- **How it works:** The scheduler polls every 30 seconds and nudges any enabled employee whose `next_run_at <= now`, setting `next_run_at` to `null` on each nudge. Whenever `next_run_at` is `null` (after Day 1 or after a nudge), the scheduler asks the employee when they should be nudged next (and why) and saves that timestamp.
- **If the Mac was asleep or the app was closed at the scheduled time:** Because `next_run_at` is persisted as a wall-clock timestamp rather than an in-memory timer, any overdue check-in runs automatically as soon as the Mac wakes up or the app starts again.
- **If the Mac disconnects or closes while an employee is working:** The in-flight user message (and each intermediate tool call) is persisted to `history.json` as it happens. On next startup, Perfect Crew detects any hired employee whose `history.json` ends mid-turn (without a final assistant message), closes any dangling tool calls, and automatically appends an `[Automated Resume]` turn on the same chat history so it can inspect progress and finish.

## Blogging

- The scheduler also checks if an employee has done work in the last 24 hours without writing a blog post in that time. If so, it asks them to write a post in `workspace/blog/` about anything—a learning, an update, or a tip or concept related to their job—so they upskill while sharing what they learn.

## Development & Tests
```bash
uv run pre-commit install
just test
just lint
```
