#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Two disposable guests. No application code runs on the controller.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
image="out/superagentos-$(cat VERSION)-amd64.qcow2"
sha() { sha256sum "$1" | cut -d' ' -f1; }
disk=$(sha "$image")
git init -q -b main "$tmp/src"
cat > "$tmp/src/app" <<'PY'
#!/usr/bin/python3
from pricing import total
print(total(int(input())))
PY
echo 'def total(n): return n * 12' > "$tmp/src/pricing.py"
cat > "$tmp/src/Makefile" <<'MAKE'
candidate:
	mkdir dist
	install -m 755 app dist/candidate
	install -m 644 pricing.py dist/
MAKE
git -C "$tmp/src" add .
git -C "$tmp/src" -c user.name=Fixture -c user.email=fixture@example.invalid commit -qm fixture
git -C "$tmp/src" bundle create "$tmp/source.bundle" --all
revision=$(git -C "$tmp/src" rev-parse HEAD)
common=(--arch amd64 --format project --image "$image" --image-sha256 "$disk" --revision "$revision")
python3 -I tools/build-candidate.py "${common[@]}" --bundle "$tmp/source.bundle" \
    --sha256 "$(sha "$tmp/source.bundle")" --output "$tmp/app.zip"
printf '%s' '[{"stdin":"7","stdout":"84\n"}]' > "$tmp/suite"
ssh-keygen -q -t ed25519 -N '' -f "$tmp/key"
python3 -I tools/qa.py "${common[@]}" --artifact "$tmp/app.zip" --sha256 "$(sha "$tmp/app.zip")" \
    --suite "$tmp/suite" --evidence "$tmp/evidence" --sign-key "$tmp/key" > "$tmp/public"
id=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' < "$tmp/public")
python3 -I tools/evidence.py "$tmp/evidence/$id.intoto.json" --format project \
    --receipt "$id" --revision "$revision" --image-sha256 "$disk" --public-key "$tmp/key.pub" \
    --sha256 "$(sha "$tmp/app.zip")" --suite-sha256 "$(sha "$tmp/suite")"
echo "PASS offline Git project build, multi-file guest installation and signed CLI check"
