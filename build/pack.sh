#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Author the same UEFI application for optical and removable disk boot.
set -euo pipefail
media=$1
filename=$2
output=$3
# El Torito stores the 512-byte sector count in a 16-bit field.
esp="$media/boot/esp.img"
truncate -s 16M "$esp"
mformat -i "$esp" -v SAOS_EFI ::
mmd -i "$esp" ::/EFI ::/EFI/BOOT
mcopy -i "$esp" "$media/EFI/BOOT/$filename" "::/EFI/BOOT/$filename"
xorriso -as mkisofs -r -J -iso-level 3 -V SUPERAGENTOS \
    -e boot/esp.img -no-emul-boot -efi-boot-part --efi-boot-image \
    --protective-msdos-label -o "$output" "$media"
