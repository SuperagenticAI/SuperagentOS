# SPDX-License-Identifier: Apache-2.0
"""Bounded recursive delegation to an operator-selected executable."""

import argparse
import asyncio
import json
import os
import re
import signal
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from memory import save, state_dir


MAX_REPLY = 64 * 1024


async def invoke(worker, request):
    """One invocation, one JSON reply. Never execute a command from a reply."""
    # A join can exceed pipe capacity. A private input file avoids coupling
    # input delivery to the order in which a worker reads and writes.
    with tempfile.TemporaryFile() as data:
        data.write(json.dumps(request).encode() + b"\n")
        data.seek(0)
        proc = subprocess.Popen([worker], stdin=data, stdout=subprocess.PIPE,
                                start_new_session=True)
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


class Run:
    def __init__(self, args):
        self.args = args
        self.slots = asyncio.Semaphore(args.jobs)
        self.id = uuid.uuid4().hex
        self.path = state_dir("tasks") / (self.id + ".json")
        self.nodes = {}
        self.record = dict(run=self.id, started=int(time.time()), status="running",
                           worker=str(args.worker), tasks=self.nodes,
                           limits=dict(jobs=args.jobs, tasks=args.max_tasks,
                                       depth=args.max_depth, seconds=args.timeout))

    def enqueue(self, name, goal):
        self.nodes[name] = dict(goal=goal, status="queued")

    async def execute(self, name):
        node = self.nodes[name]
        depth = name.count(".")
        request = dict(run=self.id, task=name, goal=node["goal"], depth=depth,
                       max_depth=self.args.max_depth, phase="work")
        while True:
            async with self.slots:
                node.update(status=request["phase"], updated=int(time.time()))
                save(self.path, self.record)
                reply = await invoke(self.args.worker, request)
            if reply.keys() == {"result"} and isinstance(reply["result"], str):
                node.update(status="completed", result=reply["result"], updated=int(time.time()))
                save(self.path, self.record)
                return dict(task=name, goal=node["goal"], result=node["result"])

            children = reply.get("children")
            if (request["phase"] != "work" or reply.keys() != {"children"}
                    or not isinstance(children, list) or not children
                    or not all(valid_goal(g) for g in children)):
                raise ValueError("expected a result or a single nonempty delegation")
            # Reserve the entire batch before yielding to another branch.
            if depth >= self.args.max_depth or len(self.nodes) + len(children) > self.args.max_tasks:
                raise ValueError("delegation budget exceeded")
            names = [f"{name}.{i}" for i in range(len(children))]
            for child, goal in zip(names, children):
                self.enqueue(child, goal)
            node.update(status="waiting", children=names)
            save(self.path, self.record)
            # A waiting parent never holds a slot needed by its children.
            results = await asyncio.gather(*(self.execute(child) for child in names))
            request.update(phase="join", children=results)

    async def run(self, goal):
        self.enqueue("0", goal)
        async with asyncio.timeout(self.args.timeout):
            await self.execute("0")

    def finish(self, goal):
        try:
            asyncio.run(self.run(goal))
        except (OSError, ValueError, KeyboardInterrupt, subprocess.TimeoutExpired) as exc:
            for node in self.nodes.values():
                if node["status"] != "completed":
                    node["status"] = "incomplete"
            error = "deadline exceeded" if isinstance(exc, TimeoutError) else str(exc)
            self.record.update(status="failed", error=error or "interrupted")
        else:
            self.record.update(status="completed")
        self.record["finished"] = int(time.time())
        save(self.path, self.record)
        if self.record["status"] == "failed":
            return dict(run=self.id, status="failed", error=self.record["error"]), 1
        return dict(run=self.id, status="completed", result=self.nodes["0"]["result"]), 0


def task(args):
    folder = state_dir("tasks")
    if args.action == "list":
        records = []
        for path in sorted(folder.glob("*.json")):
            try:
                record = json.loads(path.read_bytes())
            except FileNotFoundError:
                continue
            records.append({k: record[k] for k in ("run", "started", "status")})
        return records, 0
    if args.action == "show":
        if not re.fullmatch("[0-9a-f]{32}", args.run):
            raise ValueError("invalid run ID")
        return json.loads((folder / (args.run + ".json")).read_bytes()), 0
    if not valid_goal(args.goal):
        raise ValueError("expected a goal of 1 to 4096 characters")
    args.worker = args.worker.resolve(strict=True)
    return Run(args).finish(args.goal)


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
    cmd = commands.add_parser("run")
    cmd.add_argument("goal")
    cmd.add_argument("--worker", type=Path, required=True, help="trusted executable path")
    for flag, default, low, high in (("max-depth", 3, 0, 12), ("max-tasks", 16, 1, 128),
                                     ("jobs", 2, 1, 16), ("timeout", 300, 1, 86400)):
        cmd.add_argument("--" + flag, type=bounded(low, high),
                         metavar=f"{low}..{high}", default=default)
