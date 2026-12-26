# SPDX-License-Identifier: Apache-2.0
"""Single-use, bounded computations. No host callbacks, mounts or CPython fallback."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

import installers
import state

LIMITS = dict(input_bytes=65536, output_bytes_per_stream=65536, heap_bytes=32 * 1024**2,
              recursion=128, seconds=2, wall_seconds=4, address_space_bytes=1024**3)


def handle(args):
    if os.geteuid() == 0:
        raise ValueError("run Monty as agent, without sudo")
    item = installers.plan("monty", installers.catalog())
    if item["action"] != "installed":
        raise ValueError("install Monty first with saos runtime install monty --apply")
    if sys.stdin.isatty():
        raise ValueError("pipe Python source to saos monty")
    source = sys.stdin.buffer.read(LIMITS["input_bytes"] + 1)
    if not source.strip() or len(source) > LIMITS["input_bytes"] or b"\0" in source:
        raise ValueError("expected 1 to 65536 bytes of Python source")
    source.decode("utf-8")
    cap = LIMITS["output_bytes_per_stream"]
    command = ["/usr/bin/setpriv", "--no-new-privs", "/usr/bin/prlimit", "--core=0",
               "--as=" + str(LIMITS["address_space_bytes"]), "--cpu=" + str(LIMITS["seconds"]),
               "--fsize=" + str(cap+1), "--", item["path"], "--max-memory", str(LIMITS["heap_bytes"]),
               "--max-feed-duration", str(LIMITS["seconds"]), "--max-total-sleep", "0",
               "--max-recursion-depth", str(LIMITS["recursion"]), "program.py"]
    run = uuid.uuid4().hex
    receipt = dict(runtime="monty", version=item["pinned_version"], limits=LIMITS,
                   source_sha256=hashlib.sha256(source).hexdigest())
    state.event(run, "monty.start", **receipt)
    start = time.monotonic()
    streams = {}
    truncated = timed_out = False
    with tempfile.TemporaryDirectory(dir=state.state_dir()) as tmp:
        (Path(tmp) / "program.py").write_bytes(source)
        with tempfile.TemporaryFile(dir=tmp) as out, tempfile.TemporaryFile(dir=tmp) as err:
            try:
                result = subprocess.run(command, cwd=tmp, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                        env={"LANG": "C.UTF-8", "RAYON_NUM_THREADS": "1"},
                                        timeout=LIMITS["wall_seconds"])
                code = result.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
                code = 124
            for key, stream in (("stdout", out), ("stderr", err)):
                stream.seek(0)
                data = stream.read(cap + 1)
                truncated |= len(data) > cap
                streams[key] = data[:cap].decode("utf-8", errors="replace")
    receipt.update(duration_ms=int((time.monotonic() - start)*1000), exit_code=code,
                   timed_out=timed_out, truncated=truncated, ok=code == 0 and not truncated)
    state.event(run, "monty.finish", **receipt)
    return dict(receipt, run=run, **streams), 0 if receipt["ok"] else 1
