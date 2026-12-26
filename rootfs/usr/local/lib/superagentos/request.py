# SPDX-License-Identifier: Apache-2.0
"""Call a host-approved route over a private socket."""

import http.client
import re
import socket
import sys


def handle(args):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", args.route):
        raise ValueError("invalid broker route")
    if args.vsock_port is not None and not 1024 <= args.vsock_port <= 2**32-2:
        raise ValueError("invalid VSOCK port")
    data = sys.stdin.buffer.read(1048577)
    if len(data) > 1048576:
        raise ValueError("broker body exceeds 1 MiB")
    with socket.socket(socket.AF_UNIX if args.socket else socket.AF_VSOCK,
                       socket.SOCK_STREAM) as sock:
        sock.settimeout(45)
        sock.connect(args.socket or (socket.VMADDR_CID_HOST, args.vsock_port))
        header = (f"POST /v1/{args.route} HTTP/1.0\r\nHost: localhost\r\n"
                  f"Content-Length: {len(data)}\r\n\r\n").encode()
        sock.sendall(header + data)
        with http.client.HTTPResponse(sock) as response:
            response.begin()
            if response.status != 200:
                raise ValueError(f"host route returned {response.status}")
            body = response.read(4194305)
            if len(body) > 4194304:
                raise ValueError("oversized broker response")
            sys.stdout.buffer.write(body)
    return None, 0


def configure(commands):
    cmd = commands.add_parser("request", help="submit JSON on stdin to a fixed host route")
    cmd.add_argument("route")
    target = cmd.add_mutually_exclusive_group(required=True)
    target.add_argument("--socket")
    target.add_argument("--vsock-port", type=int)
