"""A small page served on this computer only (127.0.0.1) where people enter their Odoo / Jira details.

The same on every OS, whether a person or an AI starts it, and keys never pass through a chat."""

import html
import os
import secrets
import subprocess
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from work_tracker import keychain, trackers

TIMEOUT = 15 * 60  # the page stops working after 15 minutes

STYLE = """body{font:15px system-ui,sans-serif;max-width:560px;margin:40px auto;padding:0 16px;color:#222}
fieldset{border:1px solid #ddd;border-radius:8px;margin:0 0 20px;padding:12px 16px}
legend{font-weight:600}label{display:block;margin:10px 0 4px;font-size:13px;color:#555}
input{width:100%;box-sizing:border-box;padding:8px;border:1px solid #ccc;border-radius:6px;font:inherit}
button{padding:10px 18px;border:0;border-radius:6px;background:#2b59c3;color:#fff;font:inherit;cursor:pointer}
p.note{color:#666;font-size:13px}li{margin:6px 0}"""


def open_url(url: str) -> bool:
    """Open a link in the default browser without writing to stdout (the MCP server's channel)."""
    try:
        if sys.platform == "darwin":
            cmd = ["open", url]
        elif os.name == "nt":
            os.startfile(url)  # type: ignore[attr-defined]
            return True
        else:
            cmd = ["xdg-open", url]
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    except OSError:
        return False


def _form() -> str:
    parts = []
    for system, fields in keychain.FIELDS.items():
        rows = []
        for name, label, secret in fields:
            current = keychain.get(name)
            if secret:
                attrs = f'type="password" placeholder="{"saved: leave empty to keep" if current else ""}"'
            else:
                attrs = f'type="text" value="{html.escape(current or "")}"'
            rows.append(f'<label for="{name}">{html.escape(label)}</label><input id="{name}" name="{name}" {attrs}>')
        parts.append(f"<fieldset><legend>{system.capitalize()}</legend>{''.join(rows)}</fieldset>")
    return ("<h1>work-tracker setup</h1><p class=note>Fill in Odoo, Jira or both. Saved only on this computer, "
            "in its password store.</p><form method=post>" + "".join(parts) + "<button>Save and test</button></form>")


def _result(status: dict[str, str]) -> str:
    items = "".join(f"<li><b>{s.capitalize()}</b>: {html.escape(msg)}</li>" for s, msg in status.items())
    return (f"<h1>Saved</h1><ul>{items}</ul><p>You can close this tab. Restart your AI tools if they were open "
            "before you installed work-tracker.</p>")


def start() -> tuple[str, threading.Event]:
    """Serve the page in the background. Returns its link and an event set once details are saved."""
    token = secrets.token_urlsafe(16)
    done = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def _ok(self) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0]
            if self.path != f"/{token}" or host not in ("127.0.0.1", "localhost"):
                self.send_error(404)
                return False
            return True

        def _page(self, body: str) -> None:
            data = (f"<!doctype html><meta charset=utf-8><title>work-tracker setup</title>"
                    f"<style>{STYLE}</style>{body}").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self._ok():
                self._page(_form())

        def do_POST(self) -> None:
            if not self._ok():
                return
            size = int(self.headers.get("Content-Length") or 0)
            form = urllib.parse.parse_qs(self.rfile.read(min(size, 100_000)).decode())
            for fields in keychain.FIELDS.values():
                for name, _, _ in fields:
                    value = (form.get(name) or [""])[0].strip()
                    if value:
                        keychain.put(name, value)
            self._page(_result(trackers.check()))
            done.set()

        def log_message(self, *args: object) -> None:  # keep stdout and stderr quiet
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def stop_later() -> None:
        done.wait(TIMEOUT)
        threading.Timer(5, httpd.shutdown).start()  # let the result page finish loading
    threading.Thread(target=stop_later, daemon=True).start()
    return f"http://127.0.0.1:{httpd.server_address[1]}/{token}", done
