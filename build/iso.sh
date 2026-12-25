#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Native, disposable Linux builder. All image construction uses ordinary files.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(uname -s) == Linux && $EUID == 0 ]] || {
    echo "Use a dedicated Linux builder as root" >&2
    exit 1
}
arch=$(dpkg --print-architecture)
case "$arch" in
    amd64) efi=x86_64-efi; filename=BOOTX64.EFI; serial=ttyS0 ;;
    arm64) efi=arm64-efi; filename=BOOTAA64.EFI; serial=ttyAMA0 ;;
    *) echo "Supported native architectures are amd64 and arm64" >&2; exit 1 ;;
esac
version=$(<VERSION)
[[ $version =~ ^[0-9][0-9a-z.-]+$ ]]
name="superagentos-$version-$arch"
mkdir -p out
work=$(mktemp -d /var/tmp/superagentos.XXXXXXXX)
trap 'rm -rf --one-file-system -- "$work"' EXIT
root="$work/root"
media="$work/media"
mkdir -p "$media/live" "$media/boot"

# Use Debian's trust roots even when the build runner is Ubuntu.
# https://packages.debian.org/trixie/all/debian-archive-keyring/download
curl --fail --show-error --silent --location --retry 3 --proto '=https' \
    https://deb.debian.org/debian/pool/main/d/debian-archive-keyring/debian-archive-keyring_2025.1_all.deb \
    -o "$work/keys.deb"
echo "9ea7778e443144ca490668737a8ab22dd3e748bb99e805e22ec055abeb3c7fac  $work/keys.deb" | sha256sum -c -
dpkg-deb -x "$work/keys.deb" "$work/keys"
keyring="$work/keys/usr/share/keyrings/debian-archive-keyring.gpg"

packages=$(paste -sd, build/packages)
mmdebstrap --mode=root --format=directory --variant=minbase \
    --keyring="$keyring" --components=main \
    --include="$packages,linux-image-$arch,grub-efi-$arch-bin" \
    --customize-hook='chroot "$1" update-initramfs -u -k all' \
    trixie "$root" \
    'deb https://deb.debian.org/debian trixie main' \
    'deb https://deb.debian.org/debian trixie-updates main' \
    'deb https://deb.debian.org/debian-security trixie-security main'

cp -a rootfs/. "$root/"
install -Dm644 LICENSE "$root/usr/share/doc/superagentos/LICENSE"
install -Dm644 NOTICE "$root/usr/share/doc/superagentos/NOTICE"
install -Dm644 VERSION "$root/etc/superagentos/version"
chmod 0440 "$root/etc/sudoers.d/90-superagentos"
chmod 0755 "$root/usr/local/lib/superagentos/enroll" "$root/usr/local/bin/saos" \
    "$root/usr/local/sbin/sa-install"
# Replace Debian's symlink without modifying the vendor release file.
rm -f "$root/etc/os-release" "$root/etc/resolv.conf"
ln -s /run/systemd/resolve/stub-resolv.conf "$root/etc/resolv.conf"
cat > "$root/etc/os-release" <<EOF
NAME="SuperagentOS"
PRETTY_NAME="SuperagentOS $version"
ID=superagentos
ID_LIKE=debian
VERSION_ID="$version"
VERSION_CODENAME=trixie
BUILD_ID="$name"
EOF

chroot "$root" /bin/bash -euo pipefail <<'GUEST'
useradd --create-home --user-group --shell /bin/bash agent
passwd -l agent
passwd -l root
install -d -o agent -g agent -m 0750 /work
ln -s /work /home/agent/work
install -d /var/lib/systemd/linger
touch /var/lib/systemd/linger/agent
visudo -c
systemctl set-default multi-user.target
systemctl disable ssh.socket || true
systemctl mask ssh.socket sleep.target suspend.target hibernate.target hybrid-sleep.target
systemctl enable systemd-networkd.service systemd-resolved.service systemd-timesyncd.service \
    nftables.service ssh.service
# No operator keys, host keys, random seed or build-machine identity in the ISO.
rm -f /etc/ssh/ssh_host_* /var/lib/systemd/random-seed /var/lib/dbus/machine-id
: > /etc/machine-id
ln -s /etc/machine-id /var/lib/dbus/machine-id
apt-get clean
GUEST

# Debian keeps these aliases current on kernel upgrades.
kernels=("$root"/boot/vmlinuz-*)
[[ ${#kernels[@]} == 1 && -f ${kernels[0]} ]]
kernel=${kernels[0]##*/vmlinuz-}
for f in vmlinuz initrd.img; do
    test -s "$root/boot/$f-$kernel"
    ln -sfn "boot/$f-$kernel" "$root/$f"
    cp "$root/boot/$f-$kernel" "$media/live/$f"
done
chroot "$root" lsinitramfs /initrd.img > "$work/initrd-list"
grep -qx 'scripts/live' "$work/initrd-list"

# UEFI removable-media path. GRUB boots directly, with no interactive menu.
echo "$name" > "$media/live/SuperagentOS"
cat > "$root/tmp/live.cfg" <<EOF
search --no-floppy --file --set=root /live/SuperagentOS
linux /live/vmlinuz boot=live noeject noswap console=tty0 console=$serial,115200n8
initrd /live/initrd.img
boot
EOF
chroot "$root" grub-mkstandalone --format="$efi" --locales="" --fonts="" \
    --modules="part_gpt part_msdos fat iso9660 search search_fs_file linux normal" \
    --output=/tmp/live.efi "boot/grub/grub.cfg=/tmp/live.cfg"
esp="$media/boot/esp.img"
truncate -s 32M "$esp"
mformat -i "$esp" -v SAOS_EFI ::
mmd -i "$esp" ::/EFI ::/EFI/BOOT
mcopy -i "$esp" "$root/tmp/live.efi" "::/EFI/BOOT/$filename"
rm "$root/tmp/live.efi" "$root/tmp/live.cfg"

chroot "$root" dpkg-query -W -f='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n' \
    | LC_ALL=C sort > "$media/packages.tsv"
mksquashfs "$root" "$media/live/filesystem.squashfs" -noappend -comp zstd -no-progress
(cd "$media/live" && sha256sum filesystem.squashfs > filesystem.sha256)
xorriso -as mkisofs -r -J -iso-level 3 -V SUPERAGENTOS \
    -e boot/esp.img -no-emul-boot -efi-boot-part --efi-boot-image \
    --protective-msdos-label -o "$work/$name.iso" "$media"
cp "$media/packages.tsv" "out/$name.packages.tsv"
mv "$work/$name.iso" "out/$name.iso"
(cd out && sha256sum "$name.iso" "$name.packages.tsv" > "$name.sha256")
