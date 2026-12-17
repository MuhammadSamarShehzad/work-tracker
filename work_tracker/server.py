"""MCP server: one set of ticket and timesheet tools for Odoo and Jira, usable from any IDE.

Ids are always prefixed with the system: projects "odoo:64" or "jira:MKT", tickets "odoo:8524" or "jira:MKT-12".
"""

import difflib
import functools
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from work_tracker import setup_web, trackers
from work_tracker.trackers import TrackerError

MEMORY = Path.home() / ".config" / "work-tracker" / "projects.json"

server = MCPServer(
    name="work-tracker",
    instructions=(
        "Tools for the user's Odoo and Jira tickets and timesheets. Before any ticket work, call find_project with "
        "the absolute path of the current workspace folder. If it returns `project`, use it. If it returns "
        "`candidates`, ask the user which one is right, then call remember_project so you never ask again. "
        "Show ticket links to the user: always the full URL from the tool result (never just an id or a short "
        "form), on every row of any table or list of tickets. "
        "Before moving tickets or logging time, state exactly what you will do "
        "(tickets, hours, dates) unless the user already gave those details. If Odoo or Jira is not set up or a key "
        "expired, call connect_accounts; never ask the user to paste keys into the chat. "
        "LOGGING TIME: when the user gives hours and what they worked on, do not dump everything on one ticket. "
        "Find the relevant tickets (list_tickets with mine=True and text searches on the work described, "
        "get_ticket to confirm), then split the hours across the tickets the work really belongs to, in "
        "proportion to the work described, using sensible hours (quarter-hour steps) that add up exactly to the "
        "total. Put it all on one ticket only when the work genuinely belongs to just that one. Write a specific "
        "description per entry. After logging, show a table with one row per ticket: full ticket URL, title, "
        "hours, current stage and state. For ODOO tickets only, then ask the user, briefly, "
        "whether to change the state of any of them, and list the options: In Progress, Changes Requested, "
        "Approved, Cancelled, Done. Only call set_ticket_state after the user answers. For JIRA tickets never ask "
        "this question and never offer a status change; just show the links. If a log touched both systems, ask "
        "only about the Odoo tickets."
    ),
)


# -- helpers ----------------------------------------------------------------------------------------------

def _split(ref: str) -> tuple[str, str]:
    system, sep, ident = ref.partition(":")
    if not sep or system not in ("odoo", "jira") or not ident:
        raise TrackerError(f"Expected an id like 'odoo:123' or 'jira:ABC-1', got '{ref}'.")
    return system, ident


def _prefix(system: str, rows: list[dict]) -> list[dict]:
    return [{**r, "id": f"{system}:{r['id']}"} for r in rows]


def _memory() -> dict[str, str]:
    try:
        return json.loads(MEMORY.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _tokens(text: str) -> list[str]:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)  # camelCase -> camel Case
    return [t for t in re.split(r"[^a-z0-9]+", spaced.lower()) if t]


def _score(folder: str, name: str) -> float:
    a, b = _tokens(folder), _tokens(name)
    if not a or not b:
        return 0.0
    overlap = len(set(a) & set(b)) / len(set(a) | set(b))
    similar = difflib.SequenceMatcher(None, "".join(a), "".join(b)).ratio()
    return round(max(overlap, similar), 3)


def _run(fn: Any) -> Any:
    try:
        return fn()
    except TrackerError as exc:
        return {"error": str(exc)}


def safe(fn: Any) -> Any:
    """Every tool returns {"error": ...} with a readable message instead of failing."""
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except (TrackerError, ValueError) as exc:
            return {"error": str(exc)}
    return wrapper


# -- tools ------------------------------------------------------------------------------------------------

@server.tool()
@safe
def find_project(workspace_path: str) -> dict:
    """Find the Odoo or Jira project for a workspace folder (pass the absolute path of the open folder)."""
    path = str(Path(workspace_path).expanduser().resolve())
    remembered = _memory().get(path)
    if remembered:
        return {"project": remembered, "remembered": True}
    folder = Path(path).name
    candidates = []
    for system in trackers.configured():
        try:
            for p in trackers.get(system).projects():
                candidates.append({"project": f"{system}:{p['id']}", "name": p["name"], "system": system,
                                   "score": _score(folder, p["name"])})
        except TrackerError as exc:
            candidates.append({"system": system, "error": str(exc)})
    ranked = sorted((c for c in candidates if "score" in c), key=lambda c: -c["score"])
    errors = [c for c in candidates if "error" in c]
    if ranked and ranked[0]["score"] >= 0.85 and (len(ranked) == 1 or ranked[1]["score"] <= ranked[0]["score"] - 0.15):
        remember_project(path, ranked[0]["project"])
        return {"project": ranked[0]["project"], "name": ranked[0]["name"], "remembered": False, "auto_saved": True}
    return {"candidates": ranked[:5], "errors": errors or None,
            "next": "Ask the user which project this folder belongs to, then call remember_project."}


