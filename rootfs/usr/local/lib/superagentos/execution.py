# SPDX-License-Identifier: Apache-2.0
"""Bounded direct execution, local logs and page reads."""

import argparse
import itertools
import json
import os
import selectors
import shutil
import signal
import subprocess
import sys
import time
import uuid
from contextlib import ExitStack
from pathlib import Path

import state
import workspaces
from state import event, identifier, save, state_dir


def log_dir(run):
    return state_dir("commands") / identifier(run)


def capture(argv, cwd, folder, timeout, limit):
    """Keep draining after a limit. Never wait indefinitely for inherited FDs."""
    deadline = time.monotonic() + timeout
    sizes = {"stdout": 0, "stderr": 0}
    with ExitStack() as stack:
        sel = stack.enter_context(selectors.DefaultSelector())
        logs = {key: stack.enter_context((folder / key).open("xb")) for key in sizes}
        proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True, bufsize=0, umask=state.caller_umask)
        timed_out = False
        try:
            for key in sizes:
                pipe = stack.enter_context(getattr(proc, key))
                sel.register(pipe, selectors.EVENT_READ, key)
            while True:
                exited = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                if exited and not sel.get_map():
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                for entry, _ in sel.select(min(remaining, 0.05)):
                    data = os.read(entry.fd, 65536)
                    if not data:
                        sel.unregister(entry.fd)
                        continue
                    key = entry.data
                    logs[key].write(data[:max(0, limit - sizes[key])])
                    sizes[key] += len(data)
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            _, status, usage = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
    return dict(pid=proc.pid, timed_out=timed_out, exit_code=proc.returncode,
                peak_rss_kib=usage.ru_maxrss, bytes=sizes,
                log_truncated={k: v > limit for k, v in sizes.items()})


def execute(args):
    argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    if not argv or not (1 <= args.timeout <= 86400 and 0 <= args.inline <= 65536
                        and 1 <= args.log_limit <= 64 * 1024**2):
        raise ValueError("expected a command and valid execution limits")
    sid = workspaces.identity(args.workspace) if args.workspace else None
    cwd = workspaces.workspace(args.workspace) if args.workspace else args.cwd.resolve(strict=True)
    before = workspaces.scan(cwd) if args.track else None
    run = uuid.uuid4().hex
    folder = log_dir(run)
    folder.mkdir(mode=0o700)
    event(run, "exec.start", timeout=args.timeout)
    start = time.monotonic()
    try:
        record = capture(argv, cwd, folder, args.timeout, args.log_limit)
    except OSError:
        event(run, "exec.error")
        raise
    record.update(run=run, duration_ms=round((time.monotonic() - start) * 1000))
    if sid:
        record["space_id"] = sid
    event(run, "exec.end", **{k: v for k, v in record.items() if k != "run"})
    if before is not None:
        try:
            diff = workspaces.changes(before, workspaces.scan(cwd))
        except (ValueError, OSError) as exc:
            record["tracking_error"] = str(exc)
        else:
            save(folder / "changes.json", diff)
            record["files_changed"] = {key: paths[:32] for key, paths in diff.items()}
            record["change_count"] = sum(map(len, diff.values()))
    save(folder / "receipt.json", record)
    if sid:
        workspaces.remember_command(sid, record)
    for key in record["bytes"]:
        with (folder / key).open("rb") as log:
            record[key] = state.text_page(log, log.read(args.inline))
    record["inline_truncated"] = any(n > min(args.inline, args.log_limit)
                                     for n in record["bytes"].values())
    code = 124 if record["timed_out"] else record["exit_code"]
    return record, code if code >= 0 else 128 - code


