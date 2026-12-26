# Boot your first Linux VM

This walkthrough creates a persistent machine named `lab`, writes a file in
`/work/demo` and checks that it survives a shutdown. You need a Linux host
and storage for the base image and its growing overlay. No USB drive, model
account or physical disk installation is involved.

**Choose the right machine.** The guest has two virtual CPUs and 3 GiB of
RAM. Its `agent` account can become root without a password. Use a dedicated
VM on a Linux host you control. QEMU user networking permits outgoing connections,
including access to some host services. Keep unrelated secrets off the guest.

**Using a Mac?** The launcher targets Linux hosts. From macOS, including
Apple Silicon, connect to a Linux host over SSH and run the host commands
there. ARM64 describes the guest architecture. Native macOS launch with
HVF has not been tested.

## Prepare the host

Use Python 3.11 or newer. On Debian 13, install the common tools and then
choose the firmware for the guest architecture. Run all commands in this
section on the Linux host.

```sh
uname -m
python3 --version
sudo apt-get update
sudo apt-get install python3 openssh-client xorriso qemu-utils ipxe-qemu
```

For `x86_64` (AMD64, including Intel PCs) use the x86 firmware.

```sh
sudo apt-get install qemu-system-x86 ovmf
```

For `aarch64` (ARM64) use the Arm firmware.

```sh
sudo apt-get install qemu-system-arm qemu-efi-aarch64
```

The launcher uses KVM when available for a native guest. Software emulation
can take several minutes. For physical hardware, start with the
[hardware checklist](hardware.md).

## Download and check the image

Check [GitHub Releases](https://github.com/SuperagenticAI/SuperagentOS/releases)
for **0.6.0**. If the release lists complete ZIPs, download the one for your
architecture together with `SHA256SUMS`. Compare `sha256sum FILENAME.zip` with the
matching entry before unpacking. Use the same version of the launcher and image.

For a release candidate, open [Build and boot](https://github.com/SuperagenticAI/SuperagentOS/actions/workflows/iso.yml)
and select a successful build from a revision you trust. Check the repository,
commit and both architecture jobs. Sign in to GitHub to see the artifacts.
Use the artifact matching your machine. A build of a pull request can carry
modified code, including a modified launcher.

| Artifact | Contents |
| --- | --- |
| `superagentos-amd64` | AMD64 ISO, QCOW2, Linux launcher, manifest, measurements and checksums |
| `superagentos-arm64` | The corresponding files for ARM64 |
| `invoice-example-ARCH` | Example service and QA evidence, separate from the OS |

Extract the matching OS archive into a new directory that you can keep in
place. Open a host shell there. Use one version and architecture per directory.
If an artifact has expired, [build the images from source](build.md).

```sh
sha256sum -c superagentos-*.sha256
```

Every listed file should report `OK`. Stop on a mismatch. Checksums detect
corruption. They cannot authenticate the publisher of an unsigned archive.
After checking the files, unpack the launcher next to the QCOW2.

```sh
tar -xzf saos-vm-linux.tar.gz
```

## Start the machine

On the **host**, choose a new instance name. For a larger project you can add
`--disk-gib 20` to the first `up` command. The default is 8 GiB.

```sh
./saos-vm up lab
./saos-vm status lab
./saos-vm ssh lab saos info
./saos-vm ssh lab
```

The launcher creates a writable overlay, enrolls a fresh public key and pins
the guest host key using its serial console. Wait for the JSON response to
`up`. The last command opens an interactive Bash session as `agent`. Automated
SSH commands skip the greeting so programs can read stdout directly.

![Illustration of the hardware console and the interactive SSH prompt](brand/terminal.png)

The illustration uses a sample address and fingerprint. The launcher handles
SSH for the VM. On real hardware, compare the full fingerprint on your own
monitor before connecting.

## Run Python and inspect the receipt

In the **guest**, run these commands from the initial home directory. The
redirection creates `receipt.json` in your home directory. The Python process
runs in `/work/demo`.

```sh
saos provision --space demo --apply
saos ready --space demo --json
saos exec --space demo --track -- \
  python3 -c 'print(sum(range(101)), file=open("total.txt", "w"))' > receipt.json
jq '{run, exit_code, files_changed}' receipt.json
cat /work/demo/total.txt
```

Look for `"ready": true`, exit code `0` and `total.txt` under `added` on the first
run. The file contains `5050`. Writing identical bytes on a later run can give
an empty change list. The run ID ties the receipt to the stored log and trace.

```sh
run=$(jq -r .run receipt.json)
saos output "$run" --stream changes
saos trace export "$run" > events.jsonl
jq -r .event events.jsonl
saos checkpoint save demo first-total
saos space status demo
```

The trace includes `exec.start` and `exec.end`. A checkpoint copies project
files. It excludes the receipt and trace you saved in your home directory.
Use a new checkpoint name if you repeat the exercise.

## Check persistence

Type `exit` to close the SSH session. Back on the **host**, stop and restart
the same named machine.

```sh
./saos-vm down lab
./saos-vm up lab
./saos-vm ssh lab cat /work/demo/total.txt
./saos-vm ssh lab saos checkpoint list demo
```

Expect `5050` and a checkpoint named `first-total`. Stop the machine when
you finish. Its overlay, keys and firmware state remain on the host.

```sh
./saos-vm down lab
```

Keep the QCOW2 at its original absolute path. Save the stopped instance
directory and the base together for recovery. See [VM storage](vm.md#identity-and-storage).

## Choose the next step

- To work over SSH, continue with [Agent Spaces and checkpoints](primitives.md).
- To install a coding client, restart `lab` and run [`saos setup`](onboarding.md) inside an interactive session.
- To delegate work without an API key, try the [seven-task Python worker](experience.md#try-a-recursive-task).
- If a step failed, check [boot, login and storage diagnostics](troubleshooting.md).
