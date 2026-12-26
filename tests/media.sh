#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Inspect an ISO without mounting it or executing any code from the image.
set -euo pipefail
cd "$(dirname "$0")/.."
arch=${ARCH:-$(dpkg --print-architecture)}
case "$arch" in
    amd64) file=BOOTX64.EFI ;;
    arm64) file=BOOTAA64.EFI ;;
    *) exit 2 ;;
esac
name=superagentos-$(<VERSION)-$arch
(cd out && sha256sum -c "$name.sha256")
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
xorriso -report_about WARNING -osirrox on -indev "out/$name.iso" \
    -extract /boot/esp.img "$tmp/esp.img" \
    -extract "/EFI/BOOT/$file" "$tmp/$file" \
    -extract /packages.tsv "$tmp/packages.tsv" \
    -extract /live/filesystem.squashfs "$tmp/filesystem.squashfs" \
    -extract /live/filesystem.sha256 "$tmp/filesystem.sha256" \
    -report_el_torito plain -report_system_area plain > "$tmp/report"
grep -E 'El Torito boot img.*UEFI' "$tmp/report"
grep -F 'EFI boot partition' "$tmp/report"
mcopy -i "$tmp/esp.img" "::/EFI/BOOT/$file" "$tmp/loader"
cmp "$tmp/$file" "$tmp/loader"
cmp "out/$name.packages.tsv" "$tmp/packages.tsv"
(cd "$tmp" && sha256sum -c filesystem.sha256)
fs="$tmp/filesystem.squashfs"
unsquashfs -cat "$fs" etc/os-release | grep -Fx "BUILD_ID=\"$name\""
unsquashfs -cat "$fs" usr/share/icons/hicolor/scalable/apps/superagentos.svg | cmp docs/brand/superagentos.svg -
unsquashfs -cat "$fs" home/agent/.bashrc | grep -Fx '. /usr/local/lib/superagentos/welcome.bash'
unsquashfs -cat "$fs" etc/machine-id > "$tmp/machine-id"
test ! -s "$tmp/machine-id"
# The installed root inherits these attributes when the installer extracts it.
unsquashfs -lln -max-depth 1 "$fs" > "$tmp/root-mode"
grep -Eq '^drwxr-xr-x[[:space:]]+0/0[[:space:]].* squashfs-root$' "$tmp/root-mode"
unsquashfs -cat "$fs" etc/superagentos/version | cmp VERSION -
unsquashfs -lln "$fs" > "$tmp/list"
grep -Eq '^-rw-r--r-- +0/0 +.* squashfs-root/etc/superagentos/version$' "$tmp/list"
for program in bin/saos bin/saos-probe sbin/sa-install lib/superagentos/enroll; do
    grep -Eq "^-rwxr-xr-x +0/0 +.* squashfs-root/usr/local/$program$" "$tmp/list"
done
if grep -E '/(authorized_keys2?|ssh_host_.*_key([.]pub)?|random-seed)$' "$tmp/list"; then
    echo "Found embedded machine identity" >&2
    exit 1
fi
while read -r source; do
    unsquashfs -cat "$fs" "${source#rootfs/}" | cmp "$source" -
done < build/overlay.list
echo "PASS $name: EFI, filesystem, manifest, identity and guest programs"
python3 tests/disk.py "out/$name.qcow2" "$tmp"

# Published v0.5.0 release asset sizes in bytes. Report growth for human review.
if [[ -n ${GITHUB_STEP_SUMMARY:-} ]]; then
    python3 - "$name" "$arch" <<'PY' | tee -a "$GITHUB_STEP_SUMMARY"
from pathlib import Path
import sys
name, arch = sys.argv[1:]
baseline = {"amd64": (377405440, 334364672), "arm64": (393877504, 329646080)}
print(f"### {arch} image sizes compared with v0.5.0\n")
print("| Image | Bytes | Change |\n| --- | ---: | ---: |")
for suffix, old in zip(("iso", "qcow2"), baseline[arch]):
    size = Path("out", f"{name}.{suffix}").stat().st_size
    print(f"| {suffix} | {size:,} | {size / old - 1:+.2%} |")
PY
fi
