#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a pinned Git bundle in its own network-restricted disposable VM."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import qa


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--arch", choices=("amd64", "arm64"), required=True)
    cli.add_argument("--image", dest="iso", type=Path, required=True)
    cli.add_argument("--image-sha256", required=True)
    cli.add_argument("--bundle", type=Path, required=True)
    cli.add_argument("--sha256", required=True)
    cli.add_argument("--revision", required=True)
    cli.add_argument("--format", choices=("project","executable"), default="executable")
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    if not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", args.revision):
        raise ValueError("full commit required")
    project = args.format == "project"
    limit = qa.MAX_PROJECT if project else qa.MAX_ARTIFACT
    bundle = qa.bounded_file(args.bundle, limit)
    if qa.sha(bundle) != args.sha256.lower():
        raise ValueError("bundle mismatch")
    if not args.iso.is_file():
        raise ValueError("regular image required")
    with args.iso.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != args.image_sha256.lower():
            raise ValueError("image mismatch")
    with qa.machine(args) as guest:
        guest.install(bundle)
        command = f"""
set -eu
git clone -q --no-checkout /opt/candidate project </dev/null
cd project
git checkout -q --detach {args.revision} </dev/null
test "$(git rev-parse HEAD)" = {args.revision}
timeout -k 2 300 make candidate </dev/null >/dev/null
"""
        if project:
            command += "python3 -I - pack dist"
        else:
            command += "test -f candidate && test ! -L candidate && test -x candidate || exit 1; cat candidate"
        code, artifact = guest.remote(command, qa.PROJECT_TOOL.read_bytes() if project else b"",
                                      timeout=360, limit=limit)
        if code or not 0 < len(artifact) <= limit:
            raise RuntimeError("build unavailable")
    with args.output.open("xb") as out:
        out.write(artifact)
    # These are the untrusted builder's output bytes. No QA verdict yet.
    print(json.dumps({"format": args.format, "revision": args.revision, "bundle_sha256": qa.sha(bundle),
                      "artifact_sha256": qa.sha(artifact)}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError):
        sys.exit("candidate build unavailable")