@server.tool()
@safe
def remember_project(workspace_path: str, project: str) -> dict:
    """Save which project a workspace folder belongs to (project like 'odoo:64' or 'jira:MKT')."""
    _split(project)
    path = str(Path(workspace_path).expanduser().resolve())
    data = _memory()
    data[path] = project
    MEMORY.parent.mkdir(parents=True, exist_ok=True)
    MEMORY.write_text(json.dumps(data, indent=2))
    return {"saved": True, "workspace": path, "project": project}


@server.tool()
@safe
def list_projects(query: str = "") -> list[dict] | dict:
    """List projects in every connected system, optionally filtered by name."""
    def run() -> list[dict]:
        out = []
        for system in trackers.configured():
            out += [{"project": f"{system}:{p['id']}", "name": p["name"]} for p in trackers.get(system).projects(query)]
        return out
    return _run(run)


@server.tool()
@safe
def project_statuses(project: str) -> list[str] | dict:
    """Stage / status names a project's tickets can be in (e.g. Backlog, In Progress, In Review, Done)."""
    system, ident = _split(project)
    return _run(lambda: trackers.get(system).statuses(ident))


@server.tool()
@safe
def list_tickets(project: str, status: str | None = None, mine: bool = False, text: str | None = None,
                 limit: int = 100) -> list[dict] | dict:
    """Tickets in a project. Filter by status name, tickets assigned to me, or words in the title."""
    system, ident = _split(project)
    return _run(lambda: _prefix(system, trackers.get(system).tickets(ident, status, mine, text, min(limit, 500))))


@server.tool()
@safe
def get_ticket(ticket: str) -> dict:
    """Full details of one ticket, including its description (ticket like 'odoo:8524' or 'jira:MKT-12')."""
    system, ident = _split(ticket)
    return _run(lambda: {**trackers.get(system).ticket(ident), "id": ticket})


@server.tool()
@safe
def move_ticket(ticket: str, status: str) -> dict:
    """Move a ticket to another stage / status, by name (e.g. 'In Progress')."""
    system, ident = _split(ticket)
    return _run(lambda: {**trackers.get(system).move(ident, status), "id": ticket})


@server.tool()
@safe
def set_ticket_state(ticket: str, state: str) -> dict:
    """Set an Odoo ticket's state, the circle on the card (In Progress, Changes Requested, Approved, Cancelled, Done).
    This is separate from the stage / column that move_ticket changes. Not available for Jira."""
    system, ident = _split(ticket)
    return _run(lambda: {**trackers.get(system).set_state(ident, state), "id": ticket})


@server.tool()
@safe
def log_time(ticket: str, hours: float, description: str, day: str | None = None) -> dict:
    """Log time on ONE ticket. `day` is YYYY-MM-DD (default today). `description` says what was done.
    To log a day of work, call this once per relevant ticket, splitting the hours between them (see server
    instructions), then show the full ticket URLs and offer to change their states."""
    system, ident = _split(ticket)
    if not 0 < hours <= 24:
        return {"error": "hours must be between 0 and 24"}
    when = date.fromisoformat(day) if day else date.today()
    return _run(lambda: {**trackers.get(system).log_time(ident, hours, when, description), "id": ticket})


@server.tool()
@safe
def add_comment(ticket: str, text: str) -> dict:
    """Post a comment on a ticket."""
    system, ident = _split(ticket)
    return _run(lambda: {**trackers.get(system).comment(ident, text), "id": ticket})


@server.tool()
@safe
def my_timesheets(date_from: str, date_to: str | None = None, system: str | None = None) -> dict:
    """My logged time between two dates (YYYY-MM-DD), per system, with totals per day."""
    start = date.fromisoformat(date_from)
    end = date.fromisoformat(date_to) if date_to else start
    result: dict[str, Any] = {}
    for name in [system] if system else trackers.configured():
        rows = _run(lambda name=name: trackers.get(name).timesheets(start, end))
        if isinstance(rows, dict):
            result[name] = rows
            continue
        totals: dict[str, float] = {}
        for r in rows:
            totals[r["date"]] = round(totals.get(r["date"], 0) + r["hours"], 2)
        result[name] = {"entries": rows, "hours_per_day": totals}
    return result


@server.tool()
def connect_accounts() -> dict:
    """Open a page in the user's browser to enter or update their Odoo / Jira login (API key or token).
    Use when a tool says a system is not set up or a key expired. Keys go into the computer's password
    store and never through the chat."""
    url, _ = setup_web.start()
    opened = setup_web.open_url(url)
    return {"url": url, "opened_in_browser": opened,
            "next": "Ask the user to fill in the page (show the link if it did not open) and say when done."}


@server.tool()
def connection_status() -> dict:
    """Whether Odoo and Jira are connected for this user."""
    return trackers.check()


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
