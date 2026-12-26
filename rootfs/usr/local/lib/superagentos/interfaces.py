# SPDX-License-Identifier: Apache-2.0
"""Local, opt-in machine interfaces. Every client is a trusted operator."""

import base64
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import signal
import socketserver
import stat
import subprocess
import sys
import uuid

import state


MAX_REQUEST = 128 * 1024
TEXT = {"type": "string"}
NUMBER = {"type": "integer", "minimum": 0}
COMMANDS = {
    "exec": ("Execute an argv array, returning a bounded command receipt.", ["argv"],
             {"argv": {"type": "array", "items": TEXT, "minItems": 1},
              "space": TEXT, "workspace": TEXT, "timeout": NUMBER, "inline": NUMBER, "track": {"type": "boolean"}}),
    "output": ("Read a saved output page by byte offset.", ["run"],
               {"run": TEXT, "stream": {"type": "string", "enum": ["stdout", "stderr"]},
                "offset": NUMBER, "limit": NUMBER}),
    "context": ("Read a slice of a regular file without loading the whole file.", ["path"],
                {"path": TEXT, "offset": NUMBER, "limit": NUMBER}),
    "search": ("Find fresh local notes by phrase.", ["query"],
               {"query": TEXT, "tag": TEXT, "space": TEXT, "workspace": TEXT}),
}
TOOLS = [{"name": "saos_" + key, "description": text, "inputSchema": {
    "type": "object", "properties": fields, "required": required, "additionalProperties": False}}
    for key, (text, required, fields) in COMMANDS.items()]


def read_context(args):
    if not 0 <= args.offset <= 2**63 - 1 or not 1 <= args.limit <= 65536:
        raise ValueError("invalid byte range")
    if not args.path.is_file():
        raise ValueError("expected a regular file")
    with args.path.open("rb") as f:
        f.seek(args.offset)
        data = f.read(args.limit)
        size = os.fstat(f.fileno()).st_size
        text = base64.b64encode(data).decode() if args.base64 else state.text_page(f, data)
        after = f.tell()
    return dict(offset=args.offset, size=size, next_offset=after if after < size else None,
                encoding="base64" if args.base64 else "utf-8",
                data=text), 0


def dispatch(key, parameters):
    if key not in COMMANDS or not isinstance(parameters, dict):
        raise ValueError("unknown operation")
    _, required, schema = COMMANDS[key]
    args = dict(parameters)
    if not set(required) <= args.keys() <= schema.keys():
        raise ValueError("missing or extra arguments")
    for field, value in args.items():
        kind = schema[field]["type"]
        if (type(value) is not {"string": str, "integer": int, "array": list, "boolean": bool}[kind]
                or kind == "integer" and value < 0
                or "enum" in schema[field] and value not in schema[field]["enum"]):
            raise ValueError("invalid argument")
    if "workspace" in args:
        if "space" in args:
            raise ValueError("provide only one space selector")
        args["space"] = args.pop("workspace")
    if "space" in args:
        state.name(args["space"])  # An empty selector must never fall back to global memory.
    if key == "exec":
        argv = args.pop("argv")
        if not argv or not all(isinstance(arg, str) and "\0" not in arg for arg in argv):
            raise ValueError("invalid argv")
        command = ["exec"]
    elif key == "output":
        command = ["output", args.pop("run")]
    elif key == "context":
        command = ["context", "read", str(Path(args.pop("path")).absolute())]
    else:
        command = ["memory", "search", "--limit", "10"]
        argv = [args.pop("query")]
    for option, value in args.items():
        if isinstance(value, bool):
            if value:
                command.append("--" + option)
        else:
            command.append("--" + option + "=" + str(value))
    if key in ("exec", "search"):
        command.extend(["--", *argv])
    result = subprocess.run([sys.executable, "-I", Path(sys.argv[0]).resolve(), *command],
                            stdin=subprocess.DEVNULL, capture_output=True, umask=state.caller_umask)
    if not result.stdout:
        raise ValueError("invalid invocation")
    return {"code": result.returncode, "result": json.loads(result.stdout)}


