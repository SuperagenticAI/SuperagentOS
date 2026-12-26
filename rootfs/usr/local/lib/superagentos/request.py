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
        sock.settimeout(945 if args.stream else 45)
        sock.connect(args.socket or (socket.VMADDR_CID_HOST, args.vsock_port))
        accept = "Accept: text/event-stream\r\n" if args.stream else ""
        header = (f"POST /v1/{args.route} HTTP/1.1\r\nHost: localhost\r\n"
                  f"{accept}Connection: close\r\nContent-Length: {len(data)}\r\n\r\n").encode()
        sock.sendall(header + data)
        with http.client.HTTPResponse(sock) as response:
            response.begin()
            if response.status != 200:
                raise ValueError(f"host route returned {response.status}")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("unexpected response encoding")
            if args.stream:
                if not response.chunked or response.headers.get_content_type() != "text/event-stream":
                    raise ValueError("expected a chunked event stream")
                size = 0
                try:
                    while chunk := response.read1(65536):
                        size += len(chunk)
                        if size > 4194304:
                            print("oversized event stream", file=sys.stderr)
                            return None, 2
                        sys.stdout.buffer.write(chunk)
                        sys.stdout.buffer.flush()
                except (http.client.HTTPException, OSError, ValueError):
                    print("incomplete event stream", file=sys.stderr)
                    return None, 2
                return None, 0
            try:
                body = response.read(4194305)
            except http.client.HTTPException:
                raise ValueError("incomplete broker response") from None
            if response.length not in (0, None):
                raise ValueError("incomplete broker response")
            if len(body) > 4194304:
                raise ValueError("oversized broker response")
            sys.stdout.buffer.write(body)
    return None, 0


def configure(commands):
    cmd = commands.add_parser("request", help="submit JSON on stdin to a fixed host route")
    cmd.add_argument("route")
    cmd.add_argument("--stream", action="store_true")
    target = cmd.add_mutually_exclusive_group(required=True)
    target.add_argument("--socket")
    target.add_argument("--vsock-port", type=int)
