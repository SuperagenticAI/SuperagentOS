# Install from the UEFI ISO

For the preinstalled VM template, follow [First Linux VM](quickstart.md).
The ISO starts a live environment. Booting it by itself leaves the target
disk untouched. Installation **repartitions an entire disk and leaves it
unencrypted**. Use a dedicated machine and disconnect unrelated disks.
Read the [hardware checklist](hardware.md) before preparing physical media.

## Requirements

Use a UEFI VM or generic UEFI machine with Secure Boot off, at least 3 GiB RAM,
a supported Ethernet adapter with DHCP, and a separate blank internal disk of
at least 8 GiB. For an ARM machine the firmware and hardware must support a
generic Debian arm64 kernel. Board-specific boot chains, legacy BIOS, encrypted
targets, Wi-Fi provisioning, dual boot and upgrades from another OS are outside
this release. No physical disks were used for development.

## Enroll the operator and inspect the disk

1. Verify the matching ISO against a trusted checksum file. Create a separate
    seed using **one OpenSSH Ed25519 public key**. Keep its private half on the
    trusted operator machine. From the source checkout, with Python 3,
    Make and xorriso installed, run the following command.

    ```sh
    make seed KEY=/path/to/operator.pub
    ```

2. Attach the OS ISO and `out/seed.iso` as separate read-only virtual CD drives.
    For compatible bare metal, use trusted UEFI installation media and a second
    removable ISO9660 or FAT volume labeled `SAOS_SEED` containing only `agent.pub` at its
    root. Boot the OS media. The live system waits for the seed and prints its
    SSH host fingerprint to the console. A missing or invalid seed blocks SSH.
    Protect access to the boot media and console. A substituted seed grants root.
3. Find the DHCP lease for `superagentos`. Connect as `agent` with the matching
    private key and compare the Ed25519 fingerprint with the trusted console.
    Inspect the machine and verify the exact target's serial and size.

    ```sh
    saos info
    saos disks
    sudo sa-install /dev/vda
    ```

4. The last command is inspection only. **Only in a disposable VM where
    /dev/vda is the designated blank disk**, repeat the device to confirm.

    ```sh
    sudo sa-install /dev/vda --confirm-blank /dev/vda
    sudo systemctl poweroff
    ```

    The installer accepts direct virtio, SATA/SCSI, eMMC and NVMe whole disks.
    It refuses mounted, partitioned, USB, removable, read-only and signature-bearing
    devices. These checks cannot detect all valuable raw data. There is no force
    option. On failure, inspect the console and disk state before retrying.
5. Remove both media. Boot the installed disk. Verify the **new** host
    fingerprint on the console before trusting it. Installation extracts the
    clean SquashFS and transfers only the enrolled public key. Changes made to
    the live overlay are discarded. The installed key lives at
    `/etc/superagentos/authorized_keys`. A new seed cannot replace it at reboot.

## Disk layout and maintenance

The disk contains a 512 MiB FAT32 EFI system partition and an ext4 root spanning
the remaining space. GRUB loads Debian's current kernel and initramfs symlinks by
filesystem UUID. No EFI variable registration or install-time download is needed.
Use `sudo apt-get update` and `sudo apt-get upgrade` for Debian updates. Keep
recovery media and backups. The embedded GRUB image and SuperagentOS overlay
are not refreshed by APT. There is no automatic rollback.