def rpc(request, a2a=False):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or "method" not in request:
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    if "id" not in request:
        return None
    reply = {"jsonrpc": "2.0", "id": request["id"]}
    method = request["method"]
    params = request.get("params", {})
    try:
        if a2a and method == "message/send":
            message = params["message"]
            part, = message["parts"]
            if message["role"] != "user" or part["kind"] != "data":
                raise ValueError()
            payload = part["data"]
            answer = dispatch(payload["operation"], payload["arguments"])
            result = {"kind": "message", "messageId": str(uuid.uuid4()), "role": "agent",
                      "parts": [{"kind": "data", "data": answer}]}
        elif not a2a and method == "initialize":
            versions = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
            version = params.get("protocolVersion")
            result = {"protocolVersion": version if version in versions else versions[-1],
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "SuperagentOS", "version": "1"}}
        elif not a2a and method == "tools/list":
            result = {"tools": TOOLS}
        elif not a2a and method == "tools/call":
            if not params["name"].startswith("saos_"):
                raise ValueError()
            answer = dispatch(params["name"][5:], params["arguments"])
            result = {"content": [{"type": "text", "text": json.dumps(answer)}],
                      "isError": answer["code"] != 0}
        elif not a2a and method == "ping":
            result = {}
        else:
            return dict(reply, error={"code": -32601, "message": "Method not found"})
        reply["result"] = result
    except (ValueError, KeyError, TypeError, OSError, AttributeError, RecursionError):
        reply["error"] = {"code": -32602, "message": "Invalid parameters"}
    return reply


def mcp(args):
    while True:
        line = sys.stdin.buffer.readline(MAX_REQUEST + 1)
        if not line:
            return None, 0
        if len(line) > MAX_REQUEST:
            return None, 2
        try:
            reply = rpc(json.loads(line))
        except (ValueError, RecursionError):
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if reply is not None:
            print(json.dumps(reply), flush=True)


CARD = {"protocolVersion": "0.3.0", "name": "SuperagentOS", "version": "1",
        "description": "Local machine operations for trusted callers",
        "url": "http://localhost/a2a", "preferredTransport": "JSONRPC",
        "capabilities": {"streaming": False, "pushNotifications": False},
        "defaultInputModes": ["application/json"], "defaultOutputModes": ["application/json"],
        "skills": [{"id": k, "name": k, "description": spec[0], "tags": ["os"]}
                   for k, spec in COMMANDS.items()]}


class LocalAPI(BaseHTTPRequestHandler):
    timeout = 30

    def handle(self):
        # Bound the request headers and body even under slow continuous input.
        def expired(*_):
            raise TimeoutError("request deadline exceeded")
        previous = signal.signal(signal.SIGALRM, expired)
        try:
            signal.alarm(self.timeout)
            super().handle()
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)

    def log_message(self, *args):
        pass

    def respond(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/.well-known/agent-card.json":
            return self.respond(CARD)
        if self.path == "/v1/tools":
            return self.respond(TOOLS)
        self.respond({}, 404)

    def do_POST(self):
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if ("Transfer-Encoding" in self.headers or len(lengths) != 1 or
                    not lengths[0].isascii() or not lengths[0].isdigit()):
                raise ValueError()
            size = int(lengths[0])
            if not 0 < size <= MAX_REQUEST:
                raise ValueError()
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError()
            request = json.loads(raw)
            signal.alarm(0)  # Commands have a separate execution deadline.
            if self.path == "/a2a":
                return self.respond(rpc(request, a2a=True))
            if self.path.startswith("/v1/"):
                return self.respond(dispatch(self.path[4:], request))
            self.respond({}, 404)
        except (ValueError, TypeError, KeyError, RecursionError, OSError):
            self.respond({"error": "invalid request"}, 400)


def api(args):
    path = args.socket.absolute()
    parent = path.parent.stat()
    if parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) & 0o077:
        raise ValueError("socket parent must be private and owned by this account")
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    with socketserver.UnixStreamServer(str(path), LocalAPI) as server:
        try:
            print(json.dumps({"socket": str(path)}), flush=True)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            path.unlink(missing_ok=True)
    return None, 0


def configure(commands):
    cmd = commands.add_parser("context").add_subparsers(dest="action", required=True)
    read = cmd.add_parser("read")
    read.add_argument("path", type=Path)
    read.add_argument("--offset", type=int, default=0)
    read.add_argument("--limit", type=int, default=16384)
    read.add_argument("--base64", action="store_true")
    commands.add_parser("mcp").add_subparsers(dest="action", required=True).add_parser("serve")
    serve = commands.add_parser("api").add_subparsers(dest="action", required=True).add_parser("serve")
    serve.add_argument("--socket", type=Path, required=True)
