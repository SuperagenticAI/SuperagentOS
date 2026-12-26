# SPDX-License-Identifier: Apache-2.0
"""Read-only snapshots of approved MCP tools, resources and skills."""

import argparse
import base64
import http.client
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys

ROOT = Path("/mcp")
LIMIT = 4 * 1024**2
WRAPPER = b'#!/bin/sh\nexec /usr/local/bin/saos mcpfs invoke "$0" "$@"\n'


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def request(connection, server, **fields):
    if not re.fullmatch("[a-z][a-z0-9_-]{0,47}", server):
        raise ValueError("invalid server")
    data = encode(fields).encode()
    if len(data) > 1024**2:
        raise ValueError("MCP request too large")
    address = connection.get("socket")
    if address == "":
        raise ValueError("empty socket path")
    with socket.socket(socket.AF_UNIX if address else socket.AF_VSOCK, socket.SOCK_STREAM) as sock:
        sock.settimeout(315)
        sock.connect(address or (socket.VMADDR_CID_HOST, connection["port"]))
        sock.sendall((f"POST /v1/{server} HTTP/1.0\r\nHost: localhost\r\n"
                      f"Content-Length: {len(data)}\r\n\r\n").encode()+data)
        try:
            with http.client.HTTPResponse(sock) as response:
                response.begin()
                if response.status != 200:
                    raise ValueError(f"MCP proxy returned {response.status}")
                if response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise ValueError("unsupported MCP encoding")
                raw = response.read(LIMIT+1)
                if len(raw) > LIMIT or response.length not in (0,None):
                    raise ValueError("invalid MCP response length")
                return json.loads(raw)
        except http.client.HTTPException:
            raise ValueError("MCP transport failed") from None


def file_bytes(connection, server, group, name):
    result = request(connection, server, op=group, name=name)
    return base64.b64decode(result["blob"], validate=True)


def stage(root, connection, servers, lazy):
    total = 0

    def save(path, body, mode=0o444):
        nonlocal total
        total += len(body)
        if total > 16 * 1024**2:
            raise ValueError("MCP snapshot exceeds 16 MiB")
        path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(body)
        path.chmod(mode)

    save(root/".connection", encode(connection).encode())
    for server in servers:
        catalog = request(connection, server, op="catalog")
        base = root/server
        for group in ("tools","resources","skills"):
            (base/group).mkdir(parents=True)
            for name in catalog[group]:
                if (not all(re.fullmatch("[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}", part)
                            for part in name.split("/")) or group == "tools" and "/" in name):
                    raise ValueError("invalid projection name")
                path = base/group/name
                if group == "tools":
                    save(path, WRAPPER, 0o555)
                    save(base/".schemas"/name, encode(catalog[group][name]).encode())
                elif not lazy:
                    save(path, file_bytes(connection, server, group, name))


def arguments(argv, schema):
    if argv == ["-"] or (not argv and not sys.stdin.isatty()):
        data = sys.stdin.buffer.read(1024**2+1)
        if len(data) > 1024**2:
            raise ValueError("input too large")
        return json.loads(data or b"{}")
    if len(argv) == 1 and argv[0].startswith("{"):
        return json.loads(argv[0])
    result = {}
    items = iter(argv)
    for flag in items:
        key, sep, value = flag.partition("=")
        if not key.startswith("--") or len(key) < 3 or key[2:] in result:
            raise ValueError("expected unique --name value arguments")
        key = key[2:]
        if not sep:
            value = next(items, None)
        if value is None:
            raise ValueError("missing flag value")
        props = schema.get("properties")
        prop = props.get(key) if isinstance(props, dict) else None
        kind = prop.get("type") if isinstance(prop, dict) else None
        if kind == "string":
            result[key] = value
        else:
            try:
                result[key] = json.loads(value)
            except ValueError:
                if kind and not (isinstance(kind, list) and "string" in kind):
                    raise
                result[key] = value
    return result


def invoke(path, argv):
    server, group, name = path.resolve(strict=True).relative_to(ROOT).parts
    if group != "tools":
        raise ValueError("expected a tool")
    meta = json.loads((ROOT/server/".schemas"/name).read_bytes())
    if argv == ["--help"]:
        return meta, 0
    pretty = argv[:1] == ["--pretty"]
    if pretty:
        argv = argv[1:]
    if argv[:1] == ["--"]:
        argv = argv[1:]
    params = arguments(argv, meta["inputSchema"])
    if not isinstance(params,dict):
        raise ValueError("expected object")
    result = request(json.loads((ROOT/".connection").read_bytes()), server,
                     op="call", name=name, arguments=params)
    if result.get("isError"):
        print(encode(result), file=sys.stderr)
        return None, 1
    value = result.get("structuredContent", result.get("content"))
    if ("structuredContent" not in result and isinstance(value,list) and len(value) == 1
            and isinstance(value[0], dict) and isinstance(value[0].get("text"), str)
            and set(value[0]) == {"type","text"} and value[0]["type"] == "text"):
        sys.stdout.write(value[0]["text"])
    else:
        print(json.dumps(value, indent=2) if pretty else encode(value))
    return None, 0


def handle(args):
    if args.action == "invoke":
        return invoke(args.path, args.argv)
    if args.action == "read":
        data = file_bytes(json.loads((ROOT/".connection").read_bytes()),
                          args.server, args.group, args.name)
        sys.stdout.buffer.write(data)
        return None, 0
    if os.geteuid() or ROOT.is_symlink():
        raise ValueError("mount and unmount require root and a real /mcp directory")
    os.umask(0o022)
    if args.action == "unmount":
        if not ROOT.is_mount() or not (ROOT/".connection").is_file():
            raise ValueError("no active projection")
        subprocess.run(["umount", ROOT], check=True)
        return {"mounted":False}, 0
    ROOT.mkdir(exist_ok=True)
    if ROOT.is_mount() or any(ROOT.iterdir()):
        raise ValueError("unmount or clear /mcp first")
    if args.vsock_port is not None and not 1024 <= args.vsock_port <= 2**32-2:
        raise ValueError("invalid VSOCK port")
    if args.socket == "":
        raise ValueError("empty socket path")
    endpoint = {"socket":os.path.abspath(args.socket)} if args.socket else {"port":args.vsock_port}
    subprocess.run(["mount","-t","tmpfs","-o","mode=0700,nosuid,nodev,size=24M,nr_inodes=8192",
                    "saos-mcpfs",ROOT], check=True)
    try:
        stage(ROOT,endpoint,args.servers,args.lazy)
        ROOT.chmod(0o755)
        subprocess.run(["mount","-o","remount,ro,nodev,nosuid",ROOT],check=True)
    except BaseException:
        subprocess.run(["umount",ROOT],check=True)
        raise
    return {"mounted":True,"servers":args.servers}, 0


def configure(commands):
    actions = commands.add_parser("mcpfs").add_subparsers(dest="action",required=True)
    mount = actions.add_parser("mount")
    mount.add_argument("servers",nargs="+")
    mount.add_argument("--lazy",action="store_true",help="fetch files only with mcpfs read")
    target = mount.add_mutually_exclusive_group(required=True)
    target.add_argument("--socket")
    target.add_argument("--vsock-port",type=int)
    actions.add_parser("unmount")
    read = actions.add_parser("read")
    read.add_argument("server")
    read.add_argument("group",choices=["resources","skills"])
    read.add_argument("name")
    tool = actions.add_parser("invoke")
    tool.add_argument("path",type=Path)
    tool.add_argument("argv",nargs=argparse.REMAINDER)
