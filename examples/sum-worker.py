#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A deterministic worker. Split an inclusive numeric range, then sum the results."""

import json
import sys

request = json.load(sys.stdin)
if request["phase"] == "join":
    total = sum(int(child["result"]) for child in request["children"])
    reply = {"result": str(total)}
else:
    start, end = map(int, request["goal"].split())
    if start >= end or request["depth"] == request["max_depth"]:
        reply = {"result": str(sum(range(start, end + 1)))}
    else:
        middle = (start + end) // 2
        reply = {"children": [f"{start} {middle}", f"{middle + 1} {end}"]}
print(json.dumps(reply))
