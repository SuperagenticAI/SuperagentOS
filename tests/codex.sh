#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd /work
case "$2" in
    amd64) sha=237ce4730665925c4d49d870daf3a26605a24fdc60987abc939c47085ab44571 ;;
    arm64) sha=c023b0091a4ecbd300f3dccdda38c65b325149569afd3b23878a151ee6372c12 ;;
    *) exit 2 ;;
esac
curl -fsS --max-time 300 "$1/codex.tgz" -o codex.tgz
echo "$sha  codex.tgz" | sha256sum -c -
vendor="package/vendor/$(uname -m)-unknown-linux-musl"
tar xzf codex.tgz --strip-components=3 "$vendor/bin/codex" "$vendor/codex-resources/bwrap"
export PATH="/work/bin:/work/codex-resources:$PATH"
codex --version
python3 /work/agent.py
