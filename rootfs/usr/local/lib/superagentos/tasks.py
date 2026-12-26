# SPDX-License-Identifier: Apache-2.0
"""Bounded recursive delegation to an operator-selected executable."""

import argparse
import asyncio
import json
import os
import fcntl
import signal
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import state
import workspaces
from state import database, digest, event, flush_directory, identifier, name, state_dir


MAX_REPLY = 64 * 1024


async def invoke(worker, request, cwd):
    """One invocation, one JSON reply. Never execute a command from a reply."""
    # A join can exceed pipe capacity. A private input file avoids coupling
    # input delivery to the order in which a worker reads and writes.
    with tempfile.TemporaryFile() as data:
        data.write(json.dumps(request).encode() + b"\n")
        data.seek(0)
        proc = subprocess.Popen([worker], stdin=data, stdout=subprocess.PIPE,
                                start_new_session=True, cwd=cwd, umask=state.caller_umask)
    transport = None
    try:
        reader = asyncio.StreamReader()
        transport, _ = await asyncio.get_running_loop().connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(reader), proc.stdout)
        try:
            await reader.readexactly(MAX_REPLY + 1)
            raise ValueError("worker reply exceeds 64 KiB")
        except asyncio.IncompleteReadError as exc:
            reply = exc.partial
        # Keep the group leader unreaped until cleanup to pin its PID.
        while not os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
            await asyncio.sleep(0.02)
    finally:
        # Detached descendants may still hold a writer. Never wait for EOF here.
        if transport is not None:
            transport.close()
        else:
            proc.stdout.close()
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=2)
    if proc.returncode:
        raise ValueError("worker exited unsuccessfully")
    try:
        response = json.loads(reply)
    except (ValueError, RecursionError):
        raise ValueError("invalid worker JSON") from None
    if not isinstance(response, dict):
        raise ValueError("expected a worker object")
    return response


