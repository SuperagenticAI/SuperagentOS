#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a real CLI against deterministic loopback Responses API events."""

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import tempfile
from threading import Thread


class Responses(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/v1/responses":
            self.send_error(404)
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "SAOS_PROBE" not in json.dumps(request["input"]):
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        item = {"type": "message", "id": "msg_test", "role": "assistant",
                "status": "completed", "content": [{"type": "output_text",
                "text": "agent-online", "annotations": []}]}
        response = {"id": "resp_test", "status": "completed", "output": [item]}
        for event in [{"type": "response.created", "response": {"id": "resp_test"}},
                      {"type": "response.output_item.done", "output_index": 0, "item": item},
                      {"type": "response.completed", "response": response}]:
            data = f'event: {event["type"]}\ndata: {json.dumps(event)}\n\n'
            self.wfile.write(data.encode())
        self.server.seen = True


def main():
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp, HTTPServer(("127.0.0.1", 0), Responses) as server:
        server.seen = False
        Thread(target=server.serve_forever, daemon=True).start()
        env = {"PATH": os.environ["PATH"], "HOME": tmp, "CODEX_HOME": tmp,
               "NO_PROXY": "127.0.0.1", "LANG": "C.UTF-8"}
        url = f"http://127.0.0.1:{server.server_port}/v1"
        Path(tmp, "config.toml").write_text(f'''
model = "gpt-5.4"
model_provider = "fixture"
approval_policy = "never"
[model_providers.fixture]
name = "fixture"
base_url = "{url}"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
''')
        subprocess.run(["codex", "exec", "--skip-git-repo-check", "--ephemeral",
                        "--sandbox", "read-only", "--web-search", "disabled",
                        "-o", "answer", "SAOS_PROBE: report agent status"],
                       env=env, cwd=tmp, check=True, stdin=subprocess.DEVNULL, timeout=150)
        if not server.seen or Path(tmp, "answer").read_text().strip() != "agent-online":
            raise RuntimeError("unexpected Codex response")
        server.shutdown()
        print("PASS: Codex completed a local model turn")


if __name__ == "__main__":
    main()
