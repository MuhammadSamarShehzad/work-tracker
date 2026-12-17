"""work-tracker (also `wt`): Odoo and Jira tickets and timesheets for every AI tool on this computer.

  work-tracker install      connect it to Claude Code, Cursor, VS Code, Antigravity, Windsurf, Claude Desktop
  work-tracker setup        enter your Odoo / Jira details (opens a page in your browser)
  work-tracker setup odoo   the same, typed in this terminal (also: setup jira)
  work-tracker status       check the connections
  work-tracker update       after `git pull`: install the new version (run it from any folder)
  work-tracker uninstall    disconnect it from those tools
  work-tracker serve        run the MCP server (what the AI tools start)

With no command: a menu in a terminal, the MCP server otherwise."""

import getpass
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from work_tracker import installer, keychain, setup_web, trackers


def setup_terminal(system: str) -> None:
    print(f"Setting up {system}. Press Enter to keep the current value.")
    for name, label, secret in keychain.FIELDS[system]:
        current = keychain.get(name)
        shown = "set" if secret and current else (current or "not set")
        value = (getpass.getpass if secret else input)(f"{label} [{shown}]: ").strip()
        if value:
            keychain.put(name, value)
    status()


def setup_browser() -> None:
    url, done = setup_web.start()
    opened = setup_web.open_url(url)
    if sys.stdin.isatty():
        print(f"{'Opened' if opened else 'Open'} this page to enter your Odoo / Jira details:\n  {url}\n"
              "Waiting for you to save it (Ctrl+C to stop)...")
    try:
        if done.wait(setup_web.TIMEOUT):
            done.wait(3)  # the result page is still being sent
            if sys.stdin.isatty():
                print("Saved.")
                status()
    except KeyboardInterrupt:
        print("\nStopped.")


def setup_in_background() -> None:
    """Start the setup page as its own process, so it outlives an AI's short-lived command."""
    cmd = [installer.command(), "setup"]
    if os.name == "nt":
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


def status() -> None:
    for system, message in trackers.check().items():
        print(f"{system}: {message}")


REPO_FILE = Path.home() / ".config" / "work-tracker" / "repo"


def _is_repo(path: Path) -> bool:
    try:
        return 'name = "work-tracker"' in (path / "pyproject.toml").read_text()
    except OSError:
        return False


def _remember_repo(path: Path) -> None:
    REPO_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPO_FILE.write_text(str(path))


def _uv() -> str | None:
    return shutil.which("uv") or next((str(p) for p in (Path.home() / ".local" / "bin" / "uv",
                                                         Path.home() / ".local" / "bin" / "uv.exe") if p.exists()), None)


def _find_repo(uv: str | None) -> Path | None:
    """The folder this was installed from: remembered at install, else read from uv's record of the install."""
    try:
        saved = Path(REPO_FILE.read_text().strip())
        if _is_repo(saved):
            return saved
    except OSError:
        pass
    if uv:
        try:
            tools = subprocess.run([uv, "tool", "dir"], capture_output=True, text=True).stdout.strip()
            receipt = (Path(tools) / "work-tracker" / "uv-receipt.toml").read_text()
            found = re.search(r'directory\s*=\s*"([^"]+)"', receipt)
            if found and _is_repo(Path(found.group(1))):
                return Path(found.group(1))
        except OSError:
            pass
    return None


def update() -> None:
    here = Path(__file__).resolve().parent.parent
    if _is_repo(here) and (here / ".git").exists():  # running straight from the repo: nothing to install
        print("This runs directly from the repository, so `git pull` already updated it.")
        print("Fully quit and reopen your AI tools (Cmd+Q on Mac), then you are on the new version.")
        return
    uv = _uv()
    repo = _find_repo(uv)
    if not uv or not repo:
        print("Cannot find the folder it was installed from. Open that folder, run `git pull`, then run the install "
              "steps from README.md once more: after that `wt update` works from any folder.")
        sys.exit(1)
    print(f"Installing the version in {repo} ...")
    install_cmd = [uv, "tool", "install", "--force", "--python", "3.12", str(repo)]
    if os.name == "nt":  # Windows cannot replace a program that is running: finish in a separate window
        subprocess.Popen(f'cmd /c ""{uv}" tool install --force --python 3.12 "{repo}" && "{installer.command()}" install"',
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
        print("The update finishes in a new window. When it says Done, fully quit and reopen your AI tools.")
        return
    if subprocess.run(install_cmd).returncode != 0:
        print("The install failed, see the message above.")
        sys.exit(1)
    subprocess.run([installer.command(), "install"])
    print("\nUpdated. Fully quit and reopen your AI tools (Cmd+Q on Mac, not just closing the window).")


def install() -> None:
    if _is_repo(Path.cwd()):
        _remember_repo(Path.cwd())  # lets `wt update` find this folder later
    print("Connecting work-tracker to your AI tools:")
    lines = installer.register(add=True)
    print("\n".join(f"  {line}" for line in lines) or "  No supported AI tools found on this computer.")
    if not trackers.configured():
        if sys.stdin.isatty():
            print()
            setup_browser()
        else:
            setup_in_background()
            print("\nA page opened in the browser: enter your Odoo and/or Jira details there.")
    else:
        status()
    print("\nDone. Restart your AI tools (or reload their window), then ask: \"log today's work on Odoo\".")


def menu() -> None:
    print("work-tracker (Odoo and Jira for your AI tools)\n")
    status()
    print("\n1) Enter Odoo / Jira details in the browser\n2) Set up Odoo here\n3) Set up Jira here"
          "\n4) Connect to my AI tools\n5) Exit")
    try:
        choice = input("\nChoose 1-5: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return
    actions = {"1": setup_browser, "2": lambda: setup_terminal("odoo"), "3": lambda: setup_terminal("jira"),
               "4": install}
    if choice in actions:
        actions[choice]()


def main() -> None:
    args = sys.argv[1:]
    try:
        if args == ["serve"] or (not args and not sys.stdin.isatty()):  # started by an AI tool
            from work_tracker.server import main as serve
            serve()
        elif not args:
            menu()
        elif args == ["install"]:
            install()
        elif args == ["uninstall"]:
            print("\n".join(installer.register(add=False)) or "Nothing to remove.")
        elif args == ["setup"]:
            setup_browser()
        elif args[0] == "setup" and len(args) == 2 and args[1] in keychain.FIELDS:
            setup_terminal(args[1])
        elif args == ["status"]:
            status()
        elif args == ["update"]:
            update()
        else:
            print(__doc__)
            sys.exit(2)
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled.")


if __name__ == "__main__":
    main()
