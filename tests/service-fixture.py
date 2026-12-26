#!/usr/bin/python3
# SPDX-License-Identifier: Apache-2.0
"""Small public artifact, with durable storage across process and VM restarts."""

from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path


store = Path("value")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write((store.read_bytes() if store.is_file() else b"{}")
                         if self.path == "/value" else b"ready")

    def do_POST(self):
        store.write_bytes(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(201)
        self.end_headers()
        self.wfile.write(b"saved")


HTTPServer(("127.0.0.1", 8080), Handler).serve_forever()