def output(args):
    folder = log_dir(args.run)
    record = json.loads((folder / "receipt.json").read_bytes())
    if args.stream == "receipt":
        return record, 0
    if args.stream == "changes":
        return json.loads((folder / "changes.json").read_bytes()), 0
    if not 0 <= args.offset <= 2**63-1 or not 1 <= args.limit <= 65536:
        raise ValueError("invalid offset or page size")
    start, end = 1, sys.maxsize
    if args.lines:
        start, end = map(int, args.lines.split(":"))
        if args.offset or not 1 <= start <= end:
            raise ValueError("use inclusive lines A:B without a byte offset")
    buf = bytearray()
    with (folder / args.stream).open("rb") as log:
        log.seek(min(args.offset, os.fstat(log.fileno()).st_size))
        if args.lines or args.grep is not None:
            needle = (args.grep or "").encode()
            # A cursor can point into an already matched line. Recover its
            # beginning to evaluate the filter against the entire logical line.
            if needle and 0 < args.offset < os.fstat(log.fileno()).st_size:
                pos = args.offset
                while pos:
                    start_pos = max(0, pos - 65536)
                    log.seek(start_pos)
                    newline = log.read(pos - start_pos).rfind(b"\n")
                    if newline >= 0:
                        pos = start_pos + newline + 1
                        break
                    pos = start_pos
                log.seek(pos)
            # Stop at the requested line without consuming the next page.
            for number, line in enumerate(itertools.islice(log, min(end, sys.maxsize)), start=1):
                if number >= start and needle in line:
                    skip = max(0, args.offset - (log.tell() - len(line)))
                    line = line[skip:]
                    consumed = min(len(line), args.limit - len(buf))
                    buf.extend(line[:consumed])
                    if len(buf) == args.limit:
                        log.seek(consumed - len(line), 1)
                        break
        else:
            buf.extend(log.read(args.limit))
        data = state.text_page(log, buf)
        next_offset = log.tell() if log.tell() < os.fstat(log.fileno()).st_size else None
    return {"data": data, "next_offset": next_offset,
            "log_truncated": record["log_truncated"][args.stream]}, 0


def export(args):
    with (state_dir("traces") / (identifier(args.run) + ".jsonl")).open("r") as data:
        for line in data:
            print(json.dumps(json.loads(line)))
    return None, 0


def prune(args):
    if args.older_than_days < 0:
        raise ValueError("expected nonnegative age")
    cutoff = time.time() - args.older_than_days * 86400
    selected = []
    with workspaces.usage(exclusive=args.confirm):
        base = state_dir("commands").resolve(strict=True)
        for folder in sorted(base.iterdir()):
            if len(folder.name) != 32 or any(c not in "0123456789abcdef" for c in folder.name):
                continue
            receipt = folder / "receipt.json"
            if folder.is_symlink() or receipt.is_symlink() or not receipt.is_file():
                continue
            if args.older_than_days and receipt.stat().st_mtime >= cutoff:
                continue
            workspaces.removable(folder, base)
            selected.append(folder.name)
        if args.confirm:
            for run in selected:
                shutil.rmtree(base / run)
            state.flush_directory(base)
    return {"runs": selected, "deleted": args.confirm}, 0


def configure(commands):
    logs = commands.add_parser("logs").add_subparsers(dest="action", required=True)
    prune_cmd = logs.add_parser("prune")
    prune_cmd.add_argument("--older-than-days", type=int, required=True)
    prune_cmd.add_argument("--confirm", action="store_true")
    cmd = commands.add_parser("exec")
    place = cmd.add_mutually_exclusive_group()
    place.add_argument("--space", "--workspace", dest="workspace")
    place.add_argument("--cwd", type=Path, default=Path.cwd())
    cmd.add_argument("--track", action="store_true")
    cmd.add_argument("--timeout", type=int, default=300)
    cmd.add_argument("--inline", type=int, default=4096)
    cmd.add_argument("--log-limit", type=int, default=8 * 1024**2)
    cmd.add_argument("argv", nargs=argparse.REMAINDER)
    out = commands.add_parser("output")
    out.add_argument("run")
    out.add_argument("--stream", choices=("stdout", "stderr", "receipt", "changes"), default="stdout")
    out.add_argument("--limit", type=int, default=16384)
    out.add_argument("--offset", type=int, default=0)
    out.add_argument("--lines")
    out.add_argument("--grep")
    trace = commands.add_parser("trace").add_subparsers(dest="action", required=True)
    trace.add_parser("export").add_argument("run")
