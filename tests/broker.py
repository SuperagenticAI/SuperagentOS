# SPDX-License-Identifier: Apache-2.0
"""Real TLS fixture. Optional guest exercise through a restricted VM."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import signal
import ssl
import subprocess
import sys
import tempfile
from unittest.mock import patch
from threading import Thread
import unittest

sys.path.insert(0, str(Path("tools").resolve()))
import broker


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        auth = self.headers.get("Authorization")
        self.server.calls.append((self.path, auth))
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/mcp":
            req = json.loads(body)
            method = req["method"]
            if method != "initialize" and self.headers.get("Mcp-Session-Id") != "fixture":
                return self.send_error(403)
            if method == "notifications/initialized":
                self.send_response(202)
                self.end_headers()
                return
            self.send_response(200)
            if method == "initialize":
                self.send_header("Mcp-Session-Id","fixture")
                self.send_header("Content-Type","application/json")
                self.end_headers()
                self.wfile.write(b'{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-11-25"}}')
            else:
                self.send_header("Content-Type","text/event-stream")
                self.end_headers()
                self.wfile.write(b'data: {"jsonrpc":"2.0","id":2,\r\n  \r\n'
                                 b'data: "result":{"structuredContent":{"sum":3}}}\r\n\r\n')
            return
        if self.path in ("/events", "/leak"):
            self.server.stream = (json.loads(body), self.headers.get("anthropic-version"),
                                  self.headers.get("x-api-key"))
            self.send_response(200)
            self.send_header("Content-Type","text/event-stream; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"data: first\n\n")
            final = self.headers["x-api-key"].encode() if self.path == "/leak" else b"[DONE]"
            self.wfile.write(b"data: " + final + b"\n\n")
            return
        self.send_response(307 if self.path == "/redirect" else 200)
        self.send_header("Location", "/unauthorized")
        self.end_headers()
        self.wfile.write(auth.encode() if self.path == "/reflect" else b'{"ok":true}')


class Broker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ca, key = self.root / "ca.pem", self.root / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", key, "-out", self.ca], check=True, capture_output=True)
        self.server = HTTPServer(("127.0.0.1", 0), Endpoint)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.ca, key)
        self.server.socket = ctx.wrap_socket(self.server.socket, server_side=True)
        self.server.calls = []
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.token = secrets.token_hex(24)
        os.environ["TEST_ROUTE_TOKEN"] = self.token
        self.addCleanup(os.environ.pop, "TEST_ROUTE_TOKEN")
        self.routes = {name: dict(url=f"https://127.0.0.1:{self.server.server_port}/{name}",
                                  credential="TEST_ROUTE_TOKEN", requests=1)
                       for name in ("model", "redirect", "reflect")}
        self.audit = self.root / "host.jsonl"

    def test_https_mcp(self):
        import mcp_proxy
        import broker as transport
        routes = {"demo":dict(url=f"https://127.0.0.1:{self.server.server_port}/mcp",
                             credential="TEST_ROUTE_TOKEN", requests=2, tools={"sum":"read"})}
        with self.audit.open("a") as log:
            proxy = mcp_proxy.Proxy(routes,log,self.ca)
            with transport.vm.wall_timeout(10), patch.dict(os.environ, TEST_ROUTE_TOKEN="changed"):
                code, data = proxy.call("demo", b'{"op":"call","name":"sum","arguments":{"a":3}}')
                remaining = signal.getitimer(signal.ITIMER_REAL)[0]
                self.assertTrue(0 < remaining <= 10)
            self.assertEqual(code,200)
            self.assertEqual(json.loads(data)["structuredContent"], {"sum":3})
        self.assertNotIn(self.token,self.audit.read_text())
        self.assertEqual(self.server.calls,[("/mcp","Bearer "+self.token)]*3)

    def test_mcp_framing(self):
        from email.message import Message
        from unittest.mock import Mock
        import mcp_proxy
        cfg = dict(url="https://example.org/mcp", timeout=2)
        with self.audit.open("a") as log, self.assertRaises(ValueError):
            mcp_proxy.Proxy({"demo":dict(cfg, url=cfg["url"]+"\\bad", requests=1)}, log)
        with patch.object(broker.http.client,"HTTPSConnection") as conn:
            for headers in ([("Content-Type","text/plain")], [("Content-Encoding","gzip")],
                            [("Content-Length","-1")], [("Content-Length","10")]*2,
                            [("Transfer-Encoding","gzip")],
                            [("Transfer-Encoding","chunked"), ("Content-Length","10")]):
                reply = Mock(status=200, headers=Message(), length=0)
                for key,value in headers:
                    reply.headers[key] = value
                if "Content-Type" not in reply.headers:
                    reply.headers["Content-Type"] = "application/json"
                reply.getheader.side_effect = reply.headers.get
                reply.read.return_value = b'{"jsonrpc":"2.0","id":1,"result":{}}'
                conn.return_value.getresponse.return_value = reply
                with self.subTest(headers=headers), self.assertRaises(ValueError):
                    mcp_proxy.Session(cfg, None, {}).rpc("initialize")

    def test_policy(self):
        with self.audit.open("w") as log:
            policy = broker.Policy(self.routes, log, self.ca)
            for dest, status in [("unknown", 403), ("model", 200), ("model", 429),
                                 ("redirect", 502), ("reflect", 502)]:
                code, reply = policy.call(dest, b'{"input":"test-canary"}')
                self.assertEqual(code, status)
                self.assertNotIn(self.token.encode(), reply)
            self.routes["model"]["url"] = "http://example.invalid/"
            with self.assertRaises(ValueError):
                broker.Policy(self.routes, log)
        self.assertNotIn("test-canary", self.audit.read_text())
        self.assertNotIn(self.token, self.audit.read_text())
        self.assertEqual(self.server.calls, [("/"+r, "Bearer "+self.token) for r in self.routes])

    def test_stream(self):
        routes = {name: dict(self.routes["model"], stream=True, auth="x-api-key",
                             fields=["messages"], anthropic_version="2023-06-01",
                             url=f"https://127.0.0.1:{self.server.server_port}/{name}")
                  for name in ("events", "leak")}
        routes["model"] = self.routes["model"]
        path = self.root/"stream.sock"
        with self.audit.open("a") as log, broker.Server(str(path),broker.Handler) as server:
            server.cid = None
            server.timeout = 8
            server.policy = broker.Policy(routes,log,self.ca)
            for route, code in (("events",0), ("leak",2), ("model",2)):
                with subprocess.Popen(["rootfs/usr/local/bin/saos","request",route,"--stream",
                                       "--socket",path],stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE) as proc:
                    proc.stdin.write(b'{"messages":[]}')
                    proc.stdin.close()
                    proc.stdin = None
                    server.handle_request()
                    out, err = proc.communicate(timeout=5)
                    self.assertEqual(proc.returncode,code,(out,err))
                    self.assertNotIn(self.token.encode(),out+err)
                    if route=="events":
                        self.assertEqual(out,b"data: first\n\ndata: [DONE]\n\n")
                    elif route=="leak":
                        self.assertEqual(out,b"data: first\n\n")
            self.assertEqual(self.server.stream,({"stream":True,"messages":[]},"2023-06-01",self.token))
            self.assertEqual(len(self.server.calls),2)
        self.assertNotIn(self.token,self.audit.read_text())

    def test_framing(self):
        import io
        from email.message import Message
        from unittest.mock import Mock
        route = dict(self.routes["model"],requests=10,stream=True,stream_timeout=120)
        with self.audit.open("a") as log, patch.object(broker.http.client,"HTTPSConnection") as conn:
            for invalid in (dict(fields=["stream"]),dict(stream_timeout=0)):
                with self.assertRaises(ValueError):
                    broker.Policy({"model":dict(route,**invalid)},log,self.ca)
            policy = broker.Policy({"model":route},log,self.ca)
            for sep in (b"\n",b"\n\n"):
                parts = [self.token[:20].encode(), self.token[20:].encode()]
                reply = Mock(status=200,length=None,headers=Message())
                reply.headers["Content-Type"]="text/event-stream"
                reply.getheader.return_value="Identity"
                reply.readline=io.BytesIO(b"data: "+parts[0]+sep+b"data: "+parts[1]+b"\n\n").readline
                conn.return_value.getresponse.return_value=reply
                received=[]
                self.assertEqual(policy.call("model",b"{}",received.append)[0],502)
                self.assertNotIn(parts[1],b"".join(received))
                self.assertEqual(conn.call_args.kwargs["timeout"],120)
            reply.read.return_value=b"x"
            reply.length=1
            self.assertEqual(policy.call("model",b"{}")[0],502)
            reply.length=0
            reply.headers["Transfer-Encoding"]="chunked"
            reply.headers["Transfer-Encoding"]="chunked"
            self.assertEqual(policy.call("model",b"{}")[0],502)

    def test_limits(self):
        route = self.routes["model"]
        config = {
            "fixed": dict(route, requests=3, fields=["input"], pin={"model":"small", "max_tokens":12},
                          token_budget=20, auth="x-api-key", method="PUT"),
            "slow": dict(route, requests=4, per_minute=1),
            "cost": dict(route, requests=4, units_per_request=3, budget_units=5),
            "read": dict(route, requests=2, method="GET"),
        }
        with self.audit.open("a") as log, patch.object(broker.http.client, "HTTPSConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.read.return_value = b"ok"
            response.status = 200
            response.headers.get_all.return_value = []
            response.getheader.return_value = "Identity"
            response.length = 0
            def call(route, body=b"{}"):
                return broker.Policy(config, log, self.ca).call(route, body)[0]
            for payload in (b'{"input":{"x":2,"x":3}}', b'{"model":"other"}',
                            b'{"input":NaN}', b'{"input":1e999}', b'{"extra":""}'):
                self.assertEqual(call("fixed", payload), 400)
            connect.assert_not_called()
            self.assertEqual(call("fixed", b'{ "input": "test" }'), 200)
            request = connect.return_value.request.call_args
            self.assertEqual(request.args, ("PUT", "/model"))
            self.assertEqual(request.kwargs["headers"]["x-api-key"], self.token)
            self.assertEqual(request.kwargs["body"], b'{"input":"test","max_tokens":12,"model":"small"}')
            self.assertEqual(call("fixed"), 429)
            for route in ("cost", "slow"):
                self.assertEqual(call(route), 200)
                self.assertEqual(call(route), 429)
            self.assertEqual(call("read", b'{"body":"no"}'), 400)
            self.assertEqual(call("read"), 200)
            self.assertIsNone(connect.return_value.request.call_args.kwargs["body"])
            self.assertEqual(connect.return_value.request.call_args.args[0], "GET")
        self.assertIn("rate-limited", self.audit.read_text())
        self.assertNotIn(self.token, self.audit.read_text())

    @unittest.skipUnless(os.getenv("SAOS_TEST_INSTANCE"), "requires a disposable VM")
    def test_tunnel(self):
        name = os.environ["SAOS_TEST_INSTANCE"]
        policy = self.root / "policy.json"
        self.routes["events"] = dict(self.routes["model"], stream=True, auth="x-api-key",
                                     url=f"https://127.0.0.1:{self.server.server_port}/events")
        policy.write_text(json.dumps(self.routes))
        instance = Path(os.environ["SAOS_VM_HOME"]) / name
        with subprocess.Popen([sys.executable, "-I", "tools/broker.py", "--policy", policy,
                               "--instance", instance, "--ca", self.ca, "--audit", self.audit],
                              stdout=subprocess.PIPE) as proc:
            try:
                path = json.loads(proc.stdout.readline())["socket"]
                env = dict(os.environ)
                del env["TEST_ROUTE_TOKEN"]
                result = subprocess.run(["tools/saos-vm", "ssh", name, "bash", "-se", "--",
                                         path, str(self.server.server_port)], env=env, text=True,
                                        input="""
