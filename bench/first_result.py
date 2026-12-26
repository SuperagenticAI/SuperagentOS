#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Time a checked file on a new VM. Run on Linux beside the verified saos-vm archive."""

import argparse
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time


def sample(launcher, install):
    home = Path(tempfile.mkdtemp(prefix="saos-bench-"))
    env = dict(os.environ, SAOS_VM_HOME=str(home))

    def vm(action, *args):
        return subprocess.check_output([launcher, action, "trial", *args], env=env,
                                       stdin=subprocess.DEVNULL, timeout=780)

    def guest(*args):
        return json.loads(vm("ssh", "saos", *args))

    try:
        start = time.monotonic()
        boot = json.loads(vm("up", "--disk-gib", "8"))
        up = time.monotonic()
        plan = guest("provision", "--space", "demo", "--apply")
        if not plan["applied"] or plan["space"]["action"] != "create" or plan["downloads"]:
            raise RuntimeError("expected a newly created space with no downloads")
        if not guest("ready", "--space", "demo", "--json")["ready"]:
            raise RuntimeError("guest readiness check failed")
        receipt = guest("exec", "--space", "demo", "--track", "--", "python3", "-c",
                        'print(sum(range(101)), file=open("total.txt", "w"))')
        if receipt["exit_code"] != 0 or receipt["files_changed"]["added"] != ["total.txt"]:
            raise RuntimeError("unexpected command receipt")
        if vm("ssh", "cat", "/work/demo/total.txt") != b"5050\n":
            raise RuntimeError("unexpected file contents")
        end = time.monotonic()
        row = {k: boot[k] for k in ("arch", "accelerator", "sha256", "disk_gib", "ready_seconds")}
        row.update(launcher_seconds=round(up-start, 3), result_seconds=round(end-start, 3),
                   result="5050")
        print(json.dumps(row), file=sys.stderr, flush=True)
        if install:
            # Outside the first-result timer. Only the final disposable VM installs a client.
            before = time.monotonic()
            guest("agent", "install", "superqode", "--apply")
            status = guest("ready", "--agent", "superqode", "--json")
            if not status["ready"] or not any(check.get("verified") and check["name"] == "superqode"
                                               for check in status["checks"]):
                raise RuntimeError("SuperQode installation failed verification")
            version = vm("ssh", "saos", "agent", "run", "superqode", "--", "--version").decode().strip()
            if "superqode" not in version.lower():
                raise RuntimeError("missing SuperQode version")
            row["superqode"] = dict(version=version, install_check_seconds=round(time.monotonic()-before, 3))
        return row
    finally:
        # Refuse to discard a potentially running instance if shutdown fails.
        if (home / "trial").is_dir():
            try:
                vm("down")
            except (subprocess.SubprocessError, OSError):
                print(f"Check the private instance under {home} before removal", file=sys.stderr)
                raise
        shutil.rmtree(home)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launcher", type=Path, default=Path("./saos-vm"))
    parser.add_argument("--repeat", default=1, type=int)
    parser.add_argument("--superqode", action="store_true",
                        help="also download, install and check SuperQode once on the last VM")
    args = parser.parse_args()
    if not 1 <= args.repeat <= 20:
        parser.error("--repeat must be between 1 and 20")
    launcher = args.launcher.resolve(strict=True)
    rows = [sample(launcher, args.superqode and i == args.repeat - 1) for i in range(args.repeat)]
    if len({(r["sha256"], r["accelerator"]) for r in rows}) != 1:
        raise RuntimeError("image or accelerator changed between samples")
    print(json.dumps(dict(samples=rows, median_result_seconds=statistics.median(
        row["result_seconds"] for row in rows)), indent=2))


if __name__ == "__main__":
    main()
