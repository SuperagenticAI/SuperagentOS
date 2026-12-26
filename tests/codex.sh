#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd /work
case "$2" in
    amd64) sha=237ce4730665925c4d49d870daf3a26605a24fdc60987abc939c47085ab44571 ;;
    arm64) sha=c023b0091a4ecbd300f3dccdda38c65b325149569afd3b23878a151ee6372c12 ;;
    *) exit 2 ;;
esac
archive=$(jq -r --arg arch "$2" '.codex[$arch][0].url | split("/") | last' /usr/local/lib/superagentos/packages.json)
curl -fsS --max-time 300 "$1/codex.tgz" -o "$archive"
echo "$sha  $archive" | sha256sum -c -
saos agent install codex --offline-dir /work --apply | jq -e '.packages[0].action == "installed"'
saos ready --agent codex --json | jq -e '.ready'
export PATH="$HOME/.local/bin:$PATH"
saos agent run codex -- --version
python3 /work/agent.py
