#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Produce an enrollment ISO containing only the public part of one key."""

import argparse
import base64
import binascii
import subprocess
import tempfile
from pathlib import Path


def public_key(data: bytes) -> bytes:
    lines = data.strip().splitlines()
    if len(lines) != 1:
        raise ValueError("Expected one Ed25519 public key")
    fields = lines[0].split()
    if len(fields) < 2 or fields[0] != b"ssh-ed25519":
        raise ValueError("Use an OpenSSH Ed25519 .pub file without options")
    blob = base64.b64decode(fields[1], validate=True)
    if len(blob) != 51 or blob[:19] != b"\0\0\0\x0bssh-ed25519\0\0\0\x20":
        raise ValueError("Invalid Ed25519 key")
    return b"ssh-ed25519 " + base64.b64encode(blob) + b"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key", type=Path)
    parser.add_argument("--output", type=Path, default=Path("out/seed.iso"))
    args = parser.parse_args()
    try:
        key = public_key(args.key.read_bytes())
    except (ValueError, binascii.Error, OSError) as exc:
        parser.error(str(exc))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as folder:
        source = Path(folder) / "seed"
        source.mkdir()
        (source / "agent.pub").write_bytes(key)
        image = Path(folder) / "seed.iso"
        subprocess.run(
            ["xorriso", "-as", "mkisofs", "-quiet", "-r", "-J", "-V",
             "SAOS_SEED", "-o", image, source],
            check=True,
        )
        image.replace(args.output)


if __name__ == "__main__":
    main()
