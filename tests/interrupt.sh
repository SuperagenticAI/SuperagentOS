#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Invoked by vm.sh with its own disposable, already running restricted guest.
set -euo pipefail
: "${SAOS_VM_HOME:?expected temporary VM state}"
launcher="$PWD/tools/saos-vm"
guest() {
    "$launcher" ssh small "$@"
}
guest bash -ec 'cd /work && cat > interrupted-worker && chmod +x interrupted-worker &&
    saos workspace create recovery && echo checkpoint > recovery/input && cat /proc/sys/kernel/random/boot_id > original-boot &&
    sync' < tests/interrupted-worker.py
# Do not sync the guest again. The supervisor owns the artifact durability barrier.
guest systemd-run --user --unit=interruption --working-directory=/work /usr/local/bin/saos \
    task run interrupt --worker /work/interrupted-worker --workspace recovery --overlay \
    --jobs 1 --timeout 480
run=$(guest bash -ec 'for _ in {1..180}; do
    if test -s /work/interrupt; then cat /work/interrupt; exit 0; fi
    sleep 1
done; exit 1')
[[ $run =~ ^[0-9a-f]{32}$ ]]
guest saos task show "$run" > "$SAOS_VM_HOME/before"
python3 - "$SAOS_VM_HOME/before" <<'PY'
import json, sys
from pathlib import Path
before = json.loads(Path(sys.argv[1]).read_bytes())
assert before["status"] == "running"
assert before["tasks"]["0.0"]["status"] == "completed"
assert before["tasks"]["0.1"]["status"] == "work"
PY
"$launcher" down small --force
"$launcher" up small
guest saos task resume "$run"
guest saos task show "$run" > "$SAOS_VM_HOME/after"
python3 - "$SAOS_VM_HOME" <<'PY'
import json, sys
from pathlib import Path
before, after = [json.loads((Path(sys.argv[1])/p).read_bytes()) for p in ("before", "after")]
assert after["status"] == "completed" and after["attempt"] == 2
assert after["tasks"]["0.0"] == before["tasks"]["0.0"]
assert after["tasks"]["0"]["result"] == "recovered"
print("PASS forced VM stop during active task, preserved completed artifact and resumed pending branch")
PY
