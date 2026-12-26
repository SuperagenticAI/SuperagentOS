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
# A later case must get a clean, bounded shared memory mount.
with open("/dev/shm/qa-case", "x") as marker:
    marker.write("used")
print(sys.stdin.read().upper(), end="")
PY
export QA_CANARY=only-on-controller
echo '[{"stdin":"first","stdout":"FIRST"},{"stdin":"two","stdout":"TWO"}]' > "$state/suite.json"
for expected in pass fail; do
    if [[ $expected == fail ]]; then
        # A program printing a forged verdict must fail even when it exits zero.
        cat > "$state/program" <<'BAD'
#!/usr/bin/python3
import signal
import sys
case = sys.stdin.read()
if case == "hang":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    while True:
        signal.pause()
if case == "exit":
    sys.exit(255)
if case == "large":
    try:
        sys.stdout.write("X" * 1000000)
        sys.stdout.flush()
    except BrokenPipeError:
        pass
    # Keep the unit alive even after the local ssh writer is killed.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.pause()
else:
    print("only-on-controller", file=sys.stderr)
    print('{"verdict":"pass"}')
BAD
        echo '[{"stdin":"forge","stdout":"ok"},{"stdin":"exit","stdout":""},{"stdin":"large","stdout":""},{"stdin":"hang","stdout":""}]' > "$state/suite.json"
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
if expected == "pass":
    assert len(evidence["checks"]) == 2
else:
    assert len(evidence["checks"]) == 4
    assert all(not check["passed"] for check in evidence["checks"])
    assert evidence["checks"][1]["exit"] == 254, evidence
print("PASS isolated QA fixture", expected, sha)
PY
done