def valid_goal(value):
    return isinstance(value, str) and value.strip() and len(value) <= 4096


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, meta TEXT);
        CREATE TABLE IF NOT EXISTS nodes(run TEXT, id TEXT, data TEXT,
            PRIMARY KEY(run,id), FOREIGN KEY(run) REFERENCES runs(id));
    """)


def load(db, run):
    row = db.execute("SELECT meta FROM runs WHERE id=?", (identifier(run),)).fetchone()
    if row is None:
        raise ValueError("unknown resumable run")
    meta = json.loads(row[0])
    nodes = {i: json.loads(data) for i, data in db.execute(
        "SELECT id,data FROM nodes WHERE run=?", (run,))}
    return meta, nodes


def workers(args):
    roles = {"default": args.worker}
    for item in args.role:
        key, path = item.split("=", 1)
        if name(key) in roles:
            raise ValueError("duplicate worker role")
        roles[key] = Path(path)
    return {key: dict(path=str(path.resolve(strict=True)), sha256=digest(path))
            for key, path in roles.items()}


def collect(files, cwd, run, task):
    if not isinstance(files, list) or len(files) > 8:
        raise ValueError("expected up to 8 artifact references")
    cwd = cwd.resolve(strict=True)
    result = []
    for item in files:
        if not isinstance(item, str) or not item or Path(item).is_absolute():
            raise ValueError("expected a relative artifact path")
        source = (cwd / item).resolve(strict=True)
        if not source.is_relative_to(cwd) or not source.is_file():
            raise ValueError("artifact outside workspace")
        size = source.stat().st_size
        if size > 64 * 1024**2:
            raise ValueError("artifact exceeds 64 MiB")
        base = state_dir()
        dest = base / "artifacts" / run / task / uuid.uuid4().hex
        dest.mkdir(mode=0o700, parents=True)
        path = dest / source.name
        # The SQLite commit must never make a completed node visible before
        # its artifact bytes and all newly created directory entries are durable.
        with source.open("rb") as reader, path.open("xb") as saved:
            remaining = size
            while remaining:
                block = reader.read(min(remaining, 1024**2))
                if not block:
                    raise ValueError("artifact shrank during capture")
                saved.write(block)
                remaining -= len(block)
            if reader.read(1):
                raise ValueError("artifact grew during capture")
            saved.flush()
            if saved.tell() != size:
                raise ValueError("artifact size changed during capture")
            os.fsync(saved.fileno())
        for directory in path.parents:
            flush_directory(directory)
            if directory == base:
                break
        result.append(dict(file=item, path=str(path), size=size, sha256=digest(path)))
    return result


class Run:
    def __init__(self, db, args):
        self.db = db
        if args.action == "run":
            if not valid_goal(args.goal):
                raise ValueError("expected a goal of 1 to 4096 characters")
            space_id = workspaces.identity(args.workspace) if args.workspace else None
            if args.overlay and not args.workspace:
                raise ValueError("overlay branches require a named workspace")
            self.id = uuid.uuid4().hex
            self.nodes = {"0": dict(goal=args.goal, status="queued", role="default",
                                    workspace=args.workspace)}
            self.record = dict(run=self.id, space_id=space_id, started=int(time.time()),
                               workers=workers(args),
                               cwd=str(Path.cwd().resolve(strict=True)), overlay=args.overlay, failure=args.failure,
                               limits=dict(retries=args.retries, jobs=args.jobs, tasks=args.max_tasks, depth=args.max_depth,
                                           seconds=args.timeout, call_seconds=args.call_timeout))
        else:
            self.id = identifier(args.run)
            self.record, self.nodes = load(db, self.id)
            if self.record.get("space_id"):
                original = workspaces.identity(self.nodes["0"]["workspace"], resume=True)
                if original != self.record["space_id"]:
                    raise ValueError("original Agent Space has changed")
            if self.record["status"] == "completed":
                raise ValueError("already completed")
            if args.timeout:
                self.record["limits"]["seconds"] = args.timeout
            for role in self.record["workers"].values():
                if digest(Path(role["path"])) != role["sha256"]:
                    raise ValueError("worker changed since original run")
            for node in self.nodes.values():
                for item in node.get("artifacts", []):
                    if digest(Path(item["path"])) != item["sha256"]:
                        raise ValueError("saved artifact changed")
        self.limits = self.record["limits"]
        self.slots = asyncio.Semaphore(self.limits["jobs"])

    def commit(self, *tasks, meta=False):
        with self.db:
            if meta:
                self.db.execute("INSERT INTO runs VALUES(?,?) ON CONFLICT(id) DO UPDATE "
                                "SET meta=excluded.meta", (self.id, json.dumps(self.record)))
            self.db.executemany("INSERT OR REPLACE INTO nodes VALUES(?,?,?)",
                                [(self.id, key, json.dumps(self.nodes[key])) for key in tasks])
        for key in tasks:
            event(self.id, "task.node", task=key, status=self.nodes[key]["status"])

    def plan(self, key, children):
        parent = self.nodes[key]
        if not isinstance(children, list) or not children:
            raise ValueError("expected a nonempty delegation")
        if key.count(".") >= self.limits["depth"] or len(self.nodes) + len(children) > self.limits["tasks"]:
            raise ValueError("delegation budget exceeded")
        planned = {}
        previous = parent.get("children", [])
        for i, child in enumerate(children, start=len(previous)):
            if isinstance(child, str):
                child = {"goal": child}
            if (not isinstance(child, dict) or not child.keys() <= {"goal", "role"}
                    or not valid_goal(child.get("goal"))):
                raise ValueError("invalid child goal")
            role = child.get("role", parent["role"])
            if not isinstance(role, str) or role not in self.record["workers"]:
                raise ValueError("unknown role")
            planned[f"{key}.{i}"] = dict(goal=child["goal"], status="queued", role=role,
                                         workspace=None)
        return planned

    def prepare(self, project, planned):
        label = "task-" + uuid.uuid4().hex
        workspaces.checkpoint(project, label)
        for task, node in planned.items():
            dest = label + "-" + task
            workspaces.fork(project, label, dest, self.record["overlay"])
            node["workspace"] = dest

    async def delegate(self, key, planned):
        parent = self.nodes[key]
        previous = parent.get("children", [])
        # Reserve IDs and budget before yielding to concurrent siblings.
        self.nodes.update(planned)
        try:
            if parent["workspace"]:
                await asyncio.to_thread(self.prepare, parent["workspace"], planned)
        except BaseException:
            for child in planned:
                del self.nodes[child]
            raise
        parent.update(status="waiting", children=previous + list(planned),
                      round=parent.get("round", int(bool(previous))) + 1)
        self.commit(key, *planned)

    async def execute(self, key):
        node = self.nodes[key]
        if node["status"] == "failed" and self.record["failure"] == "collect":
            return dict(task=key, goal=node["goal"], error=node["error"])
        if node["status"] != "completed":
            try:
                await self.work(key, node)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                if key == "0" or self.record["failure"] != "collect":
                    raise
                node.update(status="failed", error=str(exc) or "deadline exceeded")
                self.commit(key)
                return dict(task=key, goal=node["goal"], error=node["error"])
        result = dict(task=key, goal=node["goal"], result=node["result"])
        if node.get("artifacts"):
            result["artifacts"] = node["artifacts"]
        return result

    async def work(self, key, node):
        request = dict(run=self.id, task=key, goal=node["goal"], role=node["role"],
                       depth=key.count("."), max_depth=self.limits["depth"])
        while True:
            if "children" in node:
                results = await asyncio.gather(*(self.execute(k) for k in node["children"]))
                request.update(phase="join", round=node.get("round", 1), children=results)
            else:
                request.update(phase="work", round=0)
            project = node["workspace"]
            if project and workspaces.branch(project).exists() and not workspaces.slot(project).is_mount():
                await asyncio.to_thread(workspaces.handle, argparse.Namespace(
                    command="workspace", action="mount", project=project))
            cwd = workspaces.workspace(project) if project else Path(self.record["cwd"])
            request.update(workspace=str(cwd))
            worker = self.record["workers"][node["role"]]["path"]
            while True:
                request["retry"] = node.get("retries", 0)
                try:
                    async with self.slots:
                        node.update(status=request["phase"], updated=int(time.time()))
                        self.commit(key)
                        async with asyncio.timeout(self.limits["call_seconds"]):
                            reply = await invoke(worker, request, cwd)
                        if reply.keys() == {"children"}:
                            planned = self.plan(key, reply["children"])
                        elif reply.keys() <= {"result", "artifacts"} and isinstance(reply.get("result"), str):
                            artifacts = await asyncio.to_thread(
                                collect, reply.get("artifacts", []), cwd, self.id, key)
                        else:
                            raise ValueError("expected a result or a nonempty delegation")
                    break
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    if request["retry"] >= self.limits.get("retries", 0):
                        raise
                    node["retries"] = request["retry"] + 1
                    self.commit(key)
                    event(self.id, "task.retry", task=key, retry=node["retries"],
                          phase=request["phase"], reason=type(exc).__name__)
                    await asyncio.sleep(0.1 * 2**request["retry"])
            if "children" in reply:
                await self.delegate(key, planned)
                continue
            node.update(status="completed", result=reply["result"], artifacts=artifacts,
                        updated=int(time.time()))
            node.pop("error", None)
            self.commit(key)
            return

    async def run(self):
        async with asyncio.timeout(self.limits["seconds"]):
            await self.execute("0")

    def finish(self):
        self.record.pop("error", None)
        self.record.pop("finished", None)
        self.record.update(status="running", attempt=self.record.get("attempt", 0) + 1)
        self.commit("0", meta=True)
        event(self.id, "task.start", attempt=self.record["attempt"])
        def terminate(*_):
            raise KeyboardInterrupt
        previous = signal.signal(signal.SIGTERM, terminate)
        try:
            asyncio.run(self.run())
        except (OSError, ValueError, KeyboardInterrupt, subprocess.SubprocessError) as exc:
            for node in self.nodes.values():
                if node["status"] not in ("completed", "failed"):
                    node["status"] = "incomplete"
            error = "deadline exceeded" if isinstance(exc, TimeoutError) else str(exc)
            self.record.update(status="failed", error=error or "interrupted")
        else:
            self.record["status"] = "completed"
        finally:
            signal.signal(signal.SIGTERM, previous)
        self.record["finished"] = int(time.time())
        self.commit(*(k for k, n in self.nodes.items() if n["status"] == "incomplete"), meta=True)
        event(self.id, "task.end", status=self.record["status"])
        if self.record["status"] == "failed":
            return dict(run=self.id, status="failed", error=self.record["error"]), 1
        result = dict(run=self.id, status="completed", result=self.nodes["0"]["result"])
        failed = [key for key, node in self.nodes.items() if node["status"] == "failed"]
        if failed:
            result["failed_tasks"] = failed
        if self.nodes["0"]["artifacts"]:
            result["artifacts"] = self.nodes["0"]["artifacts"]
        return result, 0


def task(args):
    folder = state_dir("tasks")
    with database("tasks") as db:
        setup(db)
        if args.action == "list":
            records = [json.loads(row[0]) for row in db.execute("SELECT meta FROM runs ORDER BY id")]
            for path in sorted(folder.glob("*.json")):
                try:
                    records.append(json.loads(path.read_bytes()))
                except FileNotFoundError:
                    continue
            return [{k: r[k] for k in ("run", "started", "status")} for r in records], 0
        if args.action == "show":
            path = folder / (identifier(args.run) + ".json")
            if path.exists():
                return json.loads(path.read_bytes()), 0
            record, nodes = load(db, args.run)
            return dict(record, tasks=nodes), 0
        if args.action == "resume":
            with (folder / (identifier(args.run)+".lock")).open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return Run(db, args).finish()
        run = Run(db, args)
        with (folder / (run.id+".lock")).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return run.finish()


def bounded(low, high):
    def number(value):
        n = int(value)
        if not low <= n <= high:
            raise argparse.ArgumentTypeError(f"must be in {low}..{high}")
        return n
    return number


def configure(parser):
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list")
    commands.add_parser("show").add_argument("run")
    resume = commands.add_parser("resume")
    resume.add_argument("run")
    resume.add_argument("--timeout", type=bounded(1, 86400))
    cmd = commands.add_parser("run")
    cmd.add_argument("goal")
    cmd.add_argument("--worker", type=Path, required=True)
    cmd.add_argument("--space", "--workspace", dest="workspace")
    cmd.add_argument("--overlay", action="store_true")
    cmd.add_argument("--role", action="append", default=[], metavar="ROLE=EXECUTABLE")
    cmd.add_argument("--failure", choices=["stop", "collect"], default="stop")
    cmd.add_argument("--retries", type=bounded(0, 5), default=0)
    cmd.add_argument("--call-timeout", type=bounded(1, 86400))
    for flag, default, low, high in (("max-depth", 3, 0, 12), ("max-tasks", 16, 1, 128),
                                     ("jobs", 2, 1, 16), ("timeout", 300, 1, 86400)):
        cmd.add_argument("--" + flag, type=bounded(low, high), default=default)
