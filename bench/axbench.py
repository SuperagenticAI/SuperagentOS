#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Matched offline operation probes and optional external usage accounting."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time

# Both modes run exactly this command. A blind stdout consumer is one baseline.
WORKLOAD = """from pathlib import Path
for n in range(4096):
    print('build: checked file %04d with no reported problem' % n)
    if n == 2048: print('DIAGNOSTIC=missing-invoice')
Path('build.txt').write_text('changed')
"""


def measure(mode, root, driver=None):
    project = root / "app"
    project.mkdir()
    target = project / "build.txt"
    target.write_text("original")
    env = dict(os.environ, SAOS_WORK_ROOT=str(root), SAOS_STATE_DIR=str(root / "state"))

    def saos(*args):
        return subprocess.check_output(["saos", *args], cwd=root, env=env, timeout=120)

    command = [sys.executable, "-c", WORKLOAD]
    start = time.monotonic()
    if mode in ("plain", "filtered"):
        shutil.copytree(project, root / "saved")
        log = subprocess.check_output(command, cwd=project, env=env, timeout=120)
        if mode == "filtered":
            log = b"".join(row for row in log.splitlines(keepends=True) if b"DIAGNOSTIC=" in row)
    else:
        saos("checkpoint", "save", "app", "baseline")
        receipt = saos("exec", "--workspace", "app", "--inline", "512", "--", *command)
        run = json.loads(receipt)["run"]
        page = saos("output", run, "--grep", "DIAGNOSTIC=")
        log = receipt + page
    if target.read_text() != "changed":
        raise RuntimeError("command did not change the fixture")
    actions = time.monotonic()
    if mode in ("plain", "filtered"):
        shutil.rmtree(project)
        shutil.copytree(root / "saved", project)
    else:
        saos("checkpoint", "restore", "app", "baseline", "--replace")
    end = time.monotonic()
    row = dict(mode=mode, context_bytes=len(log), time_ms=round((actions-start)*1000, 2),
               restore_ms=round((end-actions)*1000, 2), restored=target.read_text() == "original",
               found=b"DIAGNOSTIC=missing-invoice" in log)
    if driver:
        payload = {"task": "Return the missing component after DIAGNOSTIC=, without punctuation.",
                   "context": log.decode()}
        answer = json.loads(subprocess.check_output(
            [driver], input=json.dumps(payload).encode(), timeout=300, cwd=root))
        for field in ("input_tokens", "output_tokens"):
            value = answer[field]
            if type(value) is not int or value < 0:
                raise ValueError("missing driver usage")
            row[field] = value
        row["model"] = answer["model"]
        row["solved"] = answer["answer"].strip() == "missing-invoice"
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("plain", "filtered", "saos", "all"), default="all")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--driver", type=Path, help="operator-supplied JSON stdin/stdout executable")
    args = parser.parse_args()
    if not 1 <= args.repeat <= 100:
        parser.error("repeat must be between 1 and 100")
    runs = []
    driver = args.driver.resolve(strict=True) if args.driver else None
    for i in range(args.repeat):
        modes = ["plain", "filtered", "saos"] if args.mode == "all" else [args.mode]
        if i % 2:
            modes.reverse()
        for mode in modes:
            with tempfile.TemporaryDirectory() as folder:
                runs.append(measure(mode, Path(folder), driver))
    if driver and len({r["model"] for r in runs}) != 1:
        raise ValueError("model changed during comparison")
    report = dict(arch=platform.machine(), os=platform.freedesktop_os_release()["PRETTY_NAME"],
                  workload_sha256=hashlib.sha256(WORKLOAD.encode()).hexdigest(),
                  driver_sha256=hashlib.sha256(driver.read_bytes()).hexdigest() if driver else None,
                  runs=runs)
    print(json.dumps(report, indent=2))
    if any(not r["found"] or not r["restored"] for r in runs):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
