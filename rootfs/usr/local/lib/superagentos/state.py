# SPDX-License-Identifier: Apache-2.0
"""Per-operator storage. The guest is not a trusted evidence store."""

import codecs
import contextlib
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
from pathlib import Path


# Set by the CLI before switching to a private mask for service metadata.
caller_umask = -1


def text_page(stream, data):
    """End a page between characters. A single code point may need up to four bytes."""
    while stream.tell() < os.fstat(stream.fileno()).st_size and data:
        text, consumed = codecs.utf_8_decode(data, "replace", False)
        if consumed:
            stream.seek(consumed - len(data), 1)
            return text
        extra = stream.read(1)
        if not extra:
            break
        data += extra
    return data.decode(errors="replace")


def storage():
    return Path(os.environ.get("SAOS_STATE_DIR") or Path.home() / ".local/state/superagentos")


def state_dir(name=""):
    root = storage()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = root / name
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder.absolute()


def identifier(value):
    if not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("invalid run ID")
    return value


def name(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", value):
        raise ValueError("invalid name")
    return value


def flush_directory(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(json.dumps(value, sort_keys=True).encode())
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
            flush_directory(path.parent)
        finally:
            Path(f.name).unlink(missing_ok=True)


def digest(path):
    if not path.is_file():
        raise ValueError("source must be a regular file")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


@contextlib.contextmanager
def database(kind):
    path = state_dir() / (kind + ".sqlite3")
    path.touch(mode=0o600, exist_ok=True)
    with contextlib.closing(sqlite3.connect(path, timeout=15)) as conn:
        conn.row_factory = sqlite3.Row
        # Journal mode changes take an exclusive SQLite lock on a new DB.
        with path.with_suffix(".init").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        with conn:
            yield conn


def event(run, action, **fields):
    item = {"time_ns": time.time_ns(), "run": identifier(run), "event": action, **fields}
    data = json.dumps(item, separators=(",", ":")).encode() + b"\n"
    path = state_dir("traces") / (run + ".jsonl")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        if os.write(fd, data) != len(data):
            raise OSError("short event write")
    finally:
        os.close(fd)
