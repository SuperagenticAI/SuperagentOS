# Boot your first Linux VM

This walkthrough creates a persistent machine named `lab`, writes a file in
`/work/demo` and checks that it survives a shutdown. You need a Linux host
and storage for the base image and its growing overlay. No USB drive, model
account or physical disk installation is involved.

**Choose the right machine.** The guest has two virtual CPUs and 3 GiB of
RAM. Its `agent` account can become root without a password. Use a dedicated
VM on a Linux host you control. QEMU user networking permits outgoing connections,
including access to some host services. Keep unrelated secrets off the guest.

**Using a Mac?** On Apple Silicon, see the [native macOS guide](mac.md).
On an Intel Mac, use a Linux host over SSH or a Linux VM with QEMU support
for the commands below.

## Prepare the host

Use Python 3.11 or newer. On Debian 13, install the common tools and then
choose the firmware for the guest architecture. Run all commands in this
section on the Linux host.

```sh
uname -m
python3 --version
sudo apt-get update
sudo apt-get install python3 openssh-client xorriso qemu-utils ipxe-qemu unzip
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

Open [SuperagentOS 0.6.1](https://github.com/SuperagenticAI/SuperagentOS/releases/tag/v0.6.1)
and download [SHA256SUMS](https://github.com/SuperagenticAI/SuperagentOS/releases/download/v0.6.1/SHA256SUMS) and one OS archive into a new directory.

| Linux host | OS archive |
| --- | --- |
| Intel or AMD x86-64 (`x86_64`) | [superagentos-0.6.1-amd64.zip](https://github.com/SuperagenticAI/SuperagentOS/releases/download/v0.6.1/superagentos-0.6.1-amd64.zip) |
| ARM64 (`aarch64`) | [superagentos-0.6.1-arm64.zip](https://github.com/SuperagenticAI/SuperagentOS/releases/download/v0.6.1/superagentos-0.6.1-arm64.zip) |

Each ZIP contains the installer ISO, preinstalled QCOW2, matching Linux
launcher, package manifest, measurements and checksums. The source archives
are separate downloads for building or inspecting the system.

In the download directory, run the following commands. For ARM64, replace
`amd64` with `arm64` on the first line. Stop if verification fails.

```sh
archive=superagentos-0.6.1-amd64.zip
awk -v name="$archive" '$2 == name' SHA256SUMS | sha256sum -c - &&
  unzip "$archive" -d "${archive%.zip}" &&
  cd "${archive%.zip}"
```

Keep the extracted directory in place. The VM overlay uses the original
image as its backing file. Verify the files inside the archive before booting.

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
