# SPDX-License-Identifier: Apache-2.0
"""Local searchable notes with explicit, rechecked dependencies."""

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from state import database, digest, name, state_dir


def store(db, note):
    key = note.get("storage_key", note["key"])
    db.execute("DELETE FROM idx WHERE key=?", (key,))
    db.execute("INSERT OR REPLACE INTO notes VALUES(?,?,?)",
               (key, note["updated"], json.dumps(note)))
    db.execute("INSERT INTO idx(key,value,tags) VALUES(?,?,?)",
               (key, note["value"], " ".join(note.get("tags", []))))


def setup(db):
    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        migrate(db)


def migrate(db):
    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
        return
    db.execute("CREATE TABLE notes(key TEXT PRIMARY KEY, updated INTEGER, data TEXT)")
    db.execute("CREATE VIRTUAL TABLE idx USING fts5(key,value,tags)")
    # Do this once, atomically. A later forget must not resurrect an old note.
    for path in sorted(state_dir("memory").glob("*.json")):
        note = json.loads(path.read_bytes())
        if name(note["key"]) != path.stem or not isinstance(note["sources"], dict):
            raise ValueError("invalid legacy note")
        store(db, note)
    db.execute("PRAGMA user_version=1")


def git_state(directory):
    def git(*args):
        return subprocess.check_output(["git", "-C", directory, *args],
                                       stderr=subprocess.DEVNULL, timeout=20)
    directory = Path(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\n")))
    commit = git("rev-parse", "--verify", "HEAD").strip().decode()
    changes = hashlib.sha256()
    # Include the index, unstaged contents and untracked (non-ignored) files.
    changes.update(git("ls-files", "-s", "-z"))
    changes.update(git("status", "--porcelain=v1", "-z", "--untracked-files=all"))
    for raw in git("ls-files", "-z", "-m", "-o", "--exclude-standard").split(b"\0"):
        if raw:
            path = directory / os.fsdecode(raw)
            if path.is_symlink():
                content = os.fsencode(os.readlink(path))
            elif path.is_file():
                content = digest(path).encode()
            else:
                content = b"missing"
            changes.update(raw + b"\0" + content + b"\0")
    return {"path": str(directory), "commit": commit, "state": changes.hexdigest()}


def current(note, *, value=False, cache=None):
    if cache is None:
        cache = {}
    changed = []
    for file, saved in note["sources"].items():
        try:
            if ("file", file) not in cache:
                cache["file", file] = digest(Path(file))
            if cache["file", file] == saved:
                continue
        except (OSError, ValueError):
            pass
        changed.append(file)
    if "git" in note:
        provenance = note["git"]
        try:
            key = ("git", provenance["path"])
            if key not in cache:
                cache[key] = git_state(Path(provenance["path"]))
            matches = cache[key] == provenance
        except (subprocess.SubprocessError, OSError, ValueError):
            matches = False
        if not matches:
            changed.append(provenance["path"])
    if "expires" in note and time.time() >= note["expires"]:
        changed.append("ttl")
    note.pop("storage_key", None)
    if changed or not value:
        note.pop("value", None)
    return dict(note, stale=bool(changed), changed=changed)


def memory(args):
    import workspaces
    sid = workspaces.identity(args.space) if args.space else None
    if args.action == "put":
        data = sys.stdin.buffer.read(65537)
        if len(data) > 65536:
            raise ValueError("memory value exceeds 64 KiB")
        now = int(time.time())
        # Retain symlink names to detect a later target switch.
        sources = {str(p.absolute()): digest(p) for p in args.source}
        note = dict(key=name(args.key), updated=now, sources=sources,
                    tags=sorted({name(tag) for tag in args.tag}), value=data.decode())
        if args.ttl is not None:
            if not 1 <= args.ttl <= 315360000:
                raise ValueError("ttl must be 1 to 315360000 seconds")
            note["expires"] = time.time() + args.ttl
        if args.git:
            note["git"] = git_state(args.git.resolve(strict=True))
        if args.receipt:
            path = args.receipt.absolute()
            note["receipt_sha256"] = sources[str(path)] = digest(path)
    with database("memory") as db:
        setup(db)
        if args.action in ("list", "search"):
            if args.action == "search":
                if not args.query.strip() or not 1 <= args.limit <= 100:
                    raise ValueError("supply a search string and limit from 1 to 100")
                query = '"' + args.query.replace('"', '""') + '"'
                rows = db.execute("SELECT data FROM idx JOIN notes USING(key) "
                                  "WHERE idx MATCH ? ORDER BY rank", (query,))
            else:
                rows = db.execute("SELECT data FROM notes ORDER BY key")
            found, cache = [], {}
            # Release the read cursor before filesystem checks and Git commands.
            for row in rows.fetchall():
                item = json.loads(row[0])
                if item.get("space_id") != sid:
                    continue
                if args.tag and args.tag not in item.get("tags", []):
                    continue
                item = current(item, cache=cache)
                if args.action == "search" and item["stale"]:
                    continue
                found.append(item)
                if args.action == "search" and len(found) >= args.limit:
                    break
            return found, 0
        key = name(args.key)
        if sid:
            key = sid + ":" + key
        if args.action == "put":
            if sid:
                note.update(space_id=sid, storage_key=key)
            store(db, note)
            return {"stored": args.key, "sources": sources}, 0
        row = db.execute("SELECT data FROM notes WHERE key=?", (key,)).fetchone()
        if not row:
            raise ValueError("no such memory key")
        if args.action == "forget":
            db.execute("DELETE FROM idx WHERE key=?", (key,))
            db.execute("DELETE FROM notes WHERE key=?", (key,))
            return {"forgotten": args.key}, 0
        item = current(json.loads(row[0]), value=True)
        return item, 3 if item["stale"] else 0


def configure(parser):
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list").add_argument("--tag")
    search = actions.add_parser("search")
    search.add_argument("query")
    search.add_argument("--tag")
    search.add_argument("--limit", type=int, default=20)
    for action in ("get", "forget"):
        actions.add_parser(action).add_argument("key")
    cmd = actions.add_parser("put", help="store UTF-8 from stdin")
    cmd.add_argument("key")
    cmd.add_argument("--source", type=Path, action="append", default=[])
    cmd.add_argument("--git", type=Path, help="track a Git worktree")
    cmd.add_argument("--tag", action="append", default=[])
    cmd.add_argument("--ttl", type=int, help="seconds")
    cmd.add_argument("--receipt", type=Path, help="track a local QA receipt by digest")
    for action in actions.choices.values():
        action.add_argument("--space", "--workspace", type=name, help="scope the note to an Agent Space")
