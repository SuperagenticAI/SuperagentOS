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


class Policy:
    def __init__(self, config, log, ca=None):
        self.log = log
        self.routes = {}
        self.context = ssl.create_default_context(cafile=ca)
        self.secrets = []
        self.session = uuid.uuid4().hex
        for name, route in config.items():
            if not ROUTE.fullmatch(name) or set(route) != {"url", "credential", "requests"}:
                raise ValueError("invalid broker route")
            url = urlsplit(route["url"])
            if (url.scheme != "https" or not url.hostname or url.username is not None
                    or url.fragment or url.query or not url.path.startswith("/")
                    or url.path.startswith("//") or "\\" in url.path):
                raise ValueError("expected a fixed HTTPS URL without credentials or query")
            count = route["requests"]
            token = os.environ[route["credential"]]
            if type(count) is not int or not 1 <= count <= 100000 or not re.fullmatch(r"[!-~]{8,8192}", token):
                raise ValueError("invalid token or request allowance")
            self.secrets.append(token.encode())
            self.routes[name] = dict(url=url, token=token, remaining=count)

    def audit(self, route, outcome):
        data = {"session": self.session, "route": route if route in self.routes else None,
                "outcome": outcome, "time_ns": time.time_ns()}
        self.log.write(json.dumps(data) + "\n")
        self.log.flush()
        os.fsync(self.log.fileno())

    def call(self, name, payload):
        if name not in self.routes:
            self.audit(None, "denied")
            return 403, b"{}"
        route = self.routes[name]
        if route["remaining"] <= 0:
            self.audit(name, "exhausted")
            return 429, b"{}"
        try:
            if len(payload) > MAX_INPUT or not isinstance(json.loads(payload), dict):
                raise ValueError()
        except (ValueError, RecursionError):
            self.audit(name, "invalid")
            return 400, b"{}"
        route["remaining"] -= 1
        self.audit(name, "sent")
        target = route["url"]
        conn = http.client.HTTPSConnection(target.hostname, port=target.port,
                                           context=self.context, timeout=20)
        try:
            conn.request("POST", target.path, body=payload, headers={
                "Content-Type": "application/json", "Authorization": "Bearer " + route["token"]})
            upstream = conn.getresponse()
            response = upstream.read(MAX_OUTPUT + 1)
            if (upstream.status // 100 != 2 or len(response) > MAX_OUTPUT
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

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if (not re.fullmatch(r"[0-9]{1,7}", size) or int(size) > MAX_INPUT or
                self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length")) != 1):
            self.send_error(400)
            return
        payload = self.rfile.read(int(size))
        if len(payload) != int(size):
            self.send_error(400)
            return
        route = self.path[4:] if self.path.startswith("/v1/") else None
        status, data = self.server.policy.call(route, payload)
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
    parser.add_argument("--instance", required=True, type=Path, help="private VM state directory")
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--ca", type=Path, help="trusted provider CA file")
    parser.add_argument("--vsock-port", type=int, help="Linux host port, requires a VM CID")
    args = parser.parse_args()
    folder = args.instance
    if folder.is_symlink() or folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
        raise ValueError("insecure instance directory")
    info = json.loads((folder / "instance.json").read_bytes())
    if info.get("network") != "restricted":
        raise ValueError("create a VM with --network restricted")
    with contextlib.ExitStack() as stack:
        log = stack.enter_context(args.audit.open("a"))
        policy = Policy(json.loads(args.policy.read_bytes()), log, args.ca)
        if args.vsock_port is not None:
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
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError):
        sys.exit("broker unavailable, check host configuration and tunnel")
