# SPDX-License-Identifier: Apache-2.0
"""Host-side MCP client. Only policy-selected operations cross the guest boundary."""

import base64
import contextlib
import http.client
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import time
from urllib.parse import urlsplit

import broker

NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}")
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
LIMIT = broker.MAX_OUTPUT


def rpc_result(packet, number):
    if packet.get("jsonrpc") != "2.0":
        raise ValueError()
    if "id" not in packet and packet.get("method", "").startswith("notifications/"):
        return None
    if (type(packet.get("id")) is not int or packet["id"] != number
            or "error" in packet or not isinstance(packet.get("result"), dict)):
        raise ValueError()
    return packet["result"]


@contextlib.contextmanager
def upstream_deadline(seconds):
    # Pause the handler's response timer while the server-specific limit applies.
    previous = signal.setitimer(signal.ITIMER_REAL, 0)
    try:
        with broker.vm.wall_timeout(seconds):
            yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, *previous)


class Session:
    """One bounded upstream session per operation. Never replay a failed call."""

    def __init__(self, config, context, credentials):
        self.credentials = credentials
        self.config = config
        self.context = context
        self.headers = {"Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream"}
        self.number = 0
        self.proc = None

    @contextlib.contextmanager
    def connect(self):
        cfg = self.config
        if "command" in cfg:
            self.proc = subprocess.Popen(cfg["command"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, start_new_session=True,
                                         env={"PATH": os.defpath, **self.credentials})
        elif "credential" in cfg:
            self.headers["Authorization"] = "Bearer " + self.credentials[cfg["credential"]]
        try:
            hello = self.rpc("initialize", protocolVersion=VERSIONS[0], capabilities={},
                             clientInfo={"name":"SuperagentOS","version":"0.5.0"})
            if hello["protocolVersion"] not in VERSIONS:
                raise ValueError()
            self.headers["MCP-Protocol-Version"] = hello["protocolVersion"]
            self.rpc("notifications/initialized", notify=True)
            yield self
        finally:
            if self.proc:
                with self.proc.stdout, self.proc.stdin:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(self.proc.pid, signal.SIGKILL)
                    self.proc.wait(timeout=2)
            elif "Mcp-Session-Id" in self.headers:
                with contextlib.suppress(OSError, http.client.HTTPException):
                    with contextlib.closing(self.connection(2)) as conn:
                        conn.request("DELETE", self.target.path, headers=self.headers)
                        conn.getresponse().close()

    def connection(self, timeout):
        self.target = urlsplit(self.config["url"])
        return http.client.HTTPSConnection(self.target.hostname, self.target.port,
                                           context=self.context, timeout=timeout)

    def rpc(self, method, notify=False, **params):
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            self.number += 1
            msg["id"] = self.number
        data = broker.encoded(msg)
        if self.proc:
            self.proc.stdin.write(data + b"\n")
            self.proc.stdin.flush()
            if notify:
                return
            for _ in range(64):
                line = self.proc.stdout.readline(LIMIT+1)
                if not line.endswith(b"\n") or len(line) > LIMIT:
                    raise ValueError()
                result = rpc_result(broker.parse(line), self.number)
                if result is not None:
                    return result
            raise ValueError()
        with contextlib.closing(self.connection(self.config["timeout"])) as conn:
            conn.request("POST", self.target.path, body=data, headers=self.headers)
            response = conn.getresponse()
            broker.validate_framing(response)
            if notify and response.status in (200, 202, 204):
                return
            if response.status != 200:
                raise ValueError()
            sid = response.getheader("Mcp-Session-Id")
            if sid and method == "initialize":
                if not re.fullmatch(r"[!-~]{1,512}", sid):
                    raise ValueError()
                self.headers["Mcp-Session-Id"] = sid
            if len(response.headers.get_all("Content-Type", [])) != 1:
                raise ValueError()
            media = response.headers.get_content_type()
            if media == "text/event-stream":
                lines, remaining = [], LIMIT
                while remaining:
                    line = response.readline(remaining+1)
                    remaining -= len(line)
                    if not line or remaining < 0:
                        break
                    if line.startswith(b"data:"):
                        lines.append(line[5:].removeprefix(b" ").removesuffix(b"\n").removesuffix(b"\r"))
                    elif line in (b"\n", b"\r\n") and lines:
                        result = rpc_result(broker.parse(b"\n".join(lines)), self.number)
                        if result is not None:
                            return result
                        lines.clear()
                raise ValueError()
            if media != "application/json":
                raise ValueError()
            raw = response.read(LIMIT+1)
            if len(raw) > LIMIT or response.length not in (0, None):
                raise ValueError()
            result = rpc_result(broker.parse(raw), self.number)
            if result is None:
                raise ValueError()
            return result

    def catalog(self, allowed):
        tools, page = {}, {}
        if not allowed:
            return tools
        for _ in range(16):
            result = self.rpc("tools/list", **page)
            for tool in result["tools"]:
                name = tool["name"]
                if name in allowed:
                    if name in tools or not isinstance(tool["inputSchema"], dict):
                        raise ValueError()
                    tools[name] = dict(description=tool.get("description",""),
                                       inputSchema=tool["inputSchema"], access=allowed[name])
            if not result.get("nextCursor"):
                return tools
            page = dict(cursor=result["nextCursor"])
        raise ValueError("catalog page limit")


class Proxy(broker.Policy):
    def __init__(self, config, log, ca=None):
        super().__init__({}, log, ca)
        self.servers = config
        self.credentials = {}
        for name, cfg in config.items():
            if not broker.ROUTE.fullmatch(name) or not isinstance(cfg, dict):
                raise ValueError("invalid server")
            options = {"tools","resources","skills","write","requests","per_minute","timeout"}
            if "command" in cfg:
                cmd = cfg["command"]
                env = cfg.get("env", [])
                if (not isinstance(cmd, list) or not cmd or not all(isinstance(a,str) for a in cmd)
                        or not Path(cmd[0]).is_absolute() or not isinstance(env, list)):
                    raise ValueError("invalid stdio command")
                options.update(("command","env"))
            else:
                url = urlsplit(cfg["url"])
                if (url.scheme != "https" or not url.hostname or url.username is not None
                        or url.port == 0 or url.query or url.fragment or not url.path.startswith("/")
                        or url.path.startswith("//") or "\\" in url.path):
                    raise ValueError("invalid MCP URL")
                env = [cfg["credential"]] if "credential" in cfg else []
                options.update(("url","credential"))
            if not cfg.keys() <= options or type(cfg.get("write", False)) is not bool:
                raise ValueError("invalid server policy")
            self.credentials[name] = {}
            for key in env:
                secret = os.environ[key]
                if not re.fullmatch("[!-~]{8,8192}", secret):
                    raise ValueError("invalid credential")
                self.credentials[name][key] = secret
                self.secrets.extend({secret.encode(), json.dumps(secret)[1:-1].encode()})
            for key, default, maximum in (("timeout",30,300),("per_minute",60,100000),
                                           ("requests",None,100000)):
                n = cfg.setdefault(key, default)
                if type(n) is not int or not 1 <= n <= maximum:
                    raise ValueError("invalid MCP limit")
            for tool, mode in cfg.setdefault("tools", {}).items():
                if not NAME.fullmatch(tool) or mode not in ("read","write"):
                    raise ValueError("invalid tool grant")
            for group in ("resources", "skills"):
                for path, uri in cfg.setdefault(group, {}).items():
                    if (not all(NAME.fullmatch(part) for part in path.split("/"))
                            or not isinstance(uri,str) or not uri):
                        raise ValueError("invalid file grant")
            self.routes[name] = dict(count=cfg["requests"], rate=cfg["per_minute"],
                                     cost=1, budget=cfg["requests"], reserved=0,
                                     token_budget=0, stream=False)

    def audit(self, route, outcome):
        data = dict(session=self.session, server=route, outcome=outcome, time_ns=time.time_ns(),
                    operation=getattr(self, "operation", None))
        self.log.write(json.dumps(data)+"\n")
        self.log.flush()
        os.fsync(self.log.fileno())

    def call(self, name, payload, emit=None):
        try:
            return self._call(name, payload, emit)
        finally:
            self.operation = None

    def _call(self, name, payload, emit):
        try:
            req = broker.parse(payload)
            if name not in self.servers or emit is not None:
                raise ValueError()
            cfg = self.servers[name]
            allowed = {t:m for t,m in cfg["tools"].items() if m == "read" or cfg.get("write")}
            op = req["op"]
            key = req.get("name")
            if op == "call" and key in allowed and isinstance(req.get("arguments"),dict):
                self.operation = allowed[key]+"/"+key
            elif op in ("resources","skills") and key in cfg[op]:
                self.operation = op+"/"+key
            elif op == "catalog":
                self.operation = op
            else:
                raise ValueError()
        except (ValueError, TypeError, RecursionError, KeyError):
            self.audit(name if name in self.servers else None,"denied")
            return 403, b"{}"
        try:
            denied = self.reserve("mcp:"+name, self.routes[name])
        except sqlite3.Error:
            self.audit(name, "ledger-unavailable")
            return 503, b"{}"
        if denied:
            self.audit(name, denied)
            return 429, b"{}"
        self.audit(name, "sent")
        try:
            upstream = Session(cfg, self.context, self.credentials[name])
            with upstream_deadline(cfg["timeout"]), upstream.connect() as session:
                if op == "catalog":
                    result = dict(tools=session.catalog(allowed), resources=list(cfg["resources"]),
                                  skills=list(cfg["skills"]))
                elif op == "call":
                    result = session.rpc("tools/call",name=key,arguments=req["arguments"])
                else:
                    uri = cfg[op][key]
                    item, = session.rpc("resources/read",uri=uri)["contents"]
                    if item["uri"] != uri:
                        raise ValueError()
                    raw = item["text"].encode() if "text" in item else base64.b64decode(item["blob"],validate=True)
                    if any(secret in raw for secret in self.secrets):
                        raise ValueError()
                    result = dict(blob=base64.b64encode(raw).decode())
            reply = broker.encoded(result)
            if len(reply) > LIMIT or any(secret in reply for secret in self.secrets):
                raise ValueError()
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OSError,
                subprocess.SubprocessError, http.client.HTTPException):
            self.audit(name, "blocked")
            return 502, b"{}"
        self.audit(name, "tool-error" if result.get("isError") else "ok")
        return 200, reply
