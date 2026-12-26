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
sha=$(sha256sum tests/service-fixture.py | cut -d' ' -f1)
suite=$(sha256sum "$tmp/suite.json" | cut -d' ' -f1)
rc=0
python3 -I tools/qa.py --arch "$arch" --image "$image" --image-sha256 "$image_sha" \
    --artifact tests/service-fixture.py --sha256 "$sha" --suite "$tmp/suite.json" \
    --evidence "$tmp/evidence" --sign-key "$tmp/controller" --topic fixture > "$tmp/public" || rc=$?
if ((rc)); then
    # Only this public fixture may display evidence in build logs.
    cat "$tmp/evidence/"*.json
    exit 1
fi
python3 -I tools/evidence.py "$tmp/evidence/"*.intoto.json --public-key "$tmp/controller.pub" \
    --image-sha256 "$image_sha" --sha256 "$sha" --suite-sha256 "$suite" \
    --receipt "$(python3 -c 'import json,sys;print(json.load(sys.stdin)["id"])' < "$tmp/public")"
echo "PASS HTTP holdouts, crash, VM reboot, state, signed evidence"