test -z "$TEST_ROUTE_TOKEN"
test "$(sudo -n sshd -T | grep ^permitlisten)" = "permitlisten none"
if curl -kfsS --connect-timeout 3 --max-time 6 -d '{}' "https://10.0.2.2:$2/model"; then exit 1; fi
events=$(printf '{}' | saos request events --stream --socket "$1")
test "$events" = "data: first

data: [DONE]"
printf '{}' | saos request model --socket "$1"
test "$(curl -s --unix-socket "$1" -o /dev/null -w '%{http_code}' -d '{}' http://localhost/v1/other)" = 403
test "$(curl -s --unix-socket "$1" -o /dev/null -w '%{http_code}' http://localhost/v1/model)" = 501
test "$(curl -s --unix-socket "$1" -o /dev/null -w '%{http_code}' -H 'Transfer-Encoding: chunked' -d '{}' http://localhost/v1/model)" = 400
""", stdout=subprocess.PIPE, timeout=90, check=True)
                self.assertEqual(self.server.stream, ({"stream":True},None,self.token))
                print("PASS streamed SSE over restricted VM SSH tunnel")
                self.assertEqual(json.loads(result.stdout), {"ok": True})
                self.assertEqual(self.server.calls, [("/events", None), ("/model", "Bearer " + self.token)])
                self.assertNotIn(self.token, self.audit.read_text())
                for event in ("http-400", "http-501"):
                    self.assertIn(event, self.audit.read_text())
            finally:
                proc.terminate()


if __name__ == "__main__":
    unittest.main()
