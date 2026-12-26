#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""QA-side controller. Only the candidate and each request cross into the VM."""

import argparse
import contextlib
import hashlib
import json
import os
import re
import resource
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vm as transport
import evidence
import service

MAX_IO = 64 * 1024
MAX_ARTIFACT = 32 * 1024 * 1024
MAX_PROJECT = 144 * 1024 * 1024
PROJECT_TOOL = Path(__file__).resolve().with_name("project.py")
CODES = {"pass": 0, "fail": 1, "inconclusive": 2}
DEVNULL = subprocess.DEVNULL


def sha(data):
    return hashlib.sha256(data).hexdigest()


def bounded_file(path, limit):
    if not path.is_file():
        raise ValueError("regular file required")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("file size outside policy")
    return data


def cases(data):
    suite = json.loads(data, object_pairs_hook=service.unique_fields)
    if isinstance(suite, dict):
        return service.validate(suite)
    if not isinstance(suite, list) or not 1 <= len(suite) <= 100:
        raise ValueError("expected 1 to 100 checks")
    for case in suite:
        if not isinstance(case, dict) or case.keys() != {"stdin", "stdout"}:
            raise ValueError("invalid check")
        if not all(isinstance(v, str) and len(v.encode()) <= MAX_IO for v in case.values()):
            raise ValueError("invalid input or expectation")
    return suite


def limit_output(limit=MAX_IO):
    # Bound the controller's temporary file even if the program floods stdout.
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit + 1, limit + 1))


class Guest:
    def __init__(self, work, port, env):
        self.work = work
        self.env = env
        self.port = port
        self.ssh = transport.ssh_args(port)

    def remote(self, command, data=b"", timeout=45, limit=MAX_IO):
        with tempfile.TemporaryFile(dir=self.work) as output:
            proc = subprocess.run([*self.ssh, command], input=data, cwd=self.work,
                                  env=self.env, stdout=output, stderr=DEVNULL,
                                  timeout=timeout, preexec_fn=lambda: limit_output(limit))
            output.seek(0)
            return proc.returncode, output.read()

    def install(self, artifact):
        code, output = self.remote(
            "sudo -n tee /opt/candidate >/dev/null && sudo -n chmod 0555 /opt/candidate "
            "&& sha256sum /opt/candidate", artifact, timeout=120)
        if code or output != f"{sha(artifact)}  /opt/candidate\n".encode():
            raise RuntimeError("delivery failed")

    def install_project(self, artifact):
        self.install(artifact)
        # Treat the ZIP as opaque bytes on the controller. Only the fresh
        # guest parses it, before the dynamic service account starts.
        code, _ = self.remote(
            "set -e; sudo -n install -d -m 0755 -o agent /opt/saos-app; "
            "(ulimit -v 524288; timeout 90 python3 -I - install); "
            "sudo -n chown -R root:root /opt/saos-app; "
            "sudo -n unlink /opt/candidate; "
            "printf '%s\\n' '#!/bin/sh' 'exec /opt/saos-app/tree/candidate \"$@\"' | "
            "sudo -n tee /opt/candidate >/dev/null; sudo -n chmod 0555 /opt/candidate",
            PROJECT_TOOL.read_bytes(), timeout=120)
        if code:
            raise RuntimeError("application installation failed")

    def evaluate(self, data):
        # Losing the local SSH writer on a flood does not stop the guest
        # unit. Never submit the next input before PID 1 confirms removal.
        try:
            return self._case(data)
        finally:
            code, remaining = self.remote(
                "sudo -n systemctl stop saos-case.service 2>/dev/null || :; "
                "sudo -n systemctl reset-failed saos-case.service 2>/dev/null || :; "
                "systemctl list-units --plain --no-legend --all --no-pager saos-case.service")
            if code or remaining.strip():
                raise RuntimeError("case cleanup could not be confirmed")

    def _case(self, data):
        # Each case starts a transient unit with no access to the QA account.
        code, output = self.remote(
            "sudo -n systemd-run --quiet --unit=saos-case --wait --pipe --collect --service-type=exec "
            "-p DynamicUser=yes -p PrivateNetwork=yes -p NoNewPrivileges=yes "
            "-p PrivateIPC=yes -p PrivateDevices=yes -p ProtectProc=invisible "
            "-p ProtectHome=yes -p ProtectKernelTunables=yes -p ProtectControlGroups=yes "
            "-p CapabilityBoundingSet= -p TemporaryFileSystem=/dev/shm:mode=1777,size=16M "
            "-p RuntimeMaxSec=15s -p TimeoutStopSec=2s -p MemoryMax=512M -p TasksMax=64 "
            # Reserve SSH status 255 for the transport. The shell is outside
            # the candidate's unit and never interprets its output.
            "/opt/candidate; rc=$?; if [ \"$rc\" = 255 ]; then exit 254; fi; exit \"$rc\"", data)
        if len(output) > MAX_IO:
            return 1, output
        if code == 255 or code < 0:
            raise RuntimeError("transport failure")
        return code, output


