# SPDX-License-Identifier: Apache-2.0
"""Per-account notes with optional file dependencies. Never a trust store."""

import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path


def state_dir(name):
    root = os.environ.get("SAOS_STATE_DIR") or Path.home() / ".local/state/superagentos"
    folder = Path(root) / name
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def save(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(json.dumps(value, sort_keys=True).encode())
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def digest(path):
    if not path.is_file():
        raise ValueError("source must be a regular file")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path, include_value=False):
    note = json.loads(path.read_bytes())
    changed = []
    for file, saved in note["sources"].items():
        try:
            if digest(Path(file)) == saved:
                continue
        except (OSError, ValueError):
            pass
        changed.append(file)
    if changed or not include_value:
        note.pop("value", None)
    return dict(note, stale=bool(changed), changed=changed)


def memory(args):
    folder = state_dir("memory")
    if args.action == "list":
        notes = []
        for path in sorted(folder.glob("*.json")):
            try:
                notes.append(read(path))
            except FileNotFoundError:
                continue  # concurrently forgotten
        return notes, 0
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", args.key):
        raise ValueError("invalid memory key")
    path = folder / (args.key + ".json")
    if args.action == "forget":
        path.unlink()
        return {"forgotten": args.key}, 0
    if args.action == "put":
        data = sys.stdin.buffer.read(65537)
        if len(data) > 65536:
            raise ValueError("memory value exceeds 64 KiB")
        sources = {str(p.absolute()): digest(p) for p in args.source}
        note = dict(key=args.key, updated=int(time.time()), sources=sources,
                    value=data.decode("utf-8"))
        save(path, note)
        return {"stored": args.key, "sources": sources}, 0
    note = read(path, include_value=True)
    return note, 3 if note["stale"] else 0


def configure(parser):
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list")
    for action in ("get", "forget"):
        cmd = commands.add_parser(action)
        cmd.add_argument("key")
    cmd = commands.add_parser("put", help="store UTF-8 from stdin")
    cmd.add_argument("key")
    cmd.add_argument("--source", type=Path, action="append", default=[],
                     help="track a file by SHA-256, repeat for multiple files")
