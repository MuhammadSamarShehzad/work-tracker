# work-tracker

One MCP server for Odoo and Jira tickets and timesheets. Once installed, every AI tool on your computer can use it:
Claude Code, Cursor, VS Code, Antigravity, Windsurf, Claude Desktop, Gemini CLI.
Ask in any project, old or new: *"log today's work on Odoo, 5 hours, and give me the ticket links"*.

Works on macOS (Intel and Apple Silicon), Windows and Linux.

## Install

1. Clone this repository (any folder is fine).
2. Open the folder in Claude Code, Cursor, Antigravity or any AI that can run commands, and say:
   **"Read this project and set it up for me."**
3. A page opens in your browser: enter your Odoo and/or Jira details there.
   - **Odoo API key:** in Odoo, go to Preferences > Account Security > New API key.
   - **Jira API token:** at id.atlassian.com, go to Security > API tokens.
4. Restart your AI tools.

### Setup steps (for the AI, or to run yourself in this folder)

Run the block for this computer's operating system, from the root of this repository. Python is not needed,
because `uv` brings its own. Do not run the `./work-tracker` script in this folder (it is for development).

**macOS / Linux:**

```sh
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
uv tool install --force --python 3.12 .
work-tracker install
```

**Windows (PowerShell):**

```powershell
$env:Path = "$HOME\.local\bin;$env:Path"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex" }
uv tool install --force --python 3.12 .
work-tracker install
```

`work-tracker install` connects the server to every AI tool it finds and opens the browser page for the
user's details. Never ask the user to paste keys or tokens into the chat. When it finishes, tell the user to
fill in that page and then restart their AI tools.

**Update later:** open this folder, run `git pull`, then `wt update` (from any folder). Then **fully quit and
reopen** your AI tools (Cmd+Q on Mac, not just closing the window): until then they keep running the old version.

*If you installed before `wt update` existed* (one time only): after `git pull`, run
`uv tool install --force --python 3.12 .` in this folder. From then on it is just `git pull` and `wt update`.

## Everyday commands

| Command | What it does |
|---|---|
| `wt` | Menu: connection status, enter details, connect AI tools |
| `wt setup` | Enter or update your Odoo / Jira details (browser page) |
| `wt status` | Check the connections |
| `wt update` | After `git pull`: install the new version (any folder) |
| `wt install` | Connect it again to your AI tools (after installing a new one) |
| `wt uninstall` then `uv tool uninstall work-tracker` | Remove it |

Inside an AI chat you can also say "connect my Odoo account": the AI opens the same setup page.

## How it works

- **Credentials** stay on your computer, in its password store: macOS Keychain, Windows Credential Manager, or
  the Linux keyring. A Linux machine without a keyring (a server, WSL) uses `~/.config/work-tracker/credentials.json`,
  which only you can read. Keys are never typed into an AI chat.
- **Project per folder:** found automatically from the folder name, and remembered in
  `~/.config/work-tracker/projects.json`.
- **Tools:** find_project, remember_project, list_projects, project_statuses, list_tickets, get_ticket,
  move_ticket, set_ticket_state, log_time, add_comment, my_timesheets, connect_accounts, connection_status.
- **AI tool configs:** `wt install` adds a `work-tracker` entry to each tool's MCP config and leaves your other
  servers alone (each file is backed up to `.bak` first). A VS Code `mcp.json` with comments in it is left unchanged.
  Add the server there by hand: command `work-tracker` (full path), args `["serve"]`.
