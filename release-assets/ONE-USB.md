# One USB for a SuperagentOS 0.5.0 AMD64 hardware trial

This optional helper builds a personal USB image from the exact released AMD64
ISO and one Ed25519 **public** key. The original ISO stays unchanged. The image
contains separate UEFI, live system and enrollment partitions on the same stick.
The standard hardware guide describes the alternative two-drive procedure.

Use a trusted operator computer with Python 3.11+, OpenSSH, Git and xorriso.
On Debian 13 or Ubuntu 24.04 the packages are python3, openssh-client, git
and xorriso. Use a clean checkout of the release. Download single-usb.py,
superagentos-0.5.0-amd64.iso and SHA256SUMS from the v0.5.0 release.
Verify both downloaded files against the trusted checksums before running code.

1. Keep the private key on your operator computer. Generate a new dedicated
   key if you do not already have one. Never overwrite an existing key.

   ```sh
   ssh-keygen -t ed25519 -f ~/.ssh/saos-test
   ```

2. In the repository at commit 27e3a1d0bdabcd6350d83816f42967cd574e76ce,
   put the helper and ISO in the root beside the tools directory, then run

   ```sh
   python3 single-usb.py superagentos-0.5.0-amd64.iso ~/.ssh/saos-test.pub
   ```

   The helper uses tools/seed.py. It verifies the ISO digest, validates the
   public key, writes a new regular file and prints its SHA-256. It needs no
   root access. The digest of this personalized image will differ from the ISO.
   Do not redistribute the resulting image.

3. Back up the removable USB drive first. A 1 GB or larger USB stick is enough.
   Confirm the physical USB device by model, size and serial number. Use a
   trusted raw image writer with verification to flash
   **superagentos-0.5.0-amd64-personal.img**. This erases the USB stick.
   Do not copy the .img as a file, extract the ISO or reformat the partitions.
   Dismiss any prompts to initialize or repair the stick.

4. Disconnect personal drives on the dedicated target. Use wired Ethernet
   with DHCP and boot the USB in UEFI mode with Secure Boot off.
   The device must identify as removable. If enrollment fails, check the
   USB device and fall back to the standard separate removable seed drive.
   Keep the stick under your control. Replacing the key can grant root access.

5. Compare the complete SHA-256 fingerprint on the monitor before accepting
   SSH. Replace ADDRESS below with the actual IP.

   ```sh
   ssh -o UserKnownHostsFile=~/.ssh/saos-live-hosts -o IdentitiesOnly=yes -i ~/.ssh/saos-test agent@ADDRESS
   ```

   Run saos info and saos disks inside the SSH session. Stop before installing
   unless the exact blank internal drive is confirmed. Installation repartitions
   the entire selected drive and leaves it unencrypted. After installation,
   power down, unplug the USB and boot the internal disk. Check the new
   fingerprint and use a separate SSH known-hosts file for the installed OS.

This is a supplemental method for AMD64 with 512-byte logical sectors.
Tested with UEFI QEMU and emulated removable USB storage. Hardware and
firmware compatibility have not been validated on physical machines.