@contextlib.contextmanager
def machine(args):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        env = {k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH", "QEMU_MODULE_DIR")
               if k in os.environ}
        env["HOME"] = str(work)
        seed = Path(__file__).resolve().with_name("seed.py")
        for cmd in (["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", "id"],
                    [sys.executable, "-I", seed, "id.pub", "--output", "seed.iso"]):
            subprocess.run(cmd, cwd=work, env=env, check=True, stdout=DEVNULL,
                           stderr=DEVNULL, timeout=30)
        disk = args.iso.suffix == ".qcow2"
        if disk:
            subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2",
                            "-b", args.iso.resolve(strict=True), "instance.qcow2"],
                           cwd=work, env=env, check=True, stdout=DEVNULL, stderr=DEVNULL, timeout=30)
        else:
            (work / "os.iso").symlink_to(args.iso.resolve(strict=True))
        cmd = transport.vm_args(args.arch, work, live=not disk, restricted=True)
        if disk:
            cmd.extend(["-uuid", str(uuid.uuid4())])
        proc = subprocess.Popen(cmd, cwd=work, env=env, stdin=DEVNULL, stdout=DEVNULL,
                                stderr=DEVNULL)
        try:
            deadline = time.monotonic() + 600
            while not (work / "monitor").exists():
                if proc.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("QEMU startup failed")
                time.sleep(.2)
            transport.pin_host(work, deadline)
            guest = Guest(work, transport.endpoint(work), env)
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    probe = "! grep" if disk else "grep"
                    code, _ = guest.remote(probe + " -qw boot=live /proc/cmdline && sudo -n true")
                    if code == 0 and proc.poll() is None:
                        break
                except subprocess.TimeoutExpired:
                    pass
                time.sleep(2)
            else:
                raise RuntimeError("boot failed")
            (work / "seed.iso").unlink(missing_ok=True)
            yield guest
        finally:
            proc.kill()
            proc.wait()


def verify(args, record):
    record["phase"] = "suite"
    raw = bounded_file(args.suite, 4 * 1024 * 1024)
    record["suite_sha256"] = sha(raw)
    suite = cases(raw)
    record["phase"] = "artifact"
    record["format"] = args.format
    artifact = bounded_file(args.artifact, MAX_PROJECT if args.format == "project" else MAX_ARTIFACT)
    record["artifact_sha256"] = sha(artifact)
    if args.sha256.lower() != record["artifact_sha256"]:
        raise ValueError("wrong artifact")
    record["phase"] = "image"
    if not args.iso.is_file():
        raise ValueError("missing image")
    with args.iso.open("rb") as image:
        record["image_sha256"] = hashlib.file_digest(image, "sha256").hexdigest()
    if args.iso_sha256.lower() != record["image_sha256"]:
        raise ValueError("wrong image")
    http = isinstance(suite, dict)
    if http and args.iso.suffix != ".qcow2":
        raise ValueError("HTTP QA requires a clean QCOW2 template")
    record["adapter"] = "http" if http else "cli"
    record["check_count"] = len(suite["checks"] if http else suite)
    if args.revision:
        if not re.fullmatch("[0-9a-f]{40,64}", args.revision):
            raise ValueError("invalid revision")
        record["revision"] = args.revision
    if args.topic is not None:
        record["phase"] = "budget"
        record["attempt"] = evidence.reserve(args.evidence, args.topic, args.attempts)
    record["phase"] = "boot"
    with machine(args) as vm:
        record["phase"] = "delivery"
        if args.format == "project":
            vm.install_project(artifact)
        else:
            vm.install(artifact)
        record["phase"] = "checks"
        record["checks"] = []
        if http:
            service.evaluate(vm, suite["checks"], record["checks"])
        else:
            for index, case in enumerate(suite):
                code, actual = vm.evaluate(case["stdin"].encode())
                passed = code == 0 and actual == case["stdout"].encode()
                record["checks"].append(dict(index=index, passed=passed, exit=code,
                                             stdout_sha256=sha(actual)))
    if len(record["checks"]) != record["check_count"]:
        if not record["checks"] or record["checks"][-1]["passed"]:
            raise RuntimeError("verification stopped without a result")
    record["phase"] = "finished"
    return "pass" if all(check["passed"] for check in record["checks"]) else "fail"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso", "--image", type=Path, required=True)
    parser.add_argument("--format", choices=("project","executable"), default="executable")
    parser.add_argument("--sign-key", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--topic")
    parser.add_argument("--attempts", type=int, default=3)
    for name in ("artifact", "suite", "evidence"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--sha256", required=True, help="expected artifact SHA-256")
    parser.add_argument("--iso-sha256", "--image-sha256", required=True)
    parser.add_argument("--arch", required=True, choices=("amd64", "arm64"))
    args = parser.parse_args()
    os.umask(0o077)
    record = dict(phase="init", schema=1, id=uuid.uuid4().hex, arch=args.arch, started=int(time.time()))
    try:
        verdict = verify(args, record)
    except (OSError, ValueError, RuntimeError, TypeError, RecursionError, AttributeError,
            subprocess.SubprocessError, sqlite3.Error) as exc:
        record["error"] = type(exc).__name__
        verdict = "inconclusive"
    record.update(verdict=verdict, finished=int(time.time()))
    try:
        args.evidence.mkdir(mode=0o700, parents=True, exist_ok=True)
        if args.sign_key and record["phase"] == "finished":
            try:
                evidence.sign(record, args.evidence / (record["id"] + ".intoto.json"), args.sign_key)
            except (OSError, ValueError, subprocess.SubprocessError):
                verdict = "inconclusive"
                record.update(verdict=verdict, phase="signing")
        with (args.evidence / (record["id"] + ".json")).open("x") as report:
            json.dump(record, report, sort_keys=True)
            report.flush()
            os.fsync(report.fileno())
    except (OSError, ValueError, subprocess.SubprocessError):
        verdict = "inconclusive"
    # Deliberately omit all case details, internal errors and policy identifiers.
    print(json.dumps(dict(id=record["id"], artifact_sha256=record.get("artifact_sha256"),
                          verdict=verdict)))
    return CODES[verdict]


if __name__ == "__main__":
    sys.exit(main())
