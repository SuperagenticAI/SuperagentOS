#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Opt-in host broker. Fixed HTTPS operations, private SSH stream or Linux VSOCK."""

import argparse
import contextlib
import http.client
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import signal
import socket
import socketserver
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vm

MAX_INPUT = 1024 * 1024
MAX_OUTPUT = 4 * MAX_INPUT
ROUTE = re.compile("[a-z][a-z0-9_-]{0,47}")


def validate_framing(upstream):
    headers_in = upstream.headers
    transfers = headers_in.get_all("Transfer-Encoding", [])
    lengths = headers_in.get_all("Content-Length", [])
    if (len(lengths) > 1 or (lengths and not re.fullmatch("[0-9]{1,10}", lengths[0]))
            or (transfers and (lengths or [t.lower() for t in transfers] != ["chunked"]))
            or upstream.getheader("Content-Encoding", "identity").lower() != "identity"):
        raise ValueError("invalid provider framing")


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate JSON field")
    return fields


def encoded(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, ensure_ascii=False,
                      separators=(",", ":")).encode()


def parse(data):
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(obj, dict):
        raise ValueError("expected JSON object")
    encoded(obj)  # Refuse non-finite numbers even in nested inputs.
    return obj


class Policy:
    def __init__(self, config, log, ca=None):
        self.log = log
        self.routes = {}
        self.ledger = Path(str(log.name) + ".sqlite3")
        self.context = ssl.create_default_context(cafile=ca)
        self.secrets = []
        self.session = uuid.uuid4().hex
        for name, route in config.items():
            required = {"url", "credential", "requests"}
            optional = {"stream_timeout", "stream", "anthropic_version", "method", "auth", "fields", "pin", "per_minute", "token_budget",
                        "budget_units", "units_per_request"}
            if (not ROUTE.fullmatch(name) or not isinstance(route, dict) or
                    not required <= route.keys() <= required | optional):
                raise ValueError("invalid broker route")
            url = urlsplit(route["url"])
            if (url.scheme != "https" or not url.hostname or url.username is not None
                    or url.port == 0 or url.fragment or url.query or not url.path.startswith("/")
                    or url.path.startswith("//") or "\\" in url.path):
                raise ValueError("expected a fixed HTTPS URL without credentials or query")
            count = route["requests"]
            token = os.environ[route["credential"]]
            if type(count) is not int or not 1 <= count <= 100000 or not re.fullmatch(r"[!-~]{8,8192}", token):
                raise ValueError("invalid token or request allowance")
            method = route.get("method", "POST")
            auth = route.get("auth", "bearer")
            streaming = route.get("stream", False)
            deadline = route.get("stream_timeout", 300)
            if type(deadline) is not int or not 1 <= deadline <= 900:
                raise ValueError("expected stream_timeout in 1..900 seconds")
            version = route.get("anthropic_version")
            if (type(streaming) is not bool or streaming and method != "POST"
                    or version is not None and (auth != "x-api-key" or not isinstance(version, str)
                    or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", version))):
                raise ValueError("invalid streaming or version policy")
            fields, pin = route.get("fields"), route.get("pin", {})
            if (method not in ("GET", "POST", "PUT") or auth not in ("bearer", "x-api-key")
                    or not isinstance(pin, dict) or "stream" in pin or method == "GET" and (fields or pin)
                    or fields is not None and (not isinstance(fields, list) or
                       not all(isinstance(k, str) and k for k in fields) or
                       "stream" in fields or len(set(fields)) != len(fields) or set(fields).intersection(pin))):
                raise ValueError("invalid fixed request policy")
            def limit(key, default):
                value = route.get(key, default)
                if type(value) is not int or not 1 <= value <= 10**12:
                    raise ValueError("invalid broker limit")
                return value
            token_fields = {"max_tokens", "max_completion_tokens", "max_output_tokens"}
            reserved = 0
            if "token_budget" in route:
                fixed = token_fields.intersection(pin)
                if (len(fixed) != 1 or fields is None or token_fields.intersection(fields)
                        or "n" in fields or pin.get("n", 1) != 1):
                    raise ValueError("token budget requires one pinned output limit and scoped fields")
                reserved = pin[fixed.pop()]
                if type(reserved) is not int or not 1 <= reserved <= 10**8:
                    raise ValueError("invalid token reservation")
            if ("budget_units" in route) != ("units_per_request" in route):
                raise ValueError("provide both cost limits")
            self.secrets.append(token.encode())
            self.routes[name] = dict(url=url, token=token, count=count, method=method,
                stream=streaming, deadline=deadline, version=version, auth=auth, fields=fields, pin=pin, rate=limit("per_minute", 60),
                reserved=reserved, token_budget=limit("token_budget", 10**12),
                cost=limit("units_per_request", 1), budget=limit("budget_units", 10**12))

    def reserve(self, name, route):
        # The audit path identifies the operator-controlled budget. Serialize
        # concurrent brokers and charge before any network operation.
        with contextlib.closing(sqlite3.connect(self.ledger, timeout=5)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS charges("
                       "route TEXT, at INTEGER, tokens INTEGER, cost INTEGER)")
            db.execute("CREATE INDEX IF NOT EXISTS recent ON charges(route, at)")
            now = time.time_ns()
            count, tokens, cost, recent = db.execute(
                "SELECT count(*),coalesce(sum(tokens),0),coalesce(sum(cost),0),"
                "coalesce(sum(at>?),0) FROM charges WHERE route=?",
                (now - 60_000_000_000, name)).fetchone()
            if (count >= route["count"] or tokens + route["reserved"] > route["token_budget"]
                    or cost + route["cost"] > route["budget"]):
                return "exhausted"
            if recent >= route["rate"]:
                return "rate-limited"
            db.execute("INSERT INTO charges VALUES(?,?,?,?)",
                       (name, now, route["reserved"], route["cost"]))
        return None

    def audit(self, route, outcome):
        data = {"session": self.session, "route": route if route in self.routes else None,
                "outcome": outcome, "time_ns": time.time_ns()}
        self.log.write(json.dumps(data) + "\n")
        self.log.flush()
        os.fsync(self.log.fileno())

    def relay(self, upstream, emit):
        if upstream.status != 200 or upstream.headers.get_content_type() != "text/event-stream":
            raise ValueError("invalid event stream")
        overlap = max(map(len, self.secrets)) - 1
        tail = b""
        event = bytearray()
        total = 0
        while True:
            line = upstream.readline(65537 - len(event))
            if not line:
                if event or not total or upstream.length not in (None, 0):
                    raise ValueError("incomplete event stream")
                return
            total += len(line)
            event.extend(line)
            if total > MAX_OUTPUT or len(event) > 65536:
                raise ValueError("event stream too large")
            if line in (b"\n", b"\r\n"):
                event.decode("utf-8")
                # Check contiguous data payloads across lines and frames.
                parts = [line[5:].removeprefix(b" ") for line in bytes(event).splitlines()
                         if line.startswith(b"data:")]
                joined = tail + b"".join(parts)
                tail = joined[-overlap:]
                if any(token in event or token in joined for token in self.secrets):
                    raise ValueError("blocked event")
                emit(bytes(event))
                event.clear()

    def call(self, name, payload, emit=None):
        if name not in self.routes:
            self.audit(None, "denied")
            return 403, b"{}"
        route = self.routes[name]
        try:
            if len(payload) > MAX_INPUT:
                raise ValueError()
            body = parse(payload)
            if (route["fields"] is not None and not body.keys() <= set(route["fields"])
                    or body.keys() & route["pin"].keys() or route["method"] == "GET" and body):
                raise ValueError()
            if "stream" in body or emit is not None and not route["stream"]:
                raise ValueError()
            body.update(route["pin"])
            if emit is not None:
                body["stream"] = True
            payload = encoded(body)
            if len(payload) > MAX_INPUT:
                raise ValueError()
        except (ValueError, RecursionError):
            self.audit(name, "invalid")
            return 400, b"{}"
        try:
            denied = self.reserve(name, route)
        except sqlite3.Error:
            self.audit(name, "ledger-unavailable")
            return 503, b"{}"
        if denied:
            self.audit(name, denied)
            return 429, b"{}"
        self.audit(name, "sent")
        target = route["url"]
        conn = http.client.HTTPSConnection(target.hostname, port=target.port,
                                           context=self.context, timeout=route["deadline"] if emit else 20)
        try:
            headers = {"Content-Type": "application/json"}
            if route["auth"] == "bearer":
                headers["Authorization"] = "Bearer " + route["token"]
            else:
                headers["x-api-key"] = route["token"]
            if route["version"]:
                headers["anthropic-version"] = route["version"]
            if emit is not None:
                headers["Accept"] = "text/event-stream"
            conn.request(route["method"], target.path,
                         body=None if route["method"] == "GET" else payload, headers=headers)
            upstream = conn.getresponse()
            validate_framing(upstream)
            if emit is not None:
                self.relay(upstream, emit)
                response = b""
            else:
                response = upstream.read(MAX_OUTPUT + 1)
                if (upstream.length not in (None, 0) or upstream.status // 100 != 2 or len(response) > MAX_OUTPUT
                        or any(token in response for token in self.secrets)):
                    raise ValueError()
        except (OSError, ValueError, http.client.HTTPException):
            self.audit(name, "blocked-response")
            return 502, b"{}"
        finally:
            conn.close()
        self.audit(name, "ok")
        return 200, response


class Handler(BaseHTTPRequestHandler):
    def handle(self):
        # An idle socket timeout alone can be reset by every incoming byte.
        with vm.wall_timeout(40):
            super().handle()

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.server.policy.audit(None, f"http-{code}")
        super().send_error(code)

    def emit(self, event):
        if not self.started:
            self.started = True
            self.protocol_version = "HTTP/1.1"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
        self.wfile.write(f"{len(event):x}\r\n".encode() + event + b"\r\n")

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if (not re.fullmatch(r"[0-9]{1,7}", size) or int(size) > MAX_INPUT or
                "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length")) != 1):
            self.send_error(400)
            return
        payload = self.rfile.read(int(size))
        if len(payload) != int(size):
            self.send_error(400)
            return
        route = self.path[4:] if self.path.startswith("/v1/") else None
        stream = self.headers.get("Accept") == "text/event-stream"
        self.started = False
        policy = self.server.policy.routes.get(route)
        if stream and policy and policy["stream"]:
            signal.setitimer(signal.ITIMER_REAL, policy["deadline"])
        status, data = self.server.policy.call(route, payload, self.emit if stream else None)
        if self.started:
            # Closing without the final chunk signals a mid-stream failure.
            if status == 200:
                self.wfile.write(b"0\r\n\r\n")
            return
        self.send_response(status)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Server(socketserver.TCPServer):
    address_family = socket.AF_UNIX

    def verify_request(self, request, address):
        request.settimeout(15)
        return not self.cid or address[0] == self.cid

    def handle_error(self, request, address):
        self.policy.audit(None, "invalid-request")


class Vsock(Server):
    address_family = getattr(socket, "AF_VSOCK", None)


@contextlib.contextmanager
def tunnel(folder, source):
    path = "/home/agent/saos-" + uuid.uuid4().hex + ".sock"
    if re.search(r"[\s:]", source):
        raise ValueError("use a temporary directory without spaces or colons")
    ssh = vm.ssh_args(vm.endpoint(folder), forward=True)
    command = [*ssh[:-1], "-o", "ExitOnForwardFailure=yes", "-R", path + ":" + source,
               ssh[-1], "echo READY; exec cat >/dev/null"]
    proc = subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            env={"PATH": os.environ["PATH"]})
    try:
        with vm.wall_timeout(30):
            if proc.stdout.readline(32) != b"READY\n":
                raise RuntimeError("guest tunnel failed")
        yield path, proc
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    location = parser.add_mutually_exclusive_group(required=True)
    location.add_argument("--instance", type=Path, help="private VM state directory")
    location.add_argument("--listen", type=Path, help="private host Unix socket for MCP forwarding")
    parser.add_argument("--mcp", action="store_true", help="serve only host-approved MCP operations")
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--ca", type=Path, help="trusted provider CA file")
    parser.add_argument("--vsock-port", type=int, help="Linux host port, requires a VM CID")
    args = parser.parse_args()
    folder = args.instance or args.listen.parent
    if folder.is_symlink() or folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
        raise ValueError("insecure state directory")
    if args.instance:
        info = json.loads((folder / "instance.json").read_bytes())
        if info.get("network") != "restricted":
            raise ValueError("create a VM with --network restricted")
    elif not args.mcp or args.vsock_port:
        raise ValueError("local sockets require MCP mode without VSOCK")
    with contextlib.ExitStack() as stack:
        log = stack.enter_context(args.audit.open("a"))
        factory = Policy
        if args.mcp:
            from mcp_proxy import Proxy
            factory = Proxy
        policy = factory(parse(args.policy.read_bytes()), log, args.ca)
        if args.listen:
            server = stack.enter_context(Server(str(args.listen), Handler))
            server.cid = None
            stack.callback(args.listen.unlink, missing_ok=True)
            location, proc = {"socket": str(args.listen)}, None
        elif args.vsock_port is not None:
            if not info.get("cid") or not 1024 <= args.vsock_port <= 2**32 - 2:
                raise ValueError("requires --vsock-cid at VM creation and a valid port")
            server = stack.enter_context(Vsock((socket.VMADDR_CID_ANY, args.vsock_port), Handler))
            server.cid = info["cid"]
            location, proc = {"vsock_port": args.vsock_port}, None
        else:
            tmp = stack.enter_context(tempfile.TemporaryDirectory())
            address = str(Path(tmp) / "broker.sock")
            server = stack.enter_context(Server(address, Handler))
            server.cid = None
            endpoint, proc = stack.enter_context(tunnel(folder, address))
            location = {"socket": endpoint}
        server.policy = policy
        server.timeout = 0.5
        print(json.dumps(location), flush=True)
        # Single, serialized consumer makes reservation and budget checks atomic.
        while proc is None or proc.poll() is None:
            server.handle_request()


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, KeyError, TypeError, RecursionError, RuntimeError, AttributeError):
        sys.exit("broker unavailable, check host configuration and tunnel")
