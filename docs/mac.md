# Run SuperagentOS on Apple Silicon

The [Mac app](https://github.com/SuperagenticAI/SuperagentOS-Mac) runs an ARM64 Linux guest using Apple’s Virtualization.framework. Each machine has its own disk, EFI state and SSH identity. The integrated SwiftTerm terminal connects over VSOCK, so the guest can stay offline.

**Development preview.** The Mac team tested a modified v0.6.0 clone on an M4 Max. The v0.6.1 Apple disk image still needs hardware validation. Building the app alone does not provide a guest image. See the [feasibility report](https://github.com/SuperagenticAI/SuperagentOS-Mac/blob/main/docs/FEASIBILITY.md) for the test conditions.

On an Intel Mac, use the [Linux VM guide](quickstart.md) with a Linux host or a Linux VM that supports QEMU.

## Build the app

Use an Apple Silicon Mac with macOS 14 or later, Xcode and Swift 6.2 or later. The first build needs internet access to fetch the pinned Swift packages.

```sh
git clone https://github.com/SuperagenticAI/SuperagentOS-Mac.git
cd SuperagentOS-Mac
scripts/app.sh
open dist/SuperagentOS.app
```

The script signs the development bundle locally and checks its virtualization entitlement. Launch the app bundle so macOS can grant the required access.

## Choose a base image

Check [SuperagentOS releases](https://github.com/SuperagenticAI/SuperagentOS/releases) for the Apple image. The Linux QCOW2 download cannot be imported directly. If the Apple image is unavailable and you have no verified preview base, use the [Linux quickstart](quickstart.md).

For a validation build, obtain both files from the trusted publisher and keep them together.

- `superagentos-0.6.1-arm64-apple.raw.gz`
- `superagentos-0.6.1-arm64-apple.sha256`

Choose **Import Image…** (Shift + Command + I) and select the gzip file. The app checks the compressed and expanded images. A new base applies to future machines. Existing disks stay intact.

## Create a machine

1. Choose **Create Machine** (Command + N). Name the guest `lab`. The default configuration uses four CPUs, 4 GiB of memory and a 40 GiB sparse disk when supported.
2. Choose a network mode. **Offline** omits the virtual network adapter. **Online** uses Apple NAT and can reach the internet and potentially services on your Mac and LAN. Package downloads and hosted models usually require Online mode.
3. Choose **Create & Start**. The app prepares the disk, enrolls the machine and authenticates SSH.
4. Choose **Connect** when the guest is running.

## Work in the guest

In the terminal, create an Agent Space and run a local calculation. These commands work offline.

```sh
saos provision --space demo --apply
saos exec --space demo -- python3 -c 'print(6 * 7)'
```

Look for `42` in the output. Run `saos setup` to choose optional clients. See [First session in Agent Space](onboarding.md) for credentials and package installation.

## Stop or reconnect

Closing the terminal disconnects SSH. The VM keeps running while the app is active. Choose **Restart**, reconnect and run `saos space status demo` to check that the project survived.

Choose **Stop** for a clean shutdown. **Force Stop** cuts power and can damage the filesystem. To remove a stopped machine, choose **Move to Trash** and confirm. Its keys and disk remain in Trash until you remove them there.
