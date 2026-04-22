"""Minimal SSE web surface on 127.0.0.1:7777. stdlib only."""
from __future__ import annotations

import http.server
import json
import socketserver
import time
from pathlib import Path

from manus_watcher.daemon import DEFAULT_STATUS_FILE


PORT = 7777
STATUS_FILE = DEFAULT_STATUS_FILE

HTML = """<!doctype html>
<html><head><title>Claw Status</title>
<style>
  body{font:13px/1.4 'Cascadia Mono', monospace;background:#0b0b0b;color:#ddd;padding:20px;margin:0}
  h2{color:#7dd;margin:0 0 10px 0}
  .meta{color:#888;margin-bottom:12px}
  pre{white-space:pre-wrap;word-break:break-word;background:#171717;padding:14px;border-radius:6px;border:1px solid #252525;max-width:1200px}
  .green{color:#4ee07b}.yellow{color:#f5cc4e}.red{color:#f25c5c}.dim{color:#666}
</style></head>
<body>
<h2>Claw Status <span class="dim">(SSE, 1s refresh)</span></h2>
<div class="meta" id="meta">connecting...</div>
<pre id="x">loading...</pre>
<script>
const es = new EventSource('/stream');
es.onmessage = e => {
  try {
    const s = JSON.parse(e.data);
    document.getElementById('x').textContent = JSON.stringify(s, null, 2);
    const d = s.daemon || {};
    const age = d.last_poll_at ? Math.round((Date.now() - new Date(d.last_poll_at).getTime())/1000) : '?';
    const cls = age === '?' ? 'dim' : age < 60 ? 'green' : age < 300 ? 'yellow' : 'red';
    document.getElementById('meta').innerHTML =
      `<span class="${cls}">● last poll ${age}s ago</span> · polls=${d.poll_count || 0} · pid=${d.pid || '?'}`;
  } catch (err) {
    document.getElementById('x').textContent = 'parse error: ' + err;
  }
};
es.onerror = () => { document.getElementById('meta').innerHTML = '<span class="red">● stream error</span>'; };
</script></body></html>
"""


class ClawHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML.encode("utf-8"))
            return
        if self.path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            while True:
                try:
                    if STATUS_FILE.exists():
                        data = STATUS_FILE.read_text(encoding="utf-8")
                        # Validate and re-serialize compactly to guarantee one line
                        parsed = json.loads(data)
                        payload = json.dumps(parsed, default=str)
                        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                    else:
                        self.wfile.write(b"data: {\"daemon\":{},\"tasks\":{}}\n\n")
                    self.wfile.flush()
                    time.sleep(1)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
                except Exception:
                    # mid-write JSON glitch; skip this tick
                    try:
                        time.sleep(1)
                    except Exception:
                        return
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args, **kwargs):  # silence
        return


def serve(port: int = PORT) -> None:
    with socketserver.TCPServer(("127.0.0.1", port), ClawHandler) as server:
        print(f"Claw status web server on http://127.0.0.1:{port}")
        server.serve_forever()


def main() -> int:
    try:
        serve()
    except KeyboardInterrupt:
        print("bye")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
