# Checking a SuperagentOS build

## Reproduce the test gates

Run `make check` from the checkout with Bash, GNU Make, Python 3.11+, OpenSSH
client tools, util-linux (script), xorriso, e2fsprogs and qemu-utils. These tests use synthetic disk metadata and temporary
files. They exercise rejection of unsafe targets, key validation, a round trip
through a seed ISO, stdio negotiation, HTTP agent-card discovery, concurrent
memory updates, stale inputs, nested delegation and controller failure modes.

Use [the build instructions](../README.md#build-and-test) to create the media.
A clean build calls `build/bootstrap.sh` with a new temporary directory. It
checks the Debian keyring, resolves packages with mmdebstrap, installs a
native kernel and builds the live initramfs. `build/media.sh` adds the overlay,
checks the initramfs, generates the EFI application, compresses the root
filesystem and authors the ISO. `build/disk.sh` uses the same clean tree,
creates the one-shot enrollment marker and builds a standalone GPT disk
using regular files, mtools, mke2fs and qemu-img. There are no loop mounts. Never point these root-only scripts at a
valuable machine or untrusted checkout.

Normally APT uses trixie, trixie-updates and trixie-security. An offline
builder can supply `SAOS_KEYRING_DEB` pointing to the same pinned keyring file
and `SAOS_MIRROR` pointing to a mirror of signed trixie main. This latter mode
builds from the single stable suite, without later security or point updates.
Use it for isolated tests. All installed guests get the public HTTPS sources.
Apply updates before connecting a guest to an untrusted network.

Run `make verify` to check the ISO and manifest checksums, El Torito and GPT
entries, matching EFI loaders, the compressed filesystem checksum, the guest
programs, root directory ownership and mode, and the absence of enrolled keys or an
initialized machine ID. It then checks the standalone QCOW2 and partition
geometry, runs read-only ext4 checks and scans the directory tree using
debugfs. A machine ID, enrollment key, SSH host key or random seed fails
the template check. Both media checks compare the configured overlay files,
including SSH, firewall and sudo policy, with the checkout. They require
the packaged version file to match `VERSION` and the four guest entry
points to be root-owned with mode 0755. CI reports the change in image
bytes relative to the published v0.5.0 assets in the job summary. The disk check
also extracts the fallback EFI loader from the FAT partition and verifies
its PE architecture. The QCOW2 must contain a root-owned 0600 first-boot marker.

Run `make vm-smoke` to start two independent instances, one expanded to
20 GiB and the other at the base size. The test verifies distinct machine,
host and operator identities, file isolation and base checksums. It restarts
the larger instance with the other operator's seed and verifies the original
key and files still work. It then temporarily moves the authorized key inside
the disposable VM and checks that enrollment stays closed. See the
[benchmark definition](vm.md#measurements) for the JSON outputs.

The VM test also starts a task with two OverlayFS branches. The first child
returns an artifact and the second stays active. After observing both states,
the host stops QEMU through its monitor without asking the guest to shut down.
The same instance must resume with the first child unchanged, verified bytes
available to its parent and a different boot ID for the second child. No
explicit guest sync is allowed between task start and the forced stop. This
tests guest crash recovery. Host power loss and device write caches are
outside this test.

Run `make smoke` to test an existing artifact. Both architecture jobs run
the real Monty interpreter in the installed guest. Set `MONTY_SMOKE=true`
to include this test locally. The host fetches the pinned wheels and
the guest checks them again during offline installation. The test requires
successful arithmetic, rejection of an unsupported import and denial of
a host filesystem read.

For the same Codex gate used in
CI, point `CODEX_ARCHIVE` at the appropriate unmodified npm tarball. The guest
checks its pinned SHA-256 before extracting the CLI. For example, on AMD64 use

```sh
curl --proto '=https' -fsSL --retry 3 \
  https://registry.npmjs.org/@openai/codex/-/codex-0.180.0-linux-x64.tgz \
  -o out/codex.tgz
CODEX_ARCHIVE="$PWD/out/codex.tgz" make smoke
```

Choose `linux-arm64` for ARM64. The model endpoint is a loopback test
fixture. It accepts a specific request and returns scripted streaming events.
The real CLI must write the expected answer. There is no vendor account,
external inference, generated code execution or API cost.

## What the VM test checks

1. Check the SHA-256 manifest. Start QEMU with UEFI firmware, temporary writable
   variables, a uniquely generated operator key, read-only OS and seed media,
   and a new sparse disk with serial `SAOS-TEST`. SSH is forwarded on loopback.
2. Pin the Ed25519 host key from the private serial console and require
   authenticated SSH. CI uses `REPEAT_LIVE=1` to boot the installer twice.
   Both boots must succeed with distinct boot IDs and SSH identities, without
   a fallback retry. Check the live boot flag, sudo, disk identity
   and inspection mode. Reject a mismatched confirmation. Install to the
   virtual disk, then verify a second attempt is refused.
3. Power off. Start a fresh QEMU process with just the installed disk and firmware.
   Require a different boot ID, working SSH, ext4 root, mounted FAT ESP, the
   expected architecture, networking, SSH, resolver, zram swap and firewall.
4. Download a tiny test package over the user-mode network from a temporary host
   HTTP server. Verify its hash and install through APT. Launch a Python job via
   the systemd user manager, check its output under `/work`, exercise protocol
   probes and, when configured, Codex. Run a seven-task recursive worker tree
   and store its receipt in a memory note bound to the result file.
5. Reboot. Require a new kernel boot ID with the same SSH identity, machine ID,
   Python result, task tree, memory note and installed package. Modify the
   result file, require stale status with the note withheld, then forget it.
   Check the network again. Only report PASS after shutdown. All private test keys
   and qcow2 files are temporary.

A successful run tests emulated hardware, DHCP and guest-to-host TCP. It does
not certify public DNS, vendor services, hardware firmware, kernel upgrades,
Secure Boot or physical installation. For a failed run, inspect
`out/test-<arch>/live.log`, `installed.log`, `ssh.log` and `http.log`. The
test never uploads an operator key, installed disk or seed.

## ARM64 live boot reliability

Two early ARM64 CI jobs stopped producing serial output during enrollment.
They showed a DHCP address and a login prompt but no host key. The logs did
not establish the underlying cause. The installer now retries a busy udev
queue or failed inventory within one bounded discovery window. A partial
inventory cannot authorize a key. The one-time marker on a QCOW2 instance is
consumed before this window opens. A failed attempt never enables a second
boot to enroll.

`make check` simulates delayed, partial, missing and duplicate media without
accessing any block device. The ARM64 live tests use single-threaded TCG
translation with two guest CPUs on software emulation. The installed VM tests
still exercise the default TCG settings. To reproduce the gate, use
`ARCH=arm64 REPEAT_LIVE=1 make smoke` and check both `live-first.log` and
`live.log`. A successful sample cannot rule out a rare stall.

## Controller integration test

Run `make qa-smoke` after building an image. Two additional diskless VMs
exercise the [independent controller](verification.md). A correct CLI must
pass both cases with fresh shared memory. A second executable prints its
own passing report, exits 255, produces oversized output or ignores SIGTERM
on separate inputs. All four cases must fail. The script checks the public receipt
fields, the private evidence, exit codes and suppression of guest stderr.
Both fixtures are public. This test uses no production suite or CI credentials.

## Recursive build and service recovery

The VM smoke test copies only the [external example](invoicing.md) to the
builder, retrieves the resulting single executable, checks the transfer hash
and runs a paired output and restore probe. The ISO smoke test resumes a
partially completed task after a real reboot. The pending child must remount
its OverlayFS branch and recover its own marker. Repeating the finished child
would fail. The installed system also runs MCP, local HTTP, A2A and large-file
reads through the same interface tests used on the host. The controller verifies the submitted executable on a separate
disposable overlay. It signs the evidence using a disposable key and checks
that signature before uploading the example separately from the media.
Run `make service-smoke` to exercise a small standalone public fixture,
or set `INVOICE_CANDIDATE` to the builder's file to run the invoicing suite.
Both modes also test a deliberately faulty service in another disposable VM.
It recovers from a crash and returns HTTP 200 after reboot but loses its
saved value. The gate must reject the resulting signed failure.

## Optional client checks

For an additional offline test, set `CLIENTS_ARCHIVE` to a trusted, architecture-
matched tar.zst containing an executable `claude` at the top level and a
`python/` tree with SuperQode and dependencies installed for Debian's Python
3.13 (including `python/bin/superqode`). For example, in a separate staging
directory on a native Debian 13 machine with Python pip and zstd installed,
place the official standalone Linux binary at `./claude` and run

```sh
python3 -m pip install --only-binary=:all: --no-compile --target ./python superqode==2.51.1
tar --zstd -cf clients.tar.zst python claude
```

The test transfers this archive to the newly rebooted VM, checks the transfer
hash, runs both version commands and discovers tools over Claude Code's MCP
stdio interface. Inspect and trust the inputs before running this test.
These proprietary or separately licensed clients stay out of the published
image and GitHub artifacts. This optional check is independent of the Codex
test and requires no model subscription.
