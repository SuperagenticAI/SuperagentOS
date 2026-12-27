#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build a second, disk-bootable image from the same fresh native staging tree.
# No loop devices, host partitions, running guests or enrolled disks.
set -euo pipefail
work=${1:?private staging directory required}
root="$work/root"
[[ $EUID == 0 && $work == /var/tmp/superagentos.* && -d $root && ! -e $work/vm ]]
arch=$(dpkg --print-architecture)
case "$arch" in
    amd64) efi=x86_64-efi; filename=BOOTX64.EFI; serial=ttyS0 ;;
    arm64) efi=arm64-efi; filename=BOOTAA64.EFI; serial=ttyAMA0 ;;
    *) exit 2 ;;
esac
name="superagentos-$(<VERSION)-$arch"
vm="$work/vm"
mkdir "$vm"
root_id=$(cat /proc/sys/kernel/random/uuid)
esp_id=$(cat /proc/sys/kernel/random/uuid)
# This tree is preconfigured. Preserve its service policy instead of running
# preset-all and Debian's competing sshd-keygen on a missing machine-id.
# With no machine-id file, PID 1 needs a writable root to create one
# before networkd starts. The explicit marker gates enrollment.
cat "$root/usr/local/lib/superagentos/boot.cfg" > "$root/tmp/disk.cfg"
cat >> "$root/tmp/disk.cfg" <<CFG
echo 'Virtual machine  /  $arch'
search --no-floppy --fs-uuid --set=root $root_id
linux /vmlinuz root=UUID=$root_id rw rootwait systemd.condition_first_boot=no console=tty0 console=$serial,115200n8
initrd /initrd.img
boot
CFG
chroot "$root" grub-mkstandalone --format="$efi" --locales="" --fonts="" \
    --modules="part_gpt ext2 search search_fs_uuid linux normal" \
    --output=/tmp/disk.efi "boot/grub/grub.cfg=/tmp/disk.cfg"
mv "$root/tmp/disk.efi" "$vm/$filename"
if [[ $arch == arm64 && ${SAOS_APPLE_RAW:-0} == 1 ]]; then
    sed -i 's/console=ttyAMA0,115200n8$/console=hvc0/' "$root/tmp/disk.cfg"
    grep -q ' console=hvc0$' "$root/tmp/disk.cfg"
    chroot "$root" grub-mkstandalone --format="$efi" --locales="" --fonts="" \
        --modules="part_gpt ext2 search search_fs_uuid linux normal" \
        --output=/tmp/apple.efi "boot/grub/grub.cfg=/tmp/disk.cfg"
    mv "$root/tmp/apple.efi" "$vm/apple.efi"
fi
rm "$root/tmp/disk.cfg"
# All identities are generated independently in writable instance overlays.
rm -f "$root/etc/machine-id" "$root/var/lib/dbus/machine-id" \
    "$root/var/lib/systemd/random-seed" "$root"/etc/ssh/ssh_host_*
[[ ! -e $root/etc/superagentos/authorized_keys ]]
install -m0600 /dev/null "$root/etc/superagentos/first-boot"
mkdir -p "$root/boot/efi"
cat > "$root/etc/fstab" <<FSTAB
UUID=$root_id / ext4 defaults,errors=remount-ro 0 1
PARTUUID=$esp_id /boot/efi vfat umask=0077 0 2
FSTAB
chmod 0644 "$root/etc/fstab"

# 8 GiB GPT. 1 MiB gap, 128 MiB EFI, 8062 MiB ext4, 1 MiB tail.
truncate -s 8G "$vm/disk.raw"
sfdisk --no-reread --no-tell-kernel "$vm/disk.raw" <<GPT
label: gpt
start=2048, size=262144, type=U, uuid=$esp_id
start=264192, size=16510976, type=L
GPT
truncate -s 128M "$vm/esp.img"
mformat -F -i "$vm/esp.img" -v SAOS_EFI ::
mmd -i "$vm/esp.img" ::/EFI ::/EFI/BOOT
mcopy -i "$vm/esp.img" "$vm/$filename" "::/EFI/BOOT/$filename"
truncate -s 8062M "$vm/root.img"
mke2fs -t ext4 -q -F -L SAOS_ROOT -U "$root_id" -d "$root" "$vm/root.img"
dd if="$vm/esp.img" of="$vm/disk.raw" bs=1M seek=1 conv=sparse,notrunc status=none
dd if="$vm/root.img" of="$vm/disk.raw" bs=1M seek=129 conv=sparse,notrunc status=none
qemu-img convert -f raw -O qcow2 -c "$vm/disk.raw" "$vm/$name.qcow2"
mv "$vm/$name.qcow2" "out/$name.qcow2"
(cd out && sha256sum "$name.iso" "$name.packages.tsv" "$name.qcow2" > "$name.sha256")

# Finish the Linux artifacts first. Only the Apple ESP uses the Virtio console.
if [[ -f $vm/apple.efi ]]; then
    mcopy -o -i "$vm/esp.img" "$vm/apple.efi" "::/EFI/BOOT/$filename"
    dd if="$vm/esp.img" of="$vm/disk.raw" bs=1M seek=1 conv=notrunc status=none
    mv "$vm/disk.raw" "$vm/$name-apple.raw"
    gzip -n -6 -c "$vm/$name-apple.raw" > "$vm/$name-apple.raw.gz"
    (cd "$vm" && sha256sum "$name-apple.raw.gz" "$name-apple.raw" > "$name-apple.sha256")
    mv "$vm/$name-apple.raw.gz" "$vm/$name-apple.sha256" out/
fi
