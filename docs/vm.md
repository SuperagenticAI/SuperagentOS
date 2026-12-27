# Linux VM launcher

Use one trusted operator per VM. The enrolled account has passwordless root.
Keep the host, QEMU process, instance directory, launcher and backing image
under your control. The normal VM uses QEMU user networking with outbound
access and SSH forwarded on loopback. Guests may reach host services via
the QEMU gateway. Use separate infrastructure and enforce external network
policy when running untrusted work.

## Support

The CI targets are Linux AMD64 and ARM64 with QEMU, UEFI and Python 3.11+.
KVM is preferred for native guests when available. TCG software emulation
is supported and can take minutes. Check the reported accelerator for each
boot. Apple Silicon users can use the [native Mac app](mac.md) instead.
On an Intel Mac, run `saos-vm` on a Linux host or in a Linux VM with QEMU
support. For dedicated physical hardware, see the
[installer](installation.md) for a dedicated physical machine.

Each VM uses two virtual CPUs and 3 GiB RAM. The guest has a bounded zram
swap device. Use a Linux filesystem with enough free space as the overlay
grows. Avoid network shares and directories shared with untrusted users.

## Launch and manage

Start with the [download instructions](quickstart.md).
Run these from the unpacked artifact directory. From a source checkout with
images in `out/`, use `tools/saos-vm` in place of `./saos-vm`.

```sh
./saos-vm up project --disk-gib 20
./saos-vm status project
./saos-vm ssh project saos info
./saos-vm ssh project df -h /work
./saos-vm ssh project bash -lc 'cd /work && printf "ready\n" > state'
./saos-vm down project
./saos-vm up project
./saos-vm ssh project cat /work/state
./saos-vm down project
```

With no name, the instance is named `default`. Use `ssh default COMMAND`
for commands on that machine. Output from `up` and `status` is JSON.
SSH passes arguments as one safely quoted remote command, forwards stdin
and returns its exit status. There is no SSH agent forwarding.
With no command, `./saos-vm ssh default` requests a terminal only when
both stdin and stdout are terminals. See the [login preview](brand/README.md).

Select a different guest architecture with `--arch arm64` or `--arch amd64`.
Set `--image /absolute/path/to/base.qcow2` and `--sha256 HEX` to pin an
independently obtained digest. Otherwise the first launch reads the matching
entry in the adjacent `.sha256` file. Each restart rechecks the pinned digest.
A checksum alone cannot establish who published a file.

## Identity and storage

- The base is a standalone 8 GiB QCOW2. A new VM gets its own writable
  `instance.qcow2` overlay with an absolute backing path, UEFI variables,
  hardware UUID and Ed25519 operator key. The base never needs write access.
- The provisioner sends only the public key on a read-only seed ISO. On the
  first boot, the template consumes and syncs a one-way marker before reading
  any seed. A missing, ambiguous or invalid seed fails closed. Losing an
  installed key does not reopen enrollment. The launcher removes the host
  seed file after the first successful start.
- The launcher pins the SSH host key read over the VM's private serial
  channel. A changed key on restart is an error. Each guest has its own
  machine identity. Filesystem UUIDs identify the common template, so do
  not attach several clones to the same guest.
- For a larger disk, specify `--disk-gib` at creation (8 to 2048). The template
  grows its second GPT partition and ext4 filesystem on the virtual device
  with serial `SAOS-INSTANCE`. The space is available under `/work`. Do not
  resize an established instance using this flag.
- Default state is under `~/.local/state/superagentos/vms/NAME/`. Set
  `SAOS_VM_HOME` to override the parent consistently for all commands. Back up
  the stopped instance together with its original base. Never publish the
  instance directory, private key, NVRAM or writable overlay.

## Recovery

If initial enrollment fails, check the private `boot.log` in the instance
directory. Correct the problem and create a new named instance. An interrupted
first boot can leave an intentionally unenrollable overlay. For an existing
machine, retain its disk and restore from a trusted backup if needed.
Never overwrite the backing image to perform an upgrade.

`down` requests a clean systemd shutdown. If SSH is unavailable,
`down NAME --force` cuts power via the private QEMU monitor and may lose
unsaved data. Stopping never deletes an instance. To retire one, first
confirm it is stopped and you have backed up the data you need. Remove only
that instance's directory. Other instances can still depend on the base.

## Measurements

`make vm-smoke` writes `out/superagentos-VERSION-ARCH.benchmarks.json`.
The workflow includes this file with each artifact. Each sample identifies
the guest architecture, backing digest, accelerator and disk size.

| Field | Measurement |
| --- | --- |
| `ready_seconds` | Monotonic time from QEMU launch to successful authenticated SSH, passwordless sudo and writable `/work`. Excludes download, hashing and overlay preparation. |
| `ram_used_bytes` | Guest MemTotal minus MemAvailable measured after readiness |
| `work_used_bytes`, `work_total_bytes` | Used and total bytes of the ext4 filesystem containing `/work` |
| `base_bytes`, `iso_bytes` | Actual lengths of the distributed image files |

The samples are a 20 GiB first boot, an 8 GiB first boot and a restart of
the first instance. They are individual observations on hosted runners.
Compare matching architecture, accelerator and resources before drawing
performance conclusions.
