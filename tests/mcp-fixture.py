#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
import json
import os
import sys

for line in sys.stdin:
    message = json.loads(line)
    method = message["method"]
    params = message["params"]
    if "id" not in message:
        continue
    if method == "initialize":
        result = dict(protocolVersion=params["protocolVersion"], capabilities={"tools":{},"resources":{}},
                      serverInfo=dict(name="fixture",version="1"))
    elif method == "tools/list":
        result = {"tools":[dict(name=t, inputSchema={"type":"object","properties":{
            "n":{"type":"integer"}, "label":{"type":"string"}}}) for t in ("double","remove","hidden")]}
    elif method == "tools/call":
        assert os.environ["FIXTURE_SECRET"] and params["name"]=="double"
        args = params["arguments"]
        result = {"structuredContent":{"answer":args["n"]*2,"label":args["label"]}}
    elif method == "resources/read":
        uri = params["uri"]
        result = {"contents":[dict(uri=uri,text="check totals" if uri.startswith("skill:") else "invoice")]}
    else:
        raise ValueError()
    print(json.dumps(dict(jsonrpc="2.0",id=message["id"],result=result)),flush=True)
