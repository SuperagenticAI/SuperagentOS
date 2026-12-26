# SPDX-License-Identifier: Apache-2.0
"""Drive the real stdio and private Unix-socket interfaces."""

import http.client
import json
import socket
import subprocess
import unittest

from primitives import Case, CLI


class API(Case):
    def test_mcp(self):
        calls = [
            dict(id=1, method="initialize", params={"protocolVersion": "2025-06-18"}),
            dict(method="notifications/initialized"),
            dict(id=2, method="tools/list"),
            dict(id=3, method="tools/call", params={"name": "saos_exec",
                                                    "arguments": {"argv": ["echo", "a;b"]}}),
            dict(id=4, method="tools/call", params={"name": "saos_exec",
                                                    "arguments": {"argv": "echo nope"}}),
        ]
        request = "".join(json.dumps(dict(jsonrpc="2.0", **q)) + "\n" for q in calls)
        items = [json.loads(line) for line in self.call("mcp", "serve", data=request).splitlines()]
        self.assertEqual(len(items), 4)
        self.assertEqual(len(items[1]["result"]["tools"]), 4)
        answer = json.loads(items[2]["result"]["content"][0]["text"])
        self.assertEqual(answer["result"]["stdout"], "a;b\n")
        self.assertIn("error", items[-1])

    def test_api(self):
        path = self.path / "socket"
        with subprocess.Popen([CLI, "api", "serve", "--socket", path], cwd=self.path,
                              env=self.env, stdout=subprocess.PIPE) as proc:
            try:
                self.assertEqual(json.loads(proc.stdout.readline())["socket"], str(path))

                def call(url, data=None):
                    conn = http.client.HTTPConnection("localhost")
                    conn.sock = socket.socket(socket.AF_UNIX)
                    conn.sock.settimeout(15)
                    conn.sock.connect(str(path))
                    try:
                        conn.request("POST" if data else "GET", url, json.dumps(data) if data else None)
                        return json.loads(conn.getresponse().read())
                    finally:
                        conn.close()

                card = call("/.well-known/agent-card.json")
                self.assertEqual(card["name"], "SuperagentOS")
                self.assertEqual(call("/v1/exec", {"argv": ["echo", "ok"]})["result"]["stdout"], "ok\n")
                result = call("/a2a", {"jsonrpc": "2.0", "method": "message/send", "id": 1, "params": {
                    "message": {"role": "user", "parts": [{"kind": "data", "data": {
                        "operation": "exec", "arguments": {"argv": ["echo", "world"]}}}]}}})
                self.assertEqual(result["result"]["parts"][0]["data"]["result"]["stdout"], "world\n")
                unknown = call("/a2a", {"jsonrpc": "2.0", "method": "unknown", "id": 2})
                self.assertEqual(unknown["error"]["code"], -32601)
            finally:
                proc.terminate()

    def test_context(self):
        file = self.path / "large"
        with file.open("wb") as data:
            data.seek(2**31)
            data.write(b"abcdef")
        result = self.invoke("context", "read", file, "--offset", str(2**31), "--limit", "3")
        self.assertEqual((result["data"], result["next_offset"]), ("abc", 2**31+3))
        self.assertEqual(self.invoke("context", "read", file, "--offset", str(2**31+3),
                                     "--base64")["data"], "ZGVm")
        self.invoke("context", "read", file, "--limit", "100000000", code=2)


if __name__ == "__main__":
    unittest.main()
