#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Called by iso.sh in a new, private staging directory.
set -euo pipefail
umask 022
cd "$(dirname "$0")/.."
work=${1:?missing staging directory}
arch=$(dpkg --print-architecture)
[[ $EUID == 0 && $work == /* && ! -e "$work/root" ]]
# Use Debian's trust roots even when the build runner is Ubuntu.
# https://packages.debian.org/trixie/all/debian-archive-keyring/download
if [[ -n ${SAOS_KEYRING_DEB:-} ]]; then
    cp "$SAOS_KEYRING_DEB" "$work/keys.deb"
else
    # Debian's live pool can prune old versions. Verify either source below.
    keypath=pool/main/d/debian-archive-keyring/debian-archive-keyring_2025.1_all.deb
    for mirror in https://deb.debian.org/debian https://snapshot.debian.org/archive/debian/20250510T000000Z; do
        if curl -fsSL --retry 2 --proto '=https' --proto-redir '=https' \
            "$mirror/$keypath" -o "$work/keys.deb"; then break; fi
    done
fi
echo "9ea7778e443144ca490668737a8ab22dd3e748bb99e805e22ec055abeb3c7fac  $work/keys.deb" | sha256sum -c -
dpkg-deb -x "$work/keys.deb" "$work/keys"
keyring="$work/keys/usr/share/keyrings/debian-archive-keyring.gpg"


sources=(
    'deb https://deb.debian.org/debian trixie main'
    'deb https://deb.debian.org/debian trixie-updates main'
    'deb https://deb.debian.org/debian-security trixie-security main'
)
# An offline mirror can supply a single signed stable suite. Never bake
# its address or the builder's apt configuration into the installed system.
repos=("${sources[@]}")
if [[ -n ${SAOS_MIRROR:-} ]]; then
    [[ $SAOS_MIRROR =~ ^https?://[a-zA-Z0-9.:/_-]+$ ]] || exit 2
    repos=("deb $SAOS_MIRROR trixie main")
fi
packages=$(paste -sd, build/packages)
# The hook runs inside mmdebstrap, which supplies $1.
# shellcheck disable=SC2016
mmdebstrap --mode=root --format=directory --variant=minbase \
    --keyring="$keyring" --components=main \
    --include="$packages,linux-image-$arch,grub-efi-$arch-bin" \
    --customize-hook='chroot "$1" update-initramfs -u -k all' \
    trixie "$work/root" "${repos[@]}"
printf '%s\n' "${sources[@]}" > "$work/root/etc/apt/sources.list"
