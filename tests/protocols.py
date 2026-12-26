#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Local protocol fixtures, also run over SSH on the installed system."""

import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer


def stdio(protocol):
    def request(method):
        message = json.loads(sys.stdin.readline())
        if message["method"] != method or message["jsonrpc"] != "2.0":
            raise ValueError("unexpected request")
        return message

    def reply(req, **fields):
        print(json.dumps({"jsonrpc": "2.0", "id": req["id"], "result": fields}), flush=True)

    init = request("initialize")
    if protocol == "missing":
        reply(init, protocolVersion="2025-06-18")
    elif protocol == "null":
        reply(init, protocolVersion="2025-06-18", capabilities={"tools": None})
    elif protocol == "acp":
        if init["params"]["protocolVersion"] != 1:
            raise ValueError("wrong ACP version")
        reply(init, protocolVersion=1, agentCapabilities={}, authMethods=[])
    else:
        reply(init, protocolVersion="2025-11-25", capabilities={"tools": {}},
              serverInfo={"name": "probe", "version": "1"})
        request("notifications/initialized")
        reply(request("tools/list"), tools=[{"name": "check", "inputSchema": {"type": "object"}}])


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/.well-known/agent-card.json":
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"name":"local","supportedInterfaces":[{"url":"http://localhost/"}]}')


class Redirect(Handler):
    def do_GET(self):
        if self.path == "/elsewhere":
            return self.send_error(500)
        self.send_response(302)
        self.send_header("Location", "/elsewhere")
        self.end_headers()


class Protocols(unittest.TestCase):
    def probe(self, *args):
        return json.loads(subprocess.check_output(["saos-probe", *args], timeout=75))

    def test_mcp(self):
        result = self.probe("mcp", sys.executable, __file__, "fixture", "mcp")
        self.assertEqual(result["tools"][0]["name"], "check")

    def test_invalid_capabilities(self):
        for mode in ("missing", "null"):
            result = subprocess.run(["saos-probe", "mcp", sys.executable, __file__, "fixture", mode],
                                    capture_output=True, timeout=75)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"invalid MCP", result.stderr)

    def test_agent_card_redirect(self):
        with HTTPServer(("127.0.0.1", 0), Redirect) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                result = subprocess.run(["saos-probe", "a2a", f"http://127.0.0.1:{server.server_port}"],
                                        capture_output=True, timeout=75)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"redirected agent card refused", result.stderr)
            finally:
                server.shutdown()

    def test_separator(self):
        result = self.probe("mcp", "--", sys.executable, __file__, "fixture", "mcp")
        self.assertEqual(result["tools"][0]["name"], "check")

    def test_acp(self):
        result = self.probe("acp", sys.executable, __file__, "fixture", "acp")
        self.assertEqual(result["protocolVersion"], 1)

    def test_a2a(self):
        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                result = self.probe("a2a", f"http://127.0.0.1:{server.server_port}")
                self.assertEqual(result["name"], "local")
            finally:
                server.shutdown()


if __name__ == "__main__":
    if sys.argv[1:2] == ["fixture"]:
        stdio(sys.argv[2])
    else:
        unittest.main()
