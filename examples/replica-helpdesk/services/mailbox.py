"""A mailbox that delivers nothing and keeps what it was sent, for a probe to read."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MESSAGES = []


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/messages":
            return self.reply(200, MESSAGES)
        self.reply(404, {})

    def do_POST(self):
        MESSAGES.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.reply(200, {})

    def log_message(self, *args):
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
