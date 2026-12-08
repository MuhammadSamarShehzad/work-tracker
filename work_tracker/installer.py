"""Adds the MCP server to every AI tool installed on this computer (macOS, Windows, Linux), or removes it."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "work-tracker"


def command() -> str:
    """Absolute path of this program, as the AI tools must start it (they don't see the terminal's PATH)."""
    found = os.environ.get("WT_LAUNCHER") or shutil.which("work-tracker") or sys.argv[0]
    path = os.path.abspath(found)
    if os.name == "nt" and not path.lower().endswith(".exe") and os.path.exists(path + ".exe"):
        path += ".exe"
    return path


def _app_data() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def _targets() -> list[tuple[str, Path, str, dict, Path]]:
    """(app, config file, key holding the servers, extra fields, path that exists only if the app is installed)"""
    home, data = Path.home(), _app_data()
    return [
        ("Cursor", home / ".cursor" / "mcp.json", "mcpServers", {}, home / ".cursor"),
        ("VS Code", data / "Code" / "User" / "mcp.json", "servers", {"type": "stdio"}, data / "Code" / "User"),
        ("Antigravity", home / ".gemini" / "antigravity" / "mcp_config.json", "mcpServers", {},
         home / ".gemini" / "antigravity"),
        ("Windsurf", home / ".codeium" / "windsurf" / "mcp_config.json", "mcpServers", {},
         home / ".codeium" / "windsurf"),
        ("Claude Desktop", data / "Claude" / "claude_desktop_config.json", "mcpServers", {}, data / "Claude"),
        ("Gemini CLI", home / ".gemini" / "settings.json", "mcpServers", {}, home / ".gemini" / "settings.json"),
    ]


def _edit(path: Path, key: str, entry: dict | None) -> str | None:
    """Set (or with entry=None remove) our server in one JSON config, keeping everything else. None if fine."""
    data: dict = {}
    if path.exists() and path.stat().st_size:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return f"could not read {path} (comments in it?): add the server by hand"
        shutil.copy(path, str(path) + ".bak")
    servers = data.setdefault(key, {})
    if entry is None:
        if servers.pop(NAME, None) is None:
            return "not there"
    else:
        servers[NAME] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return None


def _claude_code(add: bool) -> str | None:
    claude = shutil.which("claude")
    if claude:  # its own command is safest: it rewrites ~/.claude.json while running
        subprocess.run([claude, "mcp", "remove", "--scope", "user", NAME], capture_output=True)
        if not add:
            return "removed"
        result = subprocess.run([claude, "mcp", "add", "--scope", "user", NAME, "--", command(), "serve"],
                                capture_output=True, text=True)
        return "added" if result.returncode == 0 else f"failed: {result.stderr.strip()[:200]}"
    config = Path.home() / ".claude.json"
    if config.exists():
        entry = {"type": "stdio", "command": command(), "args": ["serve"], "env": {}} if add else None
        problem = _edit(config, "mcpServers", entry)
        return problem or ("added" if add else "removed")
    return None  # Claude Code is not installed


def register(add: bool = True) -> list[str]:
    """Returns one line per AI tool found, saying what happened."""
    lines = []
    claude = _claude_code(add)
    if claude:
        lines.append(f"Claude Code: {claude}")
    for app, path, key, extra, marker in _targets():
        if not marker.exists():
            continue
        entry = {"command": command(), "args": ["serve"], **extra} if add else None
        problem = _edit(path, key, entry)
        lines.append(f"{app}: {problem or ('added' if add else 'removed')}")
    return lines
