"""work-tracker (also `wt`): Odoo and Jira tickets and timesheets for every AI tool on this computer.

  work-tracker install      connect it to Claude Code, Cursor, VS Code, Antigravity, Windsurf, Claude Desktop
  work-tracker setup        enter your Odoo / Jira details (opens a page in your browser)
  work-tracker setup odoo   the same, typed in this terminal (also: setup jira)
  work-tracker status       check the connections
  work-tracker uninstall    disconnect it from those tools
  work-tracker serve        run the MCP server (what the AI tools start)

With no command: a menu in a terminal, the MCP server otherwise."""

import getpass
import os
import subprocess
import sys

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


def install() -> None:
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
        else:
            print(__doc__)
            sys.exit(2)
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled.")


if __name__ == "__main__":
    main()
