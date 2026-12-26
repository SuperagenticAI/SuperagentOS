#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Controller-only attempt budgets and detached OpenSSH-signed in-toto statements."""

import argparse
import contextlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time

DOMAIN = "superagentos.qa.v1"
PREDICATE = "https://superagentic.ai/superagentos/qa/v1"
STATEMENT = "https://in-toto.io/Statement/v1"


def reserve(directory, topic, limit):
    if not re.fullmatch("[a-zA-Z0-9_.-]{1,128}", topic) or not 1 <= limit <= 100:
        raise ValueError("invalid attempt policy")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(directory / "attempts.sqlite3", timeout=15)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS attempts(topic TEXT PRIMARY KEY, n INTEGER)")
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO attempts VALUES(?,0)", (topic,))
        if not db.execute("UPDATE attempts SET n=n+1 WHERE topic=? AND n<?", (topic, limit)).rowcount:
            raise ValueError("attempt budget exhausted")
        return db.execute("SELECT n FROM attempts WHERE topic=?", (topic,)).fetchone()[0]


def sign(record, path, key):
    statement = {"_type": STATEMENT, "predicateType": PREDICATE,
                 "subject": [{"name": "candidate",
                              "digest": {"sha256": record["artifact_sha256"]}}],
                 "predicate": record}
    data = (json.dumps(statement, sort_keys=True, separators=(",", ":")) + "\n").encode()
    signature = subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", key, "-n", DOMAIN],
                               input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               check=True, timeout=15, env={"PATH": os.environ["PATH"]}).stdout
    for filename, content in [(str(path) + ".sig", signature), (path, data)]:
        with Path(filename).open("xb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())


def unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate statement field")
    return data


def verify(path, public, artifact, suite, image, revision=None, *, receipt=None, max_age=None, artifact_format="executable"):
    fields = public.read_bytes().strip().split()
    if len(fields) < 2 or fields[0] != b"ssh-ed25519":
        raise ValueError("expected a pinned Ed25519 key")
    data = path.read_bytes()
    with tempfile.TemporaryDirectory() as directory:
        trusted = Path(directory) / "allowed"
        trusted.write_bytes(b"controller " + b" ".join(fields[:2]) + b"\n")
        subprocess.run(["ssh-keygen", "-Y", "verify", "-f", trusted, "-I", "controller",
                        "-n", DOMAIN, "-s", str(path) + ".sig"], input=data, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    doc = json.loads(data, object_pairs_hook=unique_fields)
    record = doc["predicate"]
    now = int(time.time())
    if (type(record["schema"]) is not int or record["schema"] != 1 or
            record.get("format", "executable") != artifact_format or
            type(record["started"]) is not int or type(record["finished"]) is not int or
            not 0 < record["started"] <= record["finished"] <= now + 60 or
            (max_age is not None and (max_age <= 0 or now - record["finished"] > max_age)) or
            not re.fullmatch("[0-9a-f]{32}", record["id"]) or
            type(record["check_count"]) is not int or not 1 <= record["check_count"] <= 100 or
            doc["_type"] != STATEMENT or doc["predicateType"] != PREDICATE or
            doc["subject"] != [{"name": "candidate", "digest": {"sha256": artifact.lower()}}] or
            record["verdict"] != "pass" or record["phase"] != "finished" or
            not record["checks"] or len(record["checks"]) != record["check_count"] or
            not all(c["passed"] is True and c["index"] == i
                    for i, c in enumerate(record["checks"])) or
            any(not re.fullmatch("[0-9a-fA-F]{64}", s) for s in (artifact, suite, image)) or
            (record["artifact_sha256"], record["suite_sha256"], record["image_sha256"]) !=
            (artifact.lower(), suite.lower(), image.lower()) or
            (revision is not None and record.get("revision") != revision) or
            (receipt is not None and record["id"] != receipt)):
        raise ValueError("statement does not meet release policy")
    return record["id"]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("statement", type=Path)
    cli.add_argument("--public-key", type=Path, required=True)
    for name in ("sha256", "suite-sha256", "image-sha256"):
        cli.add_argument("--" + name, required=True)
    cli.add_argument("--format", choices=("project","executable"), default="executable")
    cli.add_argument("--revision")
    cli.add_argument("--max-age", type=int, help="maximum age in seconds for a live release gate")
    cli.add_argument("--receipt", required=True, help="expected fresh controller receipt ID")
    args = cli.parse_args()
    try:
        print(verify(args.statement, args.public_key, args.sha256, args.suite_sha256,
                     args.image_sha256, args.revision, receipt=args.receipt, max_age=args.max_age,
                     artifact_format=args.format))
    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.SubprocessError):
        sys.exit("release blocked")


if __name__ == "__main__":
    main()
