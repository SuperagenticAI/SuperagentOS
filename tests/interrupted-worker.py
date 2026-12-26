#!/usr/bin/python3
# SPDX-License-Identifier: Apache-2.0
"""Leave a pending child beside a completed artifact until the VM is stopped."""
import json
from pathlib import Path
import sys
import time


request = json.load(sys.stdin)
assert Path("input").read_text().strip() == "checkpoint"
if request["phase"] == "join":
    first, second = request["children"]
    artifact = Path(first["artifacts"][0]["path"])
    assert artifact.read_bytes() == b"saved child" * 8192
    assert second["result"] == "continued"
    assert not Path("marker").exists()
    reply = {"result": "recovered"}
elif not request["depth"]:
    reply = {"children": ["first", "second"]}
elif request["goal"] == "first":
    Path("/work/run-once").touch(exist_ok=False)
    Path("marker").write_bytes(b"saved child" * 8192)
    reply = {"result": "saved", "artifacts": ["marker"]}
else:
    assert not Path("marker").exists()
    boot = Path("/proc/sys/kernel/random/boot_id").read_text()
    if boot == Path("/work/original-boot").read_text():
        Path("/work/interrupt").write_text(request["run"])
        time.sleep(600)
        sys.exit(1)
    reply = {"result": "continued"}
print(json.dumps(reply))
