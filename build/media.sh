#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Finish a pristine bootstrap tree, then create hybrid optical/USB media.
set -euo pipefail
umask 022
cd "$(dirname "$0")/.."
work=${1:?missing staging directory}
[[ $EUID == 0 && $work == /* && -d $work/root && ! -e $work/media ]]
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
root="$work/root"
media="$work/media"
mkdir -p "$media/live" "$media/boot"


# Do not import the checkout owner's uid, gid or private umask into /etc.
while IFS= read -r -d '' file; do
    [[ $file == rootfs/* && -f $file && ! -L $file ]]
    install -Dm644 "$file" "$root/${file#rootfs/}"
done < <(tr '\n' '\0' < build/overlay.list)
install -Dm644 LICENSE "$root/usr/share/doc/superagentos/LICENSE"
install -Dm644 NOTICE "$root/usr/share/doc/superagentos/NOTICE"
install -Dm644 docs/brand/superagentos.svg "$root/usr/share/icons/hicolor/scalable/apps/superagentos.svg"
install -Dm644 VERSION "$root/etc/superagentos/version"
chmod 0440 "$root/etc/sudoers.d/90-superagentos"
chmod 0755 "$root/usr/local/lib/superagentos/enroll" "$root/usr/local/bin/saos" \
    "$root/usr/local/sbin/sa-install" "$root/usr/local/bin/saos-probe"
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
LOGO=superagentos
ANSI_COLOR="1;35"
EOF

chroot "$root" /bin/bash -euo pipefail <<'GUEST'
useradd --create-home --user-group --shell /bin/bash agent
install -d -o agent -g agent -m 0700 /home/agent/.local /home/agent/.local/bin
printf '\n. /usr/local/lib/superagentos/welcome.bash\n' >> /home/agent/.bashrc
# The agent login shell provides its own greeting. Keep SSH authentication intact.
: > /etc/motd
if test -f /etc/update-motd.d/10-uname; then chmod -x /etc/update-motd.d/10-uname; fi
passwd -l agent
passwd -l root
install -d -o agent -g agent -m 0750 /work
ln -s /work /home/agent/work
install -d /var/lib/systemd/linger
touch /var/lib/systemd/linger/agent
visudo -c
systemctl set-default multi-user.target
systemctl disable ssh.socket
systemctl mask ssh.socket sshd-keygen.service sleep.target suspend.target hibernate.target hybrid-sleep.target
systemctl enable systemd-networkd.service systemd-resolved.service systemd-timesyncd.service \
    nftables.service ssh.service
# No operator keys, host keys, random seed or build-machine identity in the ISO.
rm -f /etc/ssh/ssh_host_* /var/lib/systemd/random-seed /var/lib/dbus/machine-id
: > /etc/machine-id
ln -s /etc/machine-id /var/lib/dbus/machine-id
apt-get clean
rm -rf /var/lib/apt/lists/*
rm -f /var/log/apt/* /var/log/dpkg.log /var/log/bootstrap.log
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
cat "$root/usr/local/lib/superagentos/boot.cfg" > "$root/tmp/live.cfg"
cat >> "$root/tmp/live.cfg" <<EOF
echo 'Live installer  /  $version  /  $arch'
search --no-floppy --file --set=root /live/SuperagentOS
linux /live/vmlinuz boot=live noeject noswap console=tty0 console=$serial,115200n8
initrd /live/initrd.img
boot
EOF
chroot "$root" grub-mkstandalone --format="$efi" --locales="" --fonts="" \
    --modules="part_gpt part_msdos fat iso9660 search search_fs_file linux normal" \
    --output=/tmp/live.efi "boot/grub/grub.cfg=/tmp/live.cfg"
install -Dm644 "$root/tmp/live.efi" "$media/EFI/BOOT/$filename"
rm "$root/tmp/live.efi" "$root/tmp/live.cfg"

# shellcheck disable=SC2016 # These variables are dpkg-query fields.
chroot "$root" dpkg-query -W -f='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\n' \
    | LC_ALL=C sort > "$media/packages.tsv"
mksquashfs "$root" "$media/live/filesystem.squashfs" -root-mode 755 -root-uid 0 -root-gid 0 \
    -noappend -comp zstd -Xcompression-level 6 -no-progress
(cd "$media/live" && sha256sum filesystem.squashfs > filesystem.sha256)
bash build/pack.sh "$media" "$filename" "$work/$name.iso"
cp "$media/packages.tsv" "out/$name.packages.tsv"
mv "$work/$name.iso" "out/$name.iso"
(cd out && sha256sum "$name.iso" "$name.packages.tsv" > "$name.sha256")
