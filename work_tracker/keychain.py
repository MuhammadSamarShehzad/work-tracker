"""Credentials live in the computer's own secret store, never in chats:
macOS Keychain, Windows Credential Manager, or the Linux Secret Service (GNOME Keyring / KWallet).
Linux machines without one (servers, WSL) fall back to a file only the user can read."""

import json
import os
import subprocess
import sys
from pathlib import Path

SERVICE = "work-tracker"
FALLBACK = Path.home() / ".config" / "work-tracker" / "credentials.json"

# What we store, with the labels people see when setting up. (name, label, secret)
FIELDS = {
    "odoo": [("odoo_url", "Odoo URL (e.g. https://yourcompany.odoo.com)", False),
             ("odoo_db", "Odoo database name", False),
             ("odoo_login", "Odoo login email", False),
             ("odoo_key", "Odoo API key (Preferences > Account Security > New API key)", True)],
    "jira": [("jira_url", "Jira URL (e.g. https://yourcompany.atlassian.net)", False),
             ("jira_email", "Jira account email", False),
             ("jira_token", "Jira API token (id.atlassian.com > Security > API tokens)", True)],
}


if sys.platform == "darwin":
    # The `security` tool rather than the keyring package: items it creates open without a Keychain
    # "allow access" prompt every time Python is updated.
    def get(name: str) -> str | None:
        result = subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-a", name, "-w"],
                                capture_output=True, text=True)
        return result.stdout.strip() or None if result.returncode == 0 else None

    def put(name: str, value: str) -> None:
        # -U updates an existing item; the value goes only to the local `security` tool.
        subprocess.run(["security", "add-generic-password", "-U", "-s", SERVICE, "-a", name, "-w", value],
                       check=True, capture_output=True)

    def delete(name: str) -> None:
        subprocess.run(["security", "delete-generic-password", "-s", SERVICE, "-a", name], capture_output=True)

else:
    import keyring

    def _file() -> dict[str, str]:
        try:
            return json.loads(FALLBACK.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _write_file(data: dict[str, str]) -> None:
        FALLBACK.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(FALLBACK, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)

    def get(name: str) -> str | None:
        try:
            value = keyring.get_password(SERVICE, name)
        except Exception:  # no secret store on this machine
            value = None
        return value or _file().get(name)

    def put(name: str, value: str) -> None:
        try:
            keyring.set_password(SERVICE, name, value)
        except Exception:
            data = _file()
            data[name] = value
            _write_file(data)

    def delete(name: str) -> None:
        try:
            keyring.delete_password(SERVICE, name)
        except Exception:
            pass
        data = _file()
        if data.pop(name, None) is not None:
            _write_file(data)
