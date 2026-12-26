# Build the ISO and VM template

Use a disposable Linux builder of the target architecture with root privileges,
at least 16 GiB free, a working CA trust store and access to the Debian archives.
The build does not need a physical target disk. Use a reviewed checkout
of the source and run these commands from its root directory.

## Install the build tools

On Debian 13, install the common dependencies.

```sh
sudo apt-get update
sudo apt-get install --no-install-recommends make curl ca-certificates mmdebstrap \
  squashfs-tools xorriso mtools python3 openssh-client openssl git qemu-utils ipxe-qemu e2fsprogs fdisk
```

Choose the emulator and firmware matching the builder.

```sh
case "$(dpkg --print-architecture)" in
  amd64) sudo apt-get install qemu-system-x86 ovmf ;;
  arm64) sudo apt-get install qemu-system-arm qemu-efi-aarch64 ;;
  *) echo 'Use an AMD64 or ARM64 Debian builder' >&2 ;;
esac
```

## Create the media

Only the image build requires root. Run the checks as an ordinary user.
Stop and investigate any failure before continuing.

```sh
mkdir -p out
make check
sudo make iso
make verify
```

Find the installer `.iso`, template `.qcow2`, package list `.packages.tsv`
and digest file `.sha256` under `out/`. The filenames include the version
and architecture. To try the template directly from the checkout use
[the source launcher](vm.md#launch-and-manage).

## Test in disposable VMs

```sh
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

## GitHub Actions

Use `make check` for routine work. [Build and boot](../.github/workflows/iso.yml)
is disabled in the upstream repository to conserve runner minutes. A maintainer
can enable it for a release in GitHub Actions and select **Run workflow**. Choose `amd64` (default), `arm64` or `both`. For a
release, verify both architectures at the same commit. If one job fails,
rerun only the failed job. Pushes, tags and pull requests using this workflow
do not start a build.

Each architecture has its own runner and artifact. Upload requires template identity checks, independent overlays,
root growth, two consecutive installer boots, installation, disk-only boot,
reboot, persistent memory and recursive branch recovery after a forced VM stop. Public QA fixtures
must accept the correct programs and reject forged output and lost state. Each image is
accompanied by its package manifest, benchmark samples and SHA-256 file.
CI additionally tests the pinned Monty runtime and runs Codex with an offline model fixture. See
[validation](validation.md) for scope and reproduction.

## License and provenance

Original files are Apache-2.0. See [LICENSE](../LICENSE) and [NOTICE](../NOTICE).
Included Debian packages retain their own terms. Keep the manifest and meet
corresponding-source and notice requirements before redistributing binaries.
The recipe uses signed Debian archives and a checksum-pinned keyring. The ISO and
QCOW2 images are unsigned. Archive updates and timestamps can change build hashes.
