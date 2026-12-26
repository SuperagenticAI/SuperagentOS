#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Disposable installed guest only. Mount the actual overlay, verify a remount.
set -euo pipefail
test -d /work
export SAOS_WORK_ROOT
SAOS_WORK_ROOT=$(mktemp -d /work/overlay.XXXXXX)
saos workspace create source
echo original > "$SAOS_WORK_ROOT/source/result"
saos checkpoint save source base
saos checkpoint fork source base child --overlay
test "$(findmnt -no FSTYPE "$SAOS_WORK_ROOT/child")" = overlay
saos exec --workspace child -- bash -c 'echo independent > result'
saos workspace unmount child
saos workspace mount child
test "$(cat "$SAOS_WORK_ROOT/child/result")" = independent
test "$(cat "$SAOS_WORK_ROOT/source/result")" = original
saos workspace unmount child
echo "PASS persistent OverlayFS branch and unchanged source"
