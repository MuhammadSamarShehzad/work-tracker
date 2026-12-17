"""Odoo and Jira behind one interface, so every tool works the same for both."""

import base64
import html
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from typing import Any

import truststore

from work_tracker import keychain

# Check HTTPS certificates with the computer's own trusted certificates (like the browser does), not Python's
# own list: that list is often incomplete on Windows and misses company VPN / antivirus certificates.
_SSL = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


# Odoo's "Projects" action id in the portal URL (/odoo/action-268/<project>/tasks/<task>). It is the same for
# everyone on the company database; set WORK_TRACKER_ODOO_ACTION if it ever changes.
ODOO_ACTION = os.environ.get("WORK_TRACKER_ODOO_ACTION", "268")


class TrackerError(Exception):
    pass


def _request(method: str, url: str, headers: dict[str, str], body: Any = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", "Accept": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=60, context=_SSL) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        if exc.code in (401, 403):
            raise TrackerError(f"Access refused ({exc.code}). The key or token may have expired: use the connect_accounts tool (or run `wt setup`) to enter a new one.") from exc
        raise TrackerError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, ssl.SSLCertVerificationError):
            raise TrackerError(f"Cannot check the security certificate of {urllib.parse.urlsplit(url).netloc}: "
                               f"{exc.reason.verify_message}. If the site opens in your browser, a company VPN "
                               "or antivirus may be inspecting HTTPS: ask IT.") from exc
        raise TrackerError(f"Cannot reach {urllib.parse.urlsplit(url).netloc}: {exc.reason}") from exc


def _plain(text: str | None) -> str:
    text = re.sub(r"<br\s*/?>|</p>|</li>", "\n", text or "")
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


