# SPDX-License-Identifier: Apache-2.0
"""Common Linux QEMU transport for the private controller and VM launcher."""

import base64
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import time
from pathlib import Path


def qmp(work, command, **args):
    """One QMP command on the private, per-instance monitor."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        # UNIX socket paths are limited to 108 bytes, including in long CI paths.
        fd = os.open(work, os.O_DIRECTORY)
        try:
            sock.connect(f"/proc/self/fd/{fd}/monitor")
        finally:
            os.close(fd)
        with sock.makefile("rb") as r:
            if "QMP" not in json.loads(r.readline()):
                raise RuntimeError("unexpected monitor greeting")
            for request in ({"execute": "qmp_capabilities"},
                            {"execute": command, "arguments": args}):
                sock.sendall(json.dumps(request).encode() + b"\n")
                while True:
                    response = json.loads(r.readline())
                    if "event" not in response:
                        break
                if "error" in response:
                    raise RuntimeError(response["error"]["desc"])
            return response["return"]


@contextlib.contextmanager
def wall_timeout(seconds):
    """Total deadline on the main thread of a single-request Linux controller."""
    def expired(*_):
        raise TimeoutError("request deadline exceeded")

    if signal.getitimer(signal.ITIMER_REAL)[0]:
        raise RuntimeError("deadline already active")
    previous = signal.signal(signal.SIGALRM, expired)
    try:
        signal.setitimer(signal.ITIMER_REAL, seconds)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def endpoint(work):
    info = qmp(work, "human-monitor-command", **{"command-line": "info usernet"})
    match = re.search(r"TCP\[HOST_FORWARD\]\s+\d+\s+127\.0\.0\.1\s+(\d+)\s+\S+\s+22\b", info)
    if not match:
        raise RuntimeError("missing loopback SSH forwarding")
    return int(match[1])


def pin_host(work, deadline, *, diagnostic=False):
    """Use the console of this specific guest, never trust a network first use."""
    buf = b""
    while time.monotonic() < deadline:
        chunk = qmp(work, "ringbuf-read", device="console", size=65536, format="base64")
        buf = buf[-16384:] + base64.b64decode(chunk)
        if diagnostic and chunk:
            (work / "boot.log").write_bytes(buf[-16384:])
            if re.search(rb"Failed to start [^\r\n]{0,128}saos-enroll", buf):
                raise RuntimeError("guest enrollment failed, see boot.log")
        match = re.search(rb"SAOS_HOST_KEY (ssh-ed25519 [A-Za-z0-9+/]{68})\r*\n", buf)
        if match:
            entry = b"saos-instance " + match[1] + b"\n"
            known = work / "known"
            if known.exists():
                if known.read_bytes() != entry:
                    raise RuntimeError("instance host key changed")
            else:
                with known.open("xb") as f:
                    f.write(entry)
            return
        if len(chunk) < 1024:
            time.sleep(1)
    raise TimeoutError("no enrollment key on serial console")


def ssh_args(port, *, forward=False, interactive=False):
    return ["ssh", "-t" if interactive else "-T", "-F", "/dev/null", "-i", "id", "-p", str(port),
            "-o", "IdentityAgent=none", "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
            "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=yes",
            "-o", "HostKeyAlias=saos-instance", "-o", "GlobalKnownHostsFile=/dev/null",
            "-o", "UserKnownHostsFile=known", "-o", "ClearAllForwardings=" + ("no" if forward else "yes"),
            "agent@127.0.0.1"]


def vm_args(arch, work, *, live=False, restricted=False, cid=None):
    if arch == "amd64":
        emulator, machine = "qemu-system-x86_64", "q35"
        firmware = Path(os.getenv("OVMF_DIR", "/usr/share/OVMF"))
        code, nvram = firmware / "OVMF_CODE_4M.fd", firmware / "OVMF_VARS_4M.fd"
    else:
        emulator, machine = "qemu-system-aarch64", "virt"
        firmware = Path(os.getenv("AAVMF_DIR", "/usr/share/AAVMF"))
        code, nvram = firmware / "AAVMF_CODE.fd", firmware / "AAVMF_VARS.fd"
    if not (work / "vars.fd").exists():
        shutil.copyfile(nvram, work / "vars.fd")
    native = {"amd64": "x86_64", "arm64": "aarch64"}[arch] == os.uname().machine
    tcg = "tcg,thread=single" if live and arch == "arm64" else "tcg"
    accel = ["-accel", tcg, "-cpu", "max"]
    if native and os.access("/dev/kvm", os.W_OK):
        accel = ["-accel", "kvm"] + accel
    if os.getenv("QEMU_DATA"):
        accel.extend(["-L", os.environ["QEMU_DATA"]])
    restrict = "restrict=on,ipv6=off," if live or restricted else ""
    cmd = [
        emulator, "-machine", machine, *accel, "-m", "3072", "-smp", "2", "-device", "virtio-rng-pci",
        "-display", "none", "-monitor", "none", "-vga", "none",
        "-qmp", "unix:monitor,server=on,wait=off",
        "-chardev", "ringbuf,id=console,size=262144", "-serial", "chardev:console",
        "-drive", f"if=pflash,format=raw,readonly=on,file={code}",
        "-drive", "if=pflash,format=raw,file=vars.fd",
        "-netdev", f"user,id=net0,{restrict}hostfwd=tcp:127.0.0.1:0-:22",
        "-device", "virtio-net-pci,netdev=net0,romfile=",
        "-device", "virtio-scsi-pci,id=scsi",
    ]
    if cid is not None:
        if not 3 <= cid <= 4294967294:
            raise ValueError("invalid VSOCK guest CID")
        cmd += ["-device", f"vhost-vsock-pci,guest-cid={cid}"]
    if live:
        cmd += ["-no-reboot", "-drive", "if=none,id=live,format=raw,media=cdrom,readonly=on,file=os.iso",
                "-device", "scsi-cd,drive=live,bus=scsi.0,bootindex=1"]
    else:
        cmd += ["-drive", "if=none,id=disk,format=qcow2,file=instance.qcow2",
                "-device", "virtio-blk-pci,drive=disk,serial=SAOS-INSTANCE,bootindex=1"]
    if live or (work / "seed.iso").is_file():
        cmd += ["-drive", "if=none,id=seed,format=raw,media=cdrom,readonly=on,file=seed.iso",
                "-device", "scsi-cd,drive=seed,bus=scsi.0"]
    return cmd
