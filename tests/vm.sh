#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Exercise the distributed launcher, always with disposable backing overlays.
set -euo pipefail
cd "$(dirname "$0")/.."
arch=${ARCH:-$(dpkg --print-architecture)}
name=superagentos-$(<VERSION)-$arch
tmp=$(mktemp -d)
export SAOS_VM_HOME="$tmp/vms"
launcher="$PWD/tools/saos-vm"
cleanup() {
    local rc=$?
    if ((rc)); then
        for log in "$SAOS_VM_HOME"/*/boot.log; do
            if [[ -f $log ]]; then tail -n 60 "$log" >&2; fi
        done
    fi
    for instance in large small; do
        "$launcher" down "$instance" --force >/dev/null 2>&1 || true
    done
    rm -rf -- "$tmp"
}
trap cleanup EXIT
trap 'exit 1' INT TERM
(cd out && sha256sum -c "$name.sha256")
start() {
    local instance=$1 run=$2
    shift 2
    "$launcher" up "$instance" --arch "$arch" "$@" > "$tmp/$run.boot"
    "$launcher" status "$instance"
    "$launcher" ssh "$instance" python3 - > "$tmp/$run.guest" <<'PY'
import json
import shutil
from pathlib import Path
assert not Path("/etc/superagentos/first-boot").exists()
assert "Ed25519     SHA256:" in Path("/run/issue.d/80-saos.issue").read_text()
assert "boot=live" not in Path("/proc/cmdline").read_text().split()
memory = {s[0]: int(s[1]) for line in Path("/proc/meminfo").read_text().splitlines()
          if (s := line.split()) and s[0] in ("MemTotal:", "MemAvailable:")}
usage = shutil.disk_usage("/work")
print(json.dumps(dict(machine=Path("/etc/machine-id").read_text().strip(),
                      boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                      ram_used_bytes=(memory["MemTotal:"] - memory["MemAvailable:"]) * 1024,
                      work_total_bytes=usage.total, work_used_bytes=usage.used)))
PY
    cat "$tmp/$run.boot" "$tmp/$run.guest"
}

start large first --disk-gib 20
# Request an actual login PTY from the guest even though CI uses a pipe.
python3 - "$SAOS_VM_HOME/large" <<'LOGIN'
import os, subprocess, sys
from pathlib import Path
sys.path.insert(0, "tools")
import vm
work = Path(sys.argv[1])
args = vm.ssh_args(vm.endpoint(work), interactive=True)
args.insert(1, "-t")
banner = subprocess.check_output(args, cwd=work, input=b"exit\n", timeout=45,
                                 env=dict(os.environ, TERM="xterm-256color"))
assert b"SuperagentOS" in banner and b"saos info" in banner and b"cd /work" in banner, repr(banner)
print("PASS interactive SSH welcome and noninteractive JSON")
LOGIN
# Only the external worker and driver travel to the builder.
tar -C examples -cf - invoice-worker.py invoice-build.sh | \
    "$launcher" ssh large bash -c 'mkdir -p /work/demo && cd /work/demo && tar xf - && bash invoice-build.sh' > "$tmp/invoice.json"
"$launcher" ssh large cat /work/invoice-demo/candidate > "out/$name.candidate"
python3 - "$tmp/invoice.json" "out/$name.candidate" <<'INVOICE'
import hashlib, json, sys
from pathlib import Path
result = json.loads(Path(sys.argv[1]).read_bytes())
assert result["status"] == "completed"
assert result["artifacts"][0]["sha256"] == hashlib.sha256(Path(sys.argv[2]).read_bytes()).hexdigest()
print("PASS recursive external worker produced invoice executable")
INVOICE
"$launcher" ssh large python3 - --repeat 1 < bench/axbench.py > "out/$name.axbench.json"
echo "PASS AXBench log retrieval and checkpoint recovery"
"$launcher" ssh large touch /work/persisted
"$launcher" down large
start small second --network restricted
SAOS_TEST_INSTANCE=small python3 tests/broker.py -v
SAOS_TEST_INSTANCE=small python3 tests/mcpfs.py Projection.test_guest -v
"$launcher" ssh small bash -se < tests/overlay.sh
"$launcher" ssh small test ! -e /work/persisted
bash tests/interrupt.sh
"$launcher" down small
# Prove that another valid seed cannot rotate an enrolled machine's key.
python3 tools/seed.py "$SAOS_VM_HOME/small/id.pub" --output "$SAOS_VM_HOME/large/seed.iso"
start large restart
"$launcher" ssh large test -f /work/persisted
"$launcher" ssh large sudo -n bash -se <<'CHECK'
set -euo pipefail
key=/etc/superagentos/authorized_keys
mv "$key" "$key.saved"
trap 'mv "$key.saved" "$key"' EXIT
if /usr/local/lib/superagentos/enroll; then exit 1; fi
test ! -e "$key"
CHECK
"$launcher" down large
(cd out && sha256sum -c "$name.sha256")
python3 - "$tmp" "out/$name" <<'PY'
import json
import subprocess
import sys
from pathlib import Path
root = Path(sys.argv[1])
base = Path(sys.argv[2])
def read(run):
    return json.loads((root / run).read_bytes())
first, second, restart = [read(run + ".guest") for run in ("first", "second", "restart")]
assert first["machine"] and first["machine"] == restart["machine"] != second["machine"]
assert first["boot"] != restart["boot"]
assert first["work_total_bytes"] > 18 * 1024**3
assert 7 * 1024**3 < second["work_total_bytes"] < 8 * 1024**3
a, b = [root / "vms" / i for i in ("large", "small")]
for key in ("known", "id.pub"):
    assert (a / key).read_bytes() != (b / key).read_bytes()
image = Path(str(base) + ".qcow2")
for folder in (a, b):
    overlay = json.loads(subprocess.check_output(
        ["qemu-img", "info", "--output=json", folder / "instance.qcow2"]))
    assert Path(overlay["backing-filename"]).samefile(image)
stats = {"base_bytes": image.stat().st_size, "iso_bytes": Path(str(base)+".iso").stat().st_size,
         "ready_definition": "QEMU launch to authenticated SSH, sudo and writable /work",
         "samples": []}
for run in ("first", "second", "restart"):
    data = read(run+".boot")
    sample = read(run+".guest")
    data.update({k: v for k, v in sample.items() if k.endswith("_bytes")})
    stats["samples"].append(dict(run=run, **data))
Path(str(base) + ".benchmarks.json").write_text(json.dumps(stats, indent=2) + "\n")
print("PASS independent overlays, one-shot enrollment, 20 GiB growth, persistence and benchmarks")
PY
