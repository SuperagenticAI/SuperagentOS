# SPDX-License-Identifier: Apache-2.0
"""Host-side black-box tests against one disposable, restricted application VM."""

import contextlib
import hashlib
import http.client
from html.parser import HTMLParser
import json
import re
import socket
import subprocess
import time

import vm


def unique_fields(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("duplicate JSON field")
    return obj


def validate(suite):
    if set(suite) != {"adapter", "checks"} or suite["adapter"] != "http":
        raise ValueError("unsupported suite")
    checks = suite["checks"]
    if not isinstance(checks, list) or not 1 <= len(checks) <= 100:
        raise ValueError("invalid checks")
    for case in checks:
        if not isinstance(case, dict):
            raise ValueError("missing case")
        if case in ({"action": "crash"}, {"action": "reboot"}):
            continue
        keys = set(case)
        if (not {"path", "status"} <= keys or keys - {"method", "path", "status", "body",
                "text", "json", "dom", "max_ms"} or
                len(keys & {"text", "json", "dom"}) != 1 or
                case.get("method", "GET") not in ("GET", "POST", "PUT", "DELETE", "PATCH") or
                not re.fullmatch(r"/(?!/)[!-~]{0,2047}", case["path"]) or
                type(case["status"]) is not int or not 100 <= case["status"] < 600 or
                type(case.get("max_ms", 30000)) is not int or
                not 0 < case.get("max_ms", 30000) <= 30000 or
                ("text" in case and not isinstance(case["text"], str)) or
                len(json.dumps(case, allow_nan=False).encode()) > 65536):
            raise ValueError("invalid HTTP case")
        if "dom" in case and (not isinstance(case["dom"], dict) or
                              set(case["dom"]) != {"selector", "text"} or
                              not all(isinstance(s, str) for s in case["dom"].values()) or
                              not valid_selector(case["dom"]["selector"])):
            raise ValueError("invalid browser case")
    if not any("path" in case for case in checks):
        raise ValueError("need an observable assertion")
    return suite


def remote(guest, command, **options):
    code, data = guest.remote(command, **options)
    if code:
        raise RuntimeError("guest control unavailable")
    return data.strip()


class Endpoint(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("127.0.0.1", port=8080, timeout=10)
        self.path = str(path)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


@contextlib.contextmanager
def forward(guest):
    address = guest.work / "http.sock"
    address.unlink(missing_ok=True)
    ssh = vm.ssh_args(guest.port, forward=True)
    proc = subprocess.Popen([*ssh[:-1], "-o", "ExitOnForwardFailure=yes", "-L",
                             "./http.sock:127.0.0.1:8080", ssh[-1], "echo READY; exec cat >/dev/null"],
                            cwd=guest.work, env=guest.env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        with vm.wall_timeout(30):
            if proc.stdout.readline(16) != b"READY\n":
                raise RuntimeError("forwarding unavailable")
        yield address
        if proc.poll() is not None:
            raise RuntimeError("lost SSH forwarding")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdin.close()
        proc.stdout.close()
        address.unlink(missing_ok=True)


SELECTOR = re.compile(r"(?:[A-Za-z][A-Za-z0-9-]*|[.#][A-Za-z0-9_-]+)")


def valid_selector(selector):
    tokens = selector.split()
    return 1 <= len(tokens) <= 8 and all(SELECTOR.fullmatch(t) for t in tokens)


class StaticText(HTMLParser):
    """Bounded, non-rendering checks for simple HTML. No browser or external I/O."""

    void = set("area base br col embed hr img input link meta param source track wbr".split())

    def __init__(self, selector):
        super().__init__(convert_charrefs=True)
        self.tokens = selector.split()
        self.stack = []
        self.matches = 0
        self.text = []

    def handle_starttag(self, tag, attrs):
        if len(self.stack) >= 128:
            raise ValueError("HTML nesting limit")
        if tag in self.void:
            return
        props = dict(attrs)
        if len(props) != len(attrs):
            raise ValueError("duplicate attribute")
        _, depth, skip = self.stack[-1] if self.stack else (None, 0, False)
        skip = skip or tag in {"script", "style", "template"}
        if not skip:
            # Count nested matches for uniqueness without advancing past
            # the selector or losing text from the matched subtree.
            token = self.tokens[depth] if depth < len(self.tokens) else self.tokens[-1]
            match = (token.lower() == tag or
                     (token.startswith("#") and token[1:] == props.get("id")) or
                     (token.startswith(".") and token[1:] in (props.get("class") or "").split()))
            if match:
                if depth < len(self.tokens):
                    depth += 1
                if depth == len(self.tokens):
                    self.matches += 1
        self.stack.append((tag, depth, skip))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.void:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop()[0] != tag:
            raise ValueError("unbalanced HTML")

    def handle_data(self, data):
        if self.stack and self.stack[-1][1:] == (len(self.tokens), False):
            self.text.append(data)


def dom_matches(body, expected):
    selector = expected["selector"]
    if not valid_selector(selector) or len(body) > 65536:
        return False
    parser = StaticText(selector)
    try:
        with vm.wall_timeout(2):
            parser.feed(body.decode())
            parser.close()
    except (ValueError, AssertionError, TimeoutError, RecursionError):
        return False
    return not parser.stack and parser.matches == 1 and "".join(parser.text) == expected["text"]


def check(address, case):
    start = time.monotonic()
    result = dict(passed=False)
    try:
        body = json.dumps(case["body"]).encode() if "body" in case else None
        # Bound the entire request, including replies that trickle in slowly.
        limit = case.get("max_ms", 30000) / 1000
        with vm.wall_timeout(limit), contextlib.closing(Endpoint(address)) as conn:
            conn.request(case.get("method", "GET"), case["path"], body,
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            lengths = response.headers.get_all("Content-Length", [])
            encodings = response.headers.get_all("Transfer-Encoding", [])
            if (len(lengths) > 1 or (lengths and encodings) or
                    (encodings and [v.lower() for v in encodings] != ["chunked"]) or
                    (lengths and not re.fullmatch(r"[0-9]{1,10}", lengths[0]))):
                return result
            payload = response.read(65537)
            if response.length not in (0, None):
                return result
            ms = round(1000 * (time.monotonic() - start))
        result.update(status=response.status, elapsed_ms=ms,
                      body_sha256=hashlib.sha256(payload).hexdigest())
        if len(payload) > 65536 or response.status != case["status"] or ms > case.get("max_ms", 30000):
            return result
        if "json" in case:
            value = json.loads(payload, object_pairs_hook=unique_fields)
            actual = json.dumps(value, sort_keys=True, allow_nan=False)
            result["passed"] = actual == json.dumps(case["json"], sort_keys=True, allow_nan=False)
        elif "dom" in case:
            result["passed"] = dom_matches(payload, case["dom"])
        else:
            result["passed"] = payload == case["text"].encode()
    except (ValueError, RecursionError, http.client.HTTPException, socket.timeout, ConnectionError):
        pass
    return result


START = (
    "sudo -n systemd-run --quiet --unit=saos-candidate --service-type=exec "
    "-p DynamicUser=yes -p StateDirectory=saos-candidate -p WorkingDirectory=/var/lib/saos-candidate "
    "-p PrivateIPC=yes -p ProtectHome=yes -p NoNewPrivileges=yes -p PrivateDevices=yes "
    "-p TemporaryFileSystem=/dev/shm:mode=1777,size=16M -p ProtectProc=invisible "
    "-p CapabilityBoundingSet= -p MemoryMax=512M -p TasksMax=64 "
    "-p ProtectKernelTunables=yes -p ProtectControlGroups=yes -p TimeoutStopSec=2s "
    "-p Restart=on-failure -p RestartSec=1s -p RuntimeMaxSec=15min "
    "-p StandardOutput=null -p StandardError=null /opt/candidate"
)


def ready(guest, previous=b""):
    for _ in range(18):
        code, out = guest.remote("ss -Hlnt 'sport = :8080' | grep -q 127.0.0.1:8080 && "
                                 "systemctl show -p MainPID --value saos-candidate")
        if code == 0 and out.strip() not in (b"", b"0", previous):
            return out.strip()
        if code == 255 or code < 0:
            raise RuntimeError("lost control")
        time.sleep(.5)
    return None


def reboot(guest):
    get_id = "cat /proc/sys/kernel/random/boot_id"
    previous = remote(guest, get_id)
    code, _ = guest.remote("sudo -n systemctl reboot")
    if code not in (0, 255):
        raise RuntimeError("could not reboot")
    deadline = time.monotonic() + 600
    vm.pin_host(guest.work, deadline)
    while time.monotonic() < deadline:
        try:
            code, boot = guest.remote(get_id, timeout=20)
            if code == 0 and boot.strip() and boot.strip() != previous:
                return
        except subprocess.TimeoutExpired:
            pass
        time.sleep(2)
    raise RuntimeError("guest did not reboot")


def transition(guest, command, previous=b""):
    code, _ = guest.remote(command)
    if code == 255 or code < 0:
        raise RuntimeError("lost control")
    return ready(guest, previous) if code == 0 else None


def evaluate(guest, cases, results):
    pid = transition(guest, START)
    for index, case in enumerate(cases):
        action = case.get("action", "http")
        item = dict(index=index, action=action, passed=False)
        results.append(item)
        if not pid:
            break
        if action == "crash":
            pid = transition(guest, "sudo -n systemctl kill -s KILL --kill-whom=main saos-candidate", pid)
            item["passed"] = bool(pid)
        elif action == "reboot":
            reboot(guest)
            pid = transition(guest, START)
            item["passed"] = bool(pid)
        else:
            with forward(guest) as address:
                item.update(check(address, case))
        if not item["passed"]:
            break
