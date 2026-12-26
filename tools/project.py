#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package an offline application tree. Unpack only in the execution VM."""

import os
from pathlib import Path
import stat
import sys
import zipfile

MAX_FILES = 8192
MAX_BYTES = 128 * 1024**2


def validate(path):
    if ("\\" in path or len(path.encode()) > 1024 or len(path.split("/")) > 32
            or any(ord(c) < 32 for c in path)
            or any(part in ("", ".", "..") for part in path.split("/"))):
        raise ValueError("invalid application path")


def pack(root, output):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("expected a directory")
    files = []
    total = 0
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("links are unsupported")
        if path.is_dir():
            continue
        name = path.relative_to(root).as_posix()
        validate(name)
        if not path.is_file():
            raise ValueError("expected a regular file")
        total += path.stat().st_size
        if len(files) >= MAX_FILES or total > MAX_BYTES:
            raise ValueError("application exceeds policy")
        files.append(name)
    if "candidate" not in files or not (root/"candidate").stat().st_mode & 0o111:
        raise ValueError("expected executable candidate")
    with zipfile.ZipFile(output, "w", allowZip64=False) as archive:
        for name in sorted(files):
            path = root/name
            info = zipfile.ZipInfo(name)
            mode = 0o555 if path.stat().st_mode & 0o111 else 0o444
            info.external_attr = (stat.S_IFREG | mode) << 16
            archive.writestr(info, path.read_bytes())


def unpack(source, target):
    previous = os.umask(0o022)
    try:
        _unpack(source, target)
    finally:
        os.umask(previous)


def _unpack(source, target):
    # No extractall, archive-controlled ownership, special modes or links.
    target.mkdir(mode=0o755)
    seen = set()
    total = 0
    with zipfile.ZipFile(source) as archive:
        if len(archive.infolist()) > MAX_FILES:
            raise ValueError("too many application files")
        for info in archive.infolist():
            name = info.orig_filename
            validate(name)
            mode = info.external_attr >> 16
            total += info.file_size
            if (name in seen or name != info.filename or not stat.S_ISREG(mode)
                    or info.compress_type != zipfile.ZIP_STORED or info.flag_bits & 1
                    or info.file_size != info.compress_size or total > MAX_BYTES):
                raise ValueError("unsupported application entry")
            seen.add(name)
            path = target/name
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as src, path.open("xb") as out:
                while block := src.read(1024 * 1024):
                    out.write(block)
                if out.tell() != info.file_size:
                    raise ValueError("short application entry")
            path.chmod(0o555 if mode & 0o111 else 0o444)
    if "candidate" not in seen or not (target/"candidate").stat().st_mode & 0o111:
        raise ValueError("missing executable candidate")


if __name__ == "__main__":
    os.umask(0o022)
    if sys.argv[1:] == ["install"]:
        unpack(Path("/opt/candidate"), Path("/opt/saos-app/tree"))
    elif len(sys.argv) == 3 and sys.argv[1] == "pack":
        pack(Path(sys.argv[2]), sys.stdout.buffer)
    else:
        sys.exit("usage: project.py pack DIRECTORY")
