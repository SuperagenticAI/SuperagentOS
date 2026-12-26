#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run inside the disposable installed guest. The guest verifies every wheel again.
set -euo pipefail
lock=/usr/local/lib/superagentos/packages.json
cache=$(mktemp -d)
trap 'rm -rf -- "$cache"' EXIT
jq -er --arg arch "$2" '.monty[$arch][].url | split("/") | last' "$lock" > "$cache/files"
while read -r file; do
    curl -fsS --max-time 120 "$1/$file" -o "$cache/$file"
done < "$cache/files"
saos runtime install monty --offline-dir "$cache" --apply | jq -e '.packages[0].verified'
saos ready --runtime monty --json | jq -e '.ready and any(.checks[]; .name == "monty" and .verified)'
printf '%s\n' 'print(6*7)' | saos monty | jq -e '.ok and .version == "1.7.0" and .stdout == "42\n"'
for code in "import subprocess" "print(open('/etc/os-release').read())"; do
    rc=0
    printf '%s\n' "$code" | saos monty > "$cache/result" || rc=$?
    test "$rc" = 1
    jq -e '.runtime == "monty" and (.ok | not) and .exit_code != 0 and .stdout == ""' "$cache/result"
done
echo "PASS real Monty computation, unsupported import and host file denial on $2"
