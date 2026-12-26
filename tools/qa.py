#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""QA-side controller. Only the candidate and each request cross into the VM."""

import argparse
import contextlib
import hashlib
import json
import os
import resource
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

MAX_IO = 64 * 1024
MAX_ARTIFACT = 32 * 1024 * 1024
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


def unique_fields(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("duplicate field")
    return obj


def cases(data):
    suite = json.loads(data, object_pairs_hook=unique_fields)
    if not isinstance(suite, list) or not 1 <= len(suite) <= 100:
        raise ValueError("expected 1 to 100 checks")
    for case in suite:
        if not isinstance(case, dict) or case.keys() != {"stdin", "stdout"}:
            raise ValueError("invalid check")
        if not all(isinstance(v, str) and len(v.encode()) <= MAX_IO for v in case.values()):
            raise ValueError("invalid input or expectation")
    return suite


def vm_args(arch, iso, work, port):
    if arch == "amd64":
        emulator, machine = "qemu-system-x86_64", "q35"
        firmware = Path(os.getenv("OVMF_DIR", "/usr/share/OVMF"))
        code, nvram = firmware / "OVMF_CODE_4M.fd", firmware / "OVMF_VARS_4M.fd"
    else:
        emulator, machine = "qemu-system-aarch64", "virt"
        firmware = Path(os.getenv("AAVMF_DIR", "/usr/share/AAVMF"))
        code, nvram = firmware / "AAVMF_CODE.fd", firmware / "AAVMF_VARS.fd"
    shutil.copyfile(nvram, work / "vars.fd")
    # A fixed relative name prevents QEMU interpreting a path as drive options.
    (work / "os.iso").symlink_to(iso.resolve(strict=True))
    native = {"amd64": "x86_64", "arm64": "aarch64"}[arch] == os.uname().machine
    accel = ["-accel", "kvm", "-cpu", "host"] if native and os.access(
        "/dev/kvm", os.W_OK) else ["-accel", "tcg", "-cpu", "max"]
    if os.getenv("QEMU_DATA"):
        accel.extend(["-L", os.environ["QEMU_DATA"]])
    return [
        emulator, "-machine", machine, *accel, "-m", "3072", "-smp", "2",
        "-display", "none", "-monitor", "none", "-serial", "none", "-vga", "none",
        "-no-reboot", "-drive", f"if=pflash,format=raw,readonly=on,file={code}",
        "-drive", "if=pflash,format=raw,file=vars.fd",
        "-device", "virtio-scsi-pci,id=scsi",
        "-drive", "if=none,id=live,format=raw,media=cdrom,readonly=on,file=os.iso",
        "-device", "scsi-cd,drive=live,bus=scsi.0,bootindex=1",
        "-drive", "if=none,id=seed,format=raw,media=cdrom,readonly=on,file=seed.iso",
        "-device", "scsi-cd,drive=seed,bus=scsi.0",
        "-nic", f"user,model=virtio-net-pci,restrict=on,hostfwd=tcp:127.0.0.1:{port}-:22",
    ]


def limit_output():
    # Bound the controller's temporary file even if the program floods stdout.
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_IO + 1, MAX_IO + 1))


class Guest:
    def __init__(self, work, port, env):
        self.work = work
        self.env = env
        self.ssh = [
            "ssh", "-T", "-F", "/dev/null", "-i", "id", "-p", str(port),
            "-o", "IdentityAgent=none", "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
            "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=accept-new",
            "-o", "UserKnownHostsFile=known", "-o", "ClearAllForwardings=yes",
            "agent@127.0.0.1",
        ]

    def remote(self, command, data=b"", timeout=45):
        with tempfile.TemporaryFile(dir=self.work) as output:
            proc = subprocess.run([*self.ssh, command], input=data, cwd=self.work,
                                  env=self.env, stdout=output, stderr=DEVNULL,
                                  timeout=timeout, preexec_fn=limit_output)
            output.seek(0)
            return proc.returncode, output.read()

    def install(self, artifact):
        code, output = self.remote(
            "sudo -n tee /opt/candidate >/dev/null && sudo -n chmod 0555 /opt/candidate "
            "&& sha256sum /opt/candidate", artifact, timeout=120)
        if code or output != f"{sha(artifact)}  /opt/candidate\n".encode():
            raise RuntimeError("delivery failed")

    def evaluate(self, data):
        # Each case starts a transient unit with no access to the QA account.
        code, output = self.remote(
            "sudo -n systemd-run --quiet --wait --pipe --collect --service-type=exec "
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
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        guest = Guest(work, port, env)
        cmd = vm_args(args.arch, args.iso, work, port)
        proc = subprocess.Popen(cmd, cwd=work, env=env, stdin=DEVNULL, stdout=DEVNULL,
                                stderr=DEVNULL)
        try:
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    code, _ = guest.remote("grep -qw boot=live /proc/cmdline && sudo -n true")
                    if code == 0 and proc.poll() is None:
                        break
                except subprocess.TimeoutExpired:
                    pass
                time.sleep(2)
            else:
                raise RuntimeError("boot failed")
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
    artifact = bounded_file(args.artifact, MAX_ARTIFACT)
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
    record["phase"] = "boot"
    with machine(args) as vm:
        record["phase"] = "delivery"
        vm.install(artifact)
        record["phase"] = "checks"
        record["checks"] = []
        for index, case in enumerate(suite):
            code, actual = vm.evaluate(case["stdin"].encode())
            passed = code == 0 and actual == case["stdout"].encode()
            record["checks"].append(dict(index=index, passed=passed, exit=code,
                                         stdout_sha256=sha(actual)))
    record["phase"] = "finished"
    return "pass" if all(check["passed"] for check in record["checks"]) else "fail"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("artifact", "suite", "iso", "evidence"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--sha256", required=True, help="expected artifact SHA-256")
    parser.add_argument("--iso-sha256", required=True, help="independently trusted ISO SHA-256")
    parser.add_argument("--arch", required=True, choices=("amd64", "arm64"))
    args = parser.parse_args()
    os.umask(0o077)
    record = dict(schema=1, id=uuid.uuid4().hex, arch=args.arch, started=int(time.time()))
    try:
        verdict = verify(args, record)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        record["error"] = type(exc).__name__
        verdict = "inconclusive"
    record.update(verdict=verdict, finished=int(time.time()))
    try:
        args.evidence.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (args.evidence / (record["id"] + ".json")).open("x") as report:
            json.dump(record, report, sort_keys=True)
            report.flush()
            os.fsync(report.fileno())
    except OSError:
        verdict = "inconclusive"
    # Deliberately omit all case details, internal errors and policy identifiers.
    print(json.dumps(dict(id=record["id"], artifact_sha256=record.get("artifact_sha256"),
                          verdict=verdict)))
    return CODES[verdict]


if __name__ == "__main__":
    sys.exit(main())
