# SPDX-License-Identifier: Apache-2.0
"""Real TLS fixture. Optional guest exercise through a restricted VM."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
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
        self.rfile.read(int(self.headers["Content-Length"]))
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

    @unittest.skipUnless(os.getenv("SAOS_TEST_INSTANCE"), "requires a disposable VM")
    def test_tunnel(self):
        name = os.environ["SAOS_TEST_INSTANCE"]
        policy = self.root / "policy.json"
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
printf '{}' | saos request model --socket "$1"
test "$(curl -s --unix-socket "$1" -o /dev/null -w '%{http_code}' -d '{}' http://localhost/v1/other)" = 403
""", stdout=subprocess.PIPE, timeout=90, check=True)
                self.assertEqual(json.loads(result.stdout), {"ok": True})
                self.assertEqual(self.server.calls, [("/model", "Bearer " + self.token)])
                self.assertNotIn(self.token, self.audit.read_text())
            finally:
                proc.terminate()


if __name__ == "__main__":
    unittest.main()
