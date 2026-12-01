"""The counter page, served by the standard library: `python3 app.py <port>` listens on 127.0.0.1:<port> until it is stopped.

GET / answers 200 with the page src/page.py renders for the current count. The count lives in this process only, so a restart puts it back
to 0. Every roadmap feature changes src/page.py or this file; the walk (references/browser-walk.md of the skill) starts it with a free port."""

import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

import page  # noqa: E402

STATE = {"count": 0}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/":
            self.send_error(404)
            return
        body = page.render(STATE["count"]).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main(argv):
    if len(argv) != 2 or not argv[1].isdigit():
        sys.stderr.write("usage: python3 app.py <port>\n")
        return 2
    server = HTTPServer(("127.0.0.1", int(argv[1])), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
