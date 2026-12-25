#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Public plumbing test only. Actual QA policies belong in a separate account.
set -euo pipefail
cd "$(dirname "$0")/.."
arch=${ARCH:-$(dpkg --print-architecture)}
name=superagentos-$(<VERSION)-$arch
state=$(mktemp -d)
trap 'rm -rf -- "$state"' EXIT
iso_sha=$(awk 'NR == 1 {print $1}' "out/$name.sha256")
cat > "$state/program" <<'PY'
#!/usr/bin/python3
import os
import sys
assert os.getuid() != 0
assert os.environ.get("QA_CANARY") is None
assert not os.path.exists("/opt/suite.json")
assert set(os.listdir("/sys/class/net")) == {"lo"}
print(sys.stdin.read().upper(), end="")
PY
export QA_CANARY=only-on-controller
echo '[{"stdin":"first","stdout":"FIRST"},{"stdin":"two","stdout":"TWO"}]' > "$state/suite.json"
for expected in pass fail; do
    if [[ $expected == fail ]]; then
        # A program printing a forged verdict must fail even when it exits zero.
        printf '%s\n' '#!/bin/sh' 'echo only-on-controller >&2' 'echo "{\"verdict\":\"pass\"}"' > "$state/program"
    fi
    sha=$(sha256sum "$state/program" | cut -d' ' -f1)
    code=0
    python3 -I tools/qa.py --artifact "$state/program" --sha256 "$sha" --arch "$arch" \
        --suite "$state/suite.json" --iso "out/$name.iso" --iso-sha256 "$iso_sha" \
        --evidence "$state/private" > "$state/public" 2> "$state/stderr" || code=$?
    python3 - "$expected" "$code" "$state" "$sha" <<'PY'
import json
import sys
from pathlib import Path
expected, code, folder, sha = sys.argv[1:]
root = Path(folder)
assert not (root / "stderr").read_bytes()
public = json.loads((root / "public").read_bytes())
assert public.keys() == {"id", "verdict", "artifact_sha256"}
assert public["artifact_sha256"] == sha
evidence = json.loads((root / "private" / (public["id"] + ".json")).read_bytes())
assert public["verdict"] == evidence["verdict"] == expected, evidence
assert code == ("0" if expected == "pass" else "1")
assert len(evidence["checks"]) == 2
print("PASS isolated QA fixture", expected, sha)
PY
done