class Odoo:
    system = "odoo"

    def __init__(self) -> None:
        self.url = (keychain.get("odoo_url") or "").rstrip("/")
        self.db, self.login, self.key = keychain.get("odoo_db"), keychain.get("odoo_login"), keychain.get("odoo_key")
        if not all((self.url, self.db, self.login, self.key)):
            raise TrackerError("Odoo is not set up: use the connect_accounts tool (or run `wt setup`).")
        self._uid: int | None = None
        self._employee: int | None = None
        self._states: dict[str, str] | None = None

    def _state_options(self) -> dict[str, str]:
        """The task status choices of this Odoo (key -> label), e.g. '03_approved' -> 'Approved'."""
        if self._states is None:
            field = self._call("project.task", "fields_get", [["state"]], {"attributes": ["selection"]})
            self._states = dict(field.get("state", {}).get("selection", []))
        return self._states

    def _state_label(self, key: str | None) -> str | None:
        return self._state_options().get(key, key) if key else None

    def _rpc(self, service: str, method: str, *args: Any) -> Any:
        out = _request("POST", f"{self.url}/jsonrpc", {}, {"jsonrpc": "2.0", "method": "call",
                       "params": {"service": service, "method": method, "args": list(args)}})
        if out.get("error"):
            data = out["error"].get("data") or {}
            raise TrackerError(data.get("message") or out["error"].get("message", "Odoo error"))
        return out["result"]

    @property
    def uid(self) -> int:
        if self._uid is None:
            self._uid = self._rpc("common", "authenticate", self.db, self.login, self.key, {})
            if not self._uid:
                raise TrackerError("Odoo refused the login: use the connect_accounts tool (or run `wt setup`) to enter a new Odoo API key.")
        return self._uid

    def _call(self, model: str, method: str, args: list, kw: dict | None = None) -> Any:
        return self._rpc("object", "execute_kw", self.db, self.uid, self.key, model, method, args, kw or {})

    def link(self, ticket_id: str | int, project_id: int | None = None) -> str:
        """Full browser link to the ticket, inside its project, as the user's portal shows it."""
        if project_id is None:
            task = self._call("project.task", "read", [[int(ticket_id)]], {"fields": ["project_id"]})
            project_id = task[0]["project_id"][0] if task and task[0]["project_id"] else None
        if project_id is None:
            return f"{self.url}/odoo/project.task/{ticket_id}"
        return f"{self.url}/odoo/action-{ODOO_ACTION}/{project_id}/tasks/{ticket_id}"

    def projects(self, query: str = "") -> list[dict]:
        domain = [["name", "ilike", query]] if query else []
        rows = self._call("project.project", "search_read", [domain], {"fields": ["id", "name"], "limit": 200})
        return [{"id": str(r["id"]), "name": r["name"]} for r in rows]

    def statuses(self, project_id: str) -> list[str]:
        rows = self._call("project.task.type", "search_read", [[["project_ids", "in", [int(project_id)]]]],
                          {"fields": ["name"], "order": "sequence"})
        return [r["name"] for r in rows]

    def tickets(self, project_id: str, status: str | None, mine: bool, text: str | None, limit: int) -> list[dict]:
        domain: list = [["project_id", "=", int(project_id)]]
        if status:
            domain.append(["stage_id.name", "ilike", status])
        if mine:
            domain.append(["user_ids", "in", [self.uid]])
        if text:
            domain.append(["name", "ilike", text])
        rows = self._call("project.task", "search_read", [domain], {
            "fields": ["id", "name", "stage_id", "state", "tag_ids", "effective_hours"], "order": "sequence,id", "limit": limit})
        return [{"id": str(r["id"]), "title": r["name"], "status": r["stage_id"][1] if r["stage_id"] else None,
                 "state": self._state_label(r.get("state")), "hours_logged": r["effective_hours"], "url": self.link(r["id"], int(project_id))} for r in rows]

    def ticket(self, ticket_id: str) -> dict:
        rows = self._call("project.task", "read", [[int(ticket_id)]], {
            "fields": ["name", "stage_id", "state", "description", "project_id", "user_ids", "effective_hours", "tag_ids"]})
        if not rows:
            raise TrackerError(f"Odoo task {ticket_id} not found.")
        r = rows[0]
        tags = self._call("project.tags", "read", [r["tag_ids"]], {"fields": ["name"]}) if r["tag_ids"] else []
        return {"id": ticket_id, "title": r["name"], "status": r["stage_id"] and r["stage_id"][1],
                "state": self._state_label(r.get("state")), "project": r["project_id"] and r["project_id"][1], "tags": [t["name"].strip() for t in tags],
                "hours_logged": r["effective_hours"], "description": _plain(r["description"]),
                "url": self.link(ticket_id, r["project_id"] and r["project_id"][0])}

    def move(self, ticket_id: str, status: str) -> dict:
        task = self._call("project.task", "read", [[int(ticket_id)]], {"fields": ["project_id"]})[0]
        stages = self._call("project.task.type", "search_read",
                            [[["project_ids", "in", [task["project_id"][0]]]]], {"fields": ["id", "name"]})
        match = [s for s in stages if s["name"].lower() == status.lower()] or \
                [s for s in stages if status.lower() in s["name"].lower()]
        if len(match) != 1:
            raise TrackerError(f"Unknown or ambiguous status '{status}'. Options: {[s['name'] for s in stages]}")
        self._call("project.task", "write", [[int(ticket_id)], {"stage_id": match[0]["id"]}])
        return {"id": ticket_id, "status": match[0]["name"], "url": self.link(ticket_id, task["project_id"][0])}

    def set_state(self, ticket_id: str, state: str) -> dict:
        options = self._state_options()
        want = state.strip().lower()
        match = [k for k, v in options.items() if want in (k.lower(), v.lower())] or \
                [k for k, v in options.items() if want in v.lower()]
        if len(match) != 1:
            raise TrackerError(f"Unknown or ambiguous state '{state}'. Options: {list(options.values())}")
        self._call("project.task", "write", [[int(ticket_id)], {"state": match[0]}])
        return {"id": ticket_id, "state": options[match[0]], "url": self.link(ticket_id)}

    @property
    def employee(self) -> int:
        if self._employee is None:
            me = self._call("res.users", "read", [[self.uid]], {"fields": ["employee_ids"]})[0]
            if not me["employee_ids"]:
                raise TrackerError("Your Odoo user has no employee record, so time cannot be logged.")
            self._employee = me["employee_ids"][0]
        return self._employee

    def log_time(self, ticket_id: str, hours: float, day: date, note: str) -> dict:
        task = self._call("project.task", "read", [[int(ticket_id)]], {"fields": ["project_id"]})[0]
        line = self._call("account.analytic.line", "create", [{
            "date": day.isoformat(), "employee_id": self.employee, "project_id": task["project_id"][0],
            "task_id": int(ticket_id), "name": note, "unit_amount": hours}])
        return {"id": ticket_id, "timesheet_line": line, "hours": hours, "date": day.isoformat(),
                "url": self.link(ticket_id, task["project_id"][0])}

    def comment(self, ticket_id: str, text: str) -> dict:
        self._call("project.task", "message_post", [[int(ticket_id)]],
                   {"body": html.escape(text).replace("\n", "<br/>"), "message_type": "comment"})
        return {"id": ticket_id, "commented": True, "url": self.link(ticket_id)}

    def timesheets(self, date_from: date, date_to: date) -> list[dict]:
        rows = self._call("account.analytic.line", "search_read", [[
            ["employee_id", "=", self.employee], ["date", ">=", date_from.isoformat()], ["date", "<=", date_to.isoformat()]]],
            {"fields": ["date", "project_id", "task_id", "unit_amount", "name"], "order": "date desc"})
        return [{"date": r["date"], "project": r["project_id"] and r["project_id"][1],
                 "ticket": r["task_id"] and r["task_id"][1], "ticket_id": r["task_id"] and str(r["task_id"][0]),
                 "hours": r["unit_amount"], "note": r["name"]} for r in rows]


