"""Serve one version of the practice site on http://127.0.0.1:8001/

Usage (from the repo root):
    python practice_site/serve.py v1     # the original site
    python practice_site/serve.py v2     # the "modified" site (same address, changed page)

Stop with Ctrl+C, then start the other version to simulate a website update.
"""
import functools
import http.server
import socket
import sys
from pathlib import Path

PORT = 8001
version = sys.argv[1] if len(sys.argv) > 1 else "v1"
root = Path(__file__).resolve().parent / version
if not root.is_dir():
    sys.exit(f"Unknown version {version!r}. Use v1 or v2.")


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")  # always show the current version
        super().end_headers()

    def log_message(self, format, *args):
        pass


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True      # one thread per connection, so an idle browser connection cannot block the site
    # On Windows, "reuse address" lets a SECOND server bind the same port silently while the first one keeps
    # answering, so starting v2 while an old v1 still runs would show v1. Claim the port exclusively there instead.
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


handler = functools.partial(QuietHandler, directory=str(root))
try:
    httpd = Server(("127.0.0.1", PORT), handler)  # bound to this machine only
except OSError:
    sys.exit(f"Port {PORT} is already in use: another version of the practice site (or another program) is still "
             f"running. Stop it first (Ctrl+C in its terminal), then start {version} again.")
with httpd:
    print(f"Serving {version} at http://127.0.0.1:{PORT}/   (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")