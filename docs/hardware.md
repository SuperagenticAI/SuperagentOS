# First hardware test

Use a dedicated machine on an isolated network. Access to the enrolled key
means unrestricted root access. Keep personal drives disconnected. Use wired
Ethernet with DHCP and a local display. Boot in UEFI mode with Secure Boot off.
Allow at least 3 GiB RAM. Generic ARM64 UEFI support varies by board.

## Start without installing

1. On a trusted operator computer, download the [v0.6.1 ZIP](https://github.com/SuperagenticAI/SuperagentOS/releases/tag/v0.6.1)
    and [verify the archive and its ISO](quickstart.md#download-and-check-the-image). Choose AMD64 for Intel and AMD PCs,
    or ARM64 for compatible AArch64 hardware. Compare the entire ISO digest
    with its line in the manifest. The media are unsigned.
2. Write the ISO as a disk image to a spare USB drive with a trusted imaging
    tool. Check the destination carefully. Imaging erases that USB drive.
3. Create a dedicated Ed25519 key on the operator computer. Keep the private
    file there. Put **only** the public key on a second removable FAT volume
    labeled `SAOS_SEED`, at the root as `agent.pub`. Check for hidden extensions.

    ```sh
    ssh-keygen -t ed25519 -f ~/.ssh/saos-test
    # Copy ~/.ssh/saos-test.pub to the second drive as agent.pub
    ```

4. Attach both drives before boot. Use the firmware's one-time boot menu to
    select the installer USB. The live system starts without installing.
    Check the [console](brand/README.md) for the address and fingerprint.
    If enrollment fails, check the seed label, key and removable status,
    then boot again. Never bypass fingerprint checks.
5. From the operator machine, substitute the actual address. Use a separate
    known-hosts file for the live session. Match the fingerprint on the monitor.

    ```sh
    ssh -o UserKnownHostsFile=~/.ssh/saos-live-hosts -o IdentitiesOnly=yes -i ~/.ssh/saos-test agent@ADDRESS
    ```

    In the SSH session, run these read-only checks.

    ```sh
    saos info | jq .
    saos disks
    ip -brief address
    getent hosts deb.debian.org
    python3 -c 'print(6 * 7)'
    ```

## Test persistence only after installation

Stop here if a disk identity is uncertain. The [installation procedure](installation.md)
requires a separate blank internal disk of at least 8 GiB. Installation
repartitions that entire disk and leaves it unencrypted. Do not copy a VM
device name onto physical hardware.

Once installed, power off and detach **both** drives. Boot the internal
disk. Check the new fingerprint on the monitor and use a separate SSH
known-hosts file for the installed system. In that SSH session run

```sh
cd /work
mktemp -d /work/boot-test.XXXXXX
```

Record the new directory name. Reboot with `sudo systemctl reboot`,
reconnect, confirm the host fingerprint stayed the same and check that
the recorded directory remains. Record the hardware model, release,
architecture, network adapter and any failed step. Keep private keys,
tokens and identifying logs out of bug reports.
