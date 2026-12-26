![SuperagentOS — The Agent Operating System for Recursive Intelligence.](docs/brand/banner.svg)

# SuperagentOS

**Bring your own intelligence. Give it a better Agent Experience.**

[Console and terminal preview](docs/brand/README.md) · [Agent Space setup](docs/onboarding.md) · [First hardware test](docs/hardware.md)

SuperagentOS is a headless, installable Linux distribution for a single trusted
agent operator per machine. The build uses a Debian 13 userspace and kernel,
adds the SuperagentOS installer, boot configuration and machine interfaces, and
produces both a UEFI installer ISO and a QCOW2 VM template for AMD64 and ARM64.
The installed system starts systemd, wired networking, a firewall and key-only SSH. There is no desktop,
container requirement, model service, telemetry client or dependency on another
agent repository.

**Anyone holding the enrolled SSH private key controls the entire machine.**
The `agent` account has unrestricted passwordless sudo. Use an isolated VM or
dedicated spare machine, never a shared host. The target is unencrypted. The
installer writes a new partition table. Use an empty disk whose contents you
can afford to lose. For a Linux VM, start with the prebuilt template below.

## Start a Linux VM

On an AMD64 or ARM64 Linux host with Python 3.11+, download the matching
`superagentos-amd64` or `superagentos-arm64` artifact from a successful
[Build and boot run](https://github.com/SuperagenticAI/SuperagentOS/actions/workflows/iso.yml).
Unzip it into a persistent directory. Verify the source and run identity
before using it. The SHA-256 manifest detects corruption, and the artifacts
are unsigned. On a Debian or Ubuntu AMD64 host, install the prerequisites once.

```sh
sudo apt-get install python3 openssh-client xorriso qemu-utils qemu-system-x86 ovmf ipxe-qemu
# For ARM64 guests replace qemu-system-x86 ovmf with qemu-system-arm qemu-efi-aarch64.
sha256sum -c superagentos-*.sha256
tar -xzf saos-vm-linux.tar.gz
```

Launch, use and stop the default machine in that directory.

```sh
./saos-vm up
./saos-vm ssh default saos info
./saos-vm down
```

`up` generates a private per-instance key and writable overlay, waits for
authenticated SSH and prints JSON. The default disk is 8 GiB. To create a
second instance with 20 GiB, run `./saos-vm up second --disk-gib 20`.
Keep the base image at its original path. Stopping a machine preserves its
files. The [launcher guide](docs/vm.md) covers storage, trust and recovery.

## First session on 0.6.0

An external agent can start working over SSH immediately. On the installed
guest, create a project and check the environment with no local client.

```sh
saos provision --space demo --apply
saos ready --space demo --json
saos exec --space demo -- python3 -c 'print(6 * 7)'
saos space status demo
```

Run **`saos setup`** in an interactive SSH session to choose optional coding
clients, GitHub access, uv or Monty. Press Enter to skip. The
[onboarding guide](docs/onboarding.md) covers unattended provisioning,
pinned downloads, private credential mappings and runtime limits.

## What SuperagentOS can do

- **[Commands and Agent Spaces](docs/primitives.md)** provide bounded JSON output,
  trace export, file changes, checkpoints, independent branches, search and storage cleanup.
- **[The host broker](docs/broker.md)** supports approved HTTPS operations,
  host-held credentials, persistent allowances and opt-in event streaming.

- **[MCP filesystem](docs/mcpfs.md)** exposes approved external tools as commands
  and resources and skills as files under `/mcp` in an opt-in read-only mount.
- **[MCP, HTTP and A2A](docs/interfaces.md)** expose a small set of opt-in,
  local machine operations. The CLI works without starting a server.
- **[Persistent memory](docs/experience.md)** stores notes on the installed
  filesystem and detects changes to the files they depend on.
- **[Recursive tasks](docs/experience.md)** let an operator-selected executable
  delegate in multiple rounds, retry failed calls within a budget, fork
  projects, pass file references and resume across reboots.
- **[Independent verification](docs/verification.md)** tests a submitted CLI
  program or HTTP service in a fresh VM. Submit one executable or a
  [multi-file application](docs/verification.md#multi-file-applications). The QA operator owns the test suite, expectations,
  comparison and signed evidence on a separate machine. The builder receives a verdict.
  A [private GitHub Actions template](examples/private-qa.yml) can post a
  commit status without sharing tests with the source repository.

A task marked completed has finished execution. Only the external QA controller
can issue a trusted verification result for the exact artifact.

See the [six-task invoicing example](docs/invoicing.md) for a complete
build, independent verification and measurement workflow. The external
worker is deterministic. The [engineering milestones](docs/milestones.md)
define the trust boundaries and validation criteria.

## Build and test

Use a disposable Linux builder of the target architecture with root privileges,
at least 16 GiB free, a working CA trust store and access to the Debian archives.
On Debian 13, install the native build and test tools.

```sh
sudo apt-get update
sudo apt-get install --no-install-recommends make curl ca-certificates mmdebstrap \
  squashfs-tools xorriso mtools python3 openssh-client openssl git qemu-utils ipxe-qemu e2fsprogs fdisk
# AMD64 builders
sudo apt-get install qemu-system-x86 ovmf
# For ARM64 builders use qemu-system-arm and qemu-efi-aarch64 instead.

mkdir -p out
make check
sudo make iso
make verify
make vm-smoke
make smoke
make qa-smoke
make service-smoke
```

`make iso` builds both formats from the same fresh Debian tree.
Builds use ordinary files in a temporary staging directory. The boot test runs as
a normal user, generates a temporary key, creates a new 12 GiB sparse qcow2,
and uses KVM if available or QEMU software emulation otherwise. It **never**
accepts a host target disk. Set `ARCH=arm64` or `ARCH=amd64` for cross-emulation
with the matching ISO and firmware. Failure diagnostics are in `out/test-<arch>/`.
Expect software emulation to take considerably longer.

[Build and boot](.github/workflows/iso.yml) runs on pushes to main, version tags,
pull requests and manual dispatch. Each architecture has its own runner and
artifact. Upload requires template identity checks, independent overlays,
root growth, two consecutive installer boots, installation, disk-only boot,
reboot, persistent memory and recursive branch recovery after a forced VM stop. Public QA fixtures
must accept the correct programs and reject forged output and lost state. Each image is
accompanied by its package manifest, benchmark samples and SHA-256 file.
CI additionally tests the pinned Monty runtime and runs Codex with an offline model fixture. See
[validation](docs/validation.md) for scope and reproduction.

## Enroll and install

Use a UEFI VM or generic UEFI machine with Secure Boot off, at least 3 GiB RAM,
a supported Ethernet adapter with DHCP, and a separate blank internal disk of
at least 8 GiB. For an ARM machine the firmware and hardware must support a
generic Debian arm64 kernel. Board-specific boot chains, legacy BIOS, encrypted
targets, Wi-Fi provisioning, dual boot and upgrades from another OS are outside
this release. No physical disks were used for development.

1. Verify the matching ISO against a trusted checksum file. Create a separate
   seed using **one OpenSSH Ed25519 public key**. Keep its private half on the
   trusted operator machine.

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
   `/etc/superagentos/authorized_keys`; a new seed cannot replace it at reboot.

The disk contains a 512 MiB FAT32 EFI system partition and an ext4 root spanning
the remaining space. GRUB loads Debian's current kernel and initramfs symlinks by
filesystem UUID. No EFI variable registration or install-time download is needed.
Use `sudo apt-get update` and `sudo apt-get upgrade` for Debian updates. Keep
recovery media and backups. The embedded GRUB image and SuperagentOS overlay
are not refreshed by APT. There is no automatic rollback.

## Agent interface

SSH runs Bash. Use Python 3, Git, Make, curl, jq, ripgrep and isolated Python
environments under `/work`. A lingering systemd user manager allows jobs to
outlive an SSH connection. For example, run this on the installed guest.

```sh
cd /work
saos info | jq .
printf 'initial checkout' | saos memory put project
saos memory get project
saos task list
systemd-run --user --unit=job-1 --working-directory=/work \
  python3 -c 'from pathlib import Path; Path("result").write_text("done")'
journalctl --user -u job-1
```

[Agent setup](docs/agents.md) covers SuperQode, Codex, Claude Code and protocol
discovery. No vendor credentials or agent binaries are baked into the image.
Inbound traffic defaults to SSH, DHCP and ICMP. Use SSH local port forwarding
to reach a guest service. Treat all agent code and installed packages as trusted.

## License and provenance

Original files are Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
Included Debian packages retain their own terms. Keep the manifest and meet
corresponding-source and notice requirements before redistributing binaries.
The recipe uses signed Debian archives and a checksum-pinned keyring. The ISO and
QCOW2 images are unsigned. Archive updates and timestamps can change build hashes.
