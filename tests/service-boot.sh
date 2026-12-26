#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")/.."
arch=${ARCH:-$(dpkg --print-architecture)}
name=superagentos-$(<VERSION)-$arch
image=${QA_DISK:-out/$name.qcow2}
image_sha=$(awk '$2 ~ /[.]qcow2$/ {print $1}' "${image%.qcow2}.sha256")
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
ssh-keygen -q -t ed25519 -N '' -f "$tmp/controller"
cat > "$tmp/suite.json" <<'JSON'
{"adapter":"http","checks":[
  {"path":"/","status":200,"text":"ready"},
  {"method":"POST","path":"/value","body":{"cents":1700},"status":201,"text":"saved"},
  {"action":"crash"},
  {"path":"/value","status":200,"json":{"cents":1700}},
  {"action":"reboot"},
  {"path":"/value","status":200,"json":{"cents":1700}}
]}
JSON
cp "$tmp/suite.json" "$tmp/recovery.json"
program=tests/service-fixture.py
if [[ -n ${INVOICE_CANDIDATE:-} ]]; then
    program=$INVOICE_CANDIDATE
    cp tests/invoice-suite.json "$tmp/suite.json"
fi
revision=()
if [[ -n ${GITHUB_SHA:-} ]]; then revision=(--revision "$GITHUB_SHA"); fi
sha=$(sha256sum "$program" | cut -d' ' -f1)
suite=$(sha256sum "$tmp/suite.json" | cut -d' ' -f1)
rc=0
python3 -I tools/qa.py --arch "$arch" --image "$image" --image-sha256 "$image_sha" \
    --artifact "$program" --sha256 "$sha" --suite "$tmp/suite.json" \
    --evidence "$tmp/evidence" --sign-key "$tmp/controller" --topic fixture "${revision[@]}" > "$tmp/public" || rc=$?
if ((rc)); then
    # Only this public fixture may display evidence in build logs.
    cat "$tmp/evidence/"*.json
    exit 1
fi
python3 -I tools/evidence.py "$tmp/evidence/"*.intoto.json --public-key "$tmp/controller.pub" \
    --image-sha256 "$image_sha" --sha256 "$sha" --suite-sha256 "$suite" \
    "${revision[@]}" --receipt "$(python3 -c 'import json,sys;print(json.load(sys.stdin)["id"])' < "$tmp/public")"
if [[ -n ${INVOICE_CANDIDATE:-} ]]; then
    # Only these public contract checks use a disposable signing key.
    mkdir -p "out/public-$arch"
    cp "$tmp/controller.pub" "$tmp/public" "$tmp/evidence/"*.intoto.json* "out/public-$arch/"
    cp "$program" "out/public-$arch/invoice.py"
    cp "$tmp/suite.json" "out/public-$arch/suite.json"
    printf '%s  disk.qcow2\n' "$image_sha" > "out/public-$arch/image.sha256"
    echo "PASS invoicing example verified independently $sha"
fi
echo "PASS HTTP holdouts, crash, VM reboot, state, signed evidence"

# Prove the gate rejects a healthy-looking service that keeps data across a
# process crash but loses it across reboot. Only the final GET should fail.
sed 's|^store = Path("value")$|store = Path("/proc/sys/kernel/random/boot_id").read_text().strip()\nstore = Path(store)|' \
    tests/service-fixture.py > "$tmp/volatile"
bad_sha=$(sha256sum "$tmp/volatile" | cut -d' ' -f1)
bad_suite=$(sha256sum "$tmp/recovery.json" | cut -d' ' -f1)
rc=0
python3 -I tools/qa.py --arch "$arch" --image "$image" --image-sha256 "$image_sha" \
    --artifact "$tmp/volatile" --sha256 "$bad_sha" --suite "$tmp/recovery.json" \
    --evidence "$tmp/rejected" --sign-key "$tmp/controller" --topic lost-state \
    > "$tmp/rejection" || rc=$?
test "$rc" = 1
id=$(python3 - "$tmp" <<'PY'
import json, sys
from pathlib import Path
folder = Path(sys.argv[1])
receipt = json.loads((folder / "rejection").read_bytes())
assert set(receipt) == {"verdict", "id", "artifact_sha256"}
record = json.loads((folder / "rejected" / (receipt["id"] + ".json")).read_bytes())
assert record["verdict"] == receipt["verdict"] == "fail"
assert [c["passed"] for c in record["checks"]] == [True]*5 + [False]
assert record["checks"][-1]["status"] == 200
print(receipt["id"])
PY
)
test -s "$tmp/rejected/$id.intoto.json.sig"
if python3 -I tools/evidence.py "$tmp/rejected/$id.intoto.json" --public-key "$tmp/controller.pub" \
    --image-sha256 "$image_sha" --sha256 "$bad_sha" --suite-sha256 "$bad_suite" --receipt "$id"; then
    exit 1
fi
echo "PASS rejected signed service that lost state on reboot"
