#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# This driver and the worker belong to the builder. Keep holdouts elsewhere.
set -euo pipefail
worker=$(realpath "$(dirname "$0")/invoice-worker.py")
project=${1:-invoice-demo}
saos workspace create "$project" >/dev/null
roles=()
for role in ledger money storage api view; do roles+=(--role "$role=$worker"); done
saos task run 'Build a headless invoicing service with persistent integer-cent totals' \
    --worker "$worker" --workspace "$project" --overlay --jobs 3 \
    --max-depth 2 --max-tasks 6 --timeout 600 "${roles[@]}"