class Jira:
    system = "jira"

    def __init__(self) -> None:
        self.url = (keychain.get("jira_url") or "").rstrip("/")
        email, token = keychain.get("jira_email"), keychain.get("jira_token")
        if not all((self.url, email, token)):
            raise TrackerError("Jira is not set up: use the connect_accounts tool (or run `wt setup`).")
        self._auth = {"Authorization": "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()}
        self._me: str | None = None

    def _api(self, method: str, path: str, body: Any = None) -> Any:
        return _request(method, f"{self.url}/rest/api/3{path}", self._auth, body)

    @property
    def me(self) -> str:
        if self._me is None:
            self._me = self._api("GET", "/myself")["accountId"]
        return self._me

    def link(self, key: str) -> str:
        return f"{self.url}/browse/{key}"

    @staticmethod
    def _adf(text: str) -> dict:
        return {"type": "doc", "version": 1, "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": line}] if line else []}
            for line in text.split("\n")]}

    @staticmethod
    def _adf_text(node: Any) -> str:
        if not node:
            return ""
        if isinstance(node, dict):
            if node.get("type") == "text":
                return node.get("text", "")
            sep = "\n" if node.get("type") in ("paragraph", "heading", "listItem") else ""
            return "".join(Jira._adf_text(c) for c in node.get("content", [])) + sep
        return ""

    def projects(self, query: str = "") -> list[dict]:
        out = self._api("GET", "/project/search?" + urllib.parse.urlencode({"query": query, "maxResults": 100}))
        return [{"id": p["key"], "name": p["name"]} for p in out.get("values", [])]

    def statuses(self, project_id: str) -> list[str]:
        out = self._api("GET", f"/project/{urllib.parse.quote(project_id)}/statuses")
        return sorted({s["name"] for t in out for s in t.get("statuses", [])})

    def tickets(self, project_id: str, status: str | None, mine: bool, text: str | None, limit: int) -> list[dict]:
        def q(v: str) -> str:
            return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
        jql = [f"project = {q(project_id)}"]
        if status:
            jql.append(f"status = {q(status)}")
        if mine:
            jql.append("assignee = currentUser()")
        if text:
            jql.append(f"text ~ {q(text)}")
        out = self._api("POST", "/search/jql", {"jql": " AND ".join(jql) + " ORDER BY updated DESC",
                                                "maxResults": limit, "fields": ["summary", "status", "timespent"]})
        return [{"id": i["key"], "title": i["fields"]["summary"], "status": i["fields"]["status"]["name"],
                 "hours_logged": round((i["fields"].get("timespent") or 0) / 3600, 2), "url": self.link(i["key"])}
                for i in out.get("issues", [])]

    def ticket(self, ticket_id: str) -> dict:
        i = self._api("GET", f"/issue/{urllib.parse.quote(ticket_id)}?fields=summary,status,description,project,labels,timespent")
        f = i["fields"]
        return {"id": i["key"], "title": f["summary"], "status": f["status"]["name"], "project": f["project"]["name"],
                "tags": f.get("labels", []), "hours_logged": round((f.get("timespent") or 0) / 3600, 2),
                "description": self._adf_text(f.get("description")).strip(), "url": self.link(i["key"])}

    def move(self, ticket_id: str, status: str) -> dict:
        key = urllib.parse.quote(ticket_id)
        transitions = self._api("GET", f"/issue/{key}/transitions")["transitions"]
        match = [t for t in transitions if status.lower() in (t["name"].lower(), t["to"]["name"].lower())] or \
                [t for t in transitions if status.lower() in t["to"]["name"].lower()]
        if len(match) != 1:
            raise TrackerError(f"Cannot move to '{status}' from here. Options: {[t['to']['name'] for t in transitions]}")
        self._api("POST", f"/issue/{key}/transitions", {"transition": {"id": match[0]["id"]}})
        return {"id": ticket_id, "status": match[0]["to"]["name"], "url": self.link(ticket_id)}

    def set_state(self, ticket_id: str, state: str) -> dict:
        raise TrackerError("Jira has no separate ticket state: use move_ticket to change its status.")

    def log_time(self, ticket_id: str, hours: float, day: date, note: str) -> dict:
        started = f"{day.isoformat()}T09:00:00.000{time.strftime('%z')}"
        out = self._api("POST", f"/issue/{urllib.parse.quote(ticket_id)}/worklog", {
            "timeSpentSeconds": int(round(hours * 3600)), "started": started, "comment": self._adf(note)})
        return {"id": ticket_id, "worklog": out.get("id"), "hours": hours, "date": day.isoformat(), "url": self.link(ticket_id)}

    def comment(self, ticket_id: str, text: str) -> dict:
        self._api("POST", f"/issue/{urllib.parse.quote(ticket_id)}/comment", {"body": self._adf(text)})
        return {"id": ticket_id, "commented": True, "url": self.link(ticket_id)}

    def timesheets(self, date_from: date, date_to: date) -> list[dict]:
        jql = f'worklogAuthor = currentUser() AND worklogDate >= "{date_from}" AND worklogDate <= "{date_to}"'
        issues = self._api("POST", "/search/jql", {"jql": jql, "maxResults": 100, "fields": ["summary", "project"]})
        rows = []
        for issue in issues.get("issues", []):
            logs = self._api("GET", f"/issue/{issue['key']}/worklog?maxResults=1000").get("worklogs", [])
            for w in logs:
                day = w["started"][:10]
                if w["author"]["accountId"] == self.me and str(date_from) <= day <= str(date_to):
                    rows.append({"date": day, "project": issue["fields"]["project"]["name"],
                                 "ticket": issue["fields"]["summary"], "ticket_id": issue["key"],
                                 "hours": round(w["timeSpentSeconds"] / 3600, 2),
                                 "note": self._adf_text(w.get("comment")).strip()})
        return sorted(rows, key=lambda r: r["date"], reverse=True)


def get(system: str) -> Odoo | Jira:
    if system == "odoo":
        return Odoo()
    if system == "jira":
        return Jira()
    raise TrackerError("system must be 'odoo' or 'jira'")


def configured() -> list[str]:
    systems = []
    if keychain.get("odoo_key"):
        systems.append("odoo")
    if keychain.get("jira_token"):
        systems.append("jira")
    return systems


def check() -> dict[str, str]:
    """One line per system: connected, not set up, or what went wrong."""
    out = {}
    for system in ("odoo", "jira"):
        if system not in configured():
            out[system] = "not set up"
            continue
        try:
            out[system] = f"connected, {len(get(system).projects())} projects visible"
        except TrackerError as exc:
            out[system] = str(exc)
    return out
