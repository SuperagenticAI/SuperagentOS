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

    def test_mcp_space_and_alias(self):
        self.invoke("space", "create", "api")
        self.invoke("memory", "put", "only-here", "--workspace", "api", data="needle")
        calls = []
        for selector in ({"space": "api"}, {"workspace": "api"}, {"space": ""}, {"space": "api", "workspace": "api"}):
            for tool, payload in (("exec", {"argv": ["pwd"]}), ("search", {"query": "needle"})):
                calls.append(dict(jsonrpc="2.0", id=len(calls), method="tools/call",
                                  params=dict(name="saos_" + tool, arguments={**payload, **selector})))
        request = "".join(json.dumps(q) + "\n" for q in calls)
        rows = [json.loads(line) for line in self.call("mcp", "serve", data=request).splitlines()]
        self.assertEqual(len(rows), 8)
        answers = [json.loads(r["result"]["content"][0]["text"])["result"] for r in rows[:4]]
        for i in (0, 2):
            self.assertEqual(answers[i]["stdout"].strip(), str(self.path / "api"))
            self.assertEqual(answers[i+1][0]["key"], "only-here")
        self.assertTrue(all(r["error"]["code"] == -32602 for r in rows[4:]))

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

                for length in (b"Content-Length: 2\r\nContent-Length: 2", b"Content-Length: 5"):
                    with socket.socket(socket.AF_UNIX) as broken:
                        broken.settimeout(10)
                        broken.connect(str(path))
                        broken.sendall(b"POST /v1/exec HTTP/1.0\r\n"+length+b"\r\n\r\n{}")
                        broken.shutdown(socket.SHUT_WR)
                        self.assertIn(b"400", broken.recv(1024).splitlines()[0])
                card = call("/.well-known/agent-card.json")
                self.assertEqual(card["name"], "SuperagentOS")
                self.assertEqual(call("/v1/exec", {"argv": ["echo", "ok"]})["result"]["stdout"], "ok\n")
                result = call("/a2a", {"jsonrpc": "2.0", "method": "message/send", "id": 1, "params": {
                    "message": {"role": "user", "parts": [{"kind": "data", "data": {
                        "operation": "exec", "arguments": {"argv": ["echo", "world"]}}}]}}})
                self.assertEqual(result["result"]["parts"][0]["data"]["result"]["stdout"], "world\n")
                self.invoke("space", "create", "proj")
                self.invoke("memory", "put", "local", "--space", "proj", data="scoped")
                self.assertEqual(call("/v1/search", {"query": "scoped"})["result"], [])
                for name in ("space", "workspace"):
                    params = {"query": "scoped", name: "proj"}
                    self.assertEqual(call("/v1/search", params)["result"][0]["key"], "local")
                    self.assertEqual(call("/v1/exec", {"argv": ["pwd"], name: "proj"})["result"]["stdout"].strip(),
                                     str(self.path / "proj"))
                    part = dict(kind="data", data=dict(operation="search", arguments=params))
                    req = dict(jsonrpc="2.0", id=2, method="message/send",
                               params=dict(message=dict(role="user", parts=[part])))
                    reply = call("/a2a", req)["result"]["parts"][0]["data"]
                    self.assertEqual(reply["result"][0]["key"], "local")
                unknown = call("/a2a", {"jsonrpc": "2.0", "method": "unknown", "id": 2})
                self.assertEqual(unknown["error"]["code"], -32601)
            finally:
                proc.terminate()

    def test_unicode_and_invalid_port(self):
        file = self.path/"utf8"
        file.write_text("a🌏b")
        offset, value = 0, ""
        while offset is not None:
            chunk = self.invoke("context","read",file,"--offset",str(offset),"--limit","2")
            value += chunk["data"]
            offset = chunk["next_offset"]
        self.assertEqual(value,"a🌏b")
        self.assertIn("port",self.invoke("request","model","--vsock-port",str(2**35),code=2)["error"])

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
