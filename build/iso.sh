#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Native, disposable Linux builder. All image construction uses ordinary files.
set -euo pipefail
umask 022
cd "$(dirname "$0")/.."
[[ $(uname -s) == Linux && $EUID == 0 ]] || {
    echo "Use a dedicated Linux builder as root" >&2
    exit 1
}
arch=$(dpkg --print-architecture)
[[ $arch == amd64 || $arch == arm64 ]]
work=$(mktemp -d /var/tmp/superagentos.XXXXXXXX)
trap 'rm -rf --one-file-system -- "$work"' EXIT
bash build/bootstrap.sh "$work"
bash build/media.sh "$work"
bash build/disk.sh "$work"
