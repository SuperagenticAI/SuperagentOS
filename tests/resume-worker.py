#!/usr/bin/python3
# SPDX-License-Identifier: Apache-2.0
"""A deterministic reboot fixture. Repeating the completed step is an error."""

import json
from pathlib import Path
import sys

req = json.load(sys.stdin)
if req["phase"] == "join":
    reply = {"result": " ".join(c["result"] for c in req["children"])}
elif req["depth"] == 0:
    reply = {"children": ["once", "after-boot"]}
elif req["goal"] == "once":
    Path("once").touch(exist_ok=False)
    reply = {"result": "saved"}
else:
    assert not Path("once").exists()
    current = Path("/proc/sys/kernel/random/boot_id").read_text()
    if current == Path("resume.boot").read_text():
        Path("before-reboot").touch(exist_ok=False)
        sys.exit(1)
    assert Path("before-reboot").is_file()
    reply = {"result": "resumed"}
print(json.dumps(reply))
