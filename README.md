![SuperagentOS | The Agent Operating System for Recursive Intelligence. Bring your own intelligence. Give it a better Agent Experience.](docs/brand/banner.svg)

<p align="center">
  <a href="https://github.com/SuperagenticAI/SuperagentOS-Mac/releases/download/v0.1.0/SuperagentOS-0.1.0-arm64.dmg"><strong>Download for Mac</strong></a> &nbsp; · &nbsp;
  <a href="docs/quickstart.md">Start on Linux</a> &nbsp; · &nbsp;
  <a href="https://superagenticai.github.io/SuperagentOS/">Documentation</a> &nbsp; · &nbsp;
  <a href="https://www.youtube.com/watch?v=ytpyPU6Zjn8">Watch Launch Film (0:56)</a> &nbsp; · &nbsp;
  <a href="docs/architecture.md">Architecture</a> &nbsp; · &nbsp;
  <a href="docs/benchmarks.md">Benchmarks</a> &nbsp; · &nbsp;
  <a href="#contributing">Contributing</a> &nbsp; · &nbsp;
  <a href="https://github.com/SuperagenticAI/SuperagentOS/releases">Releases</a>
</p>

# SuperagentOS

**Alpha:** Start with a dedicated VM and disposable data. [State of the OS](#state-of-the-os)

Give a coding agent root access on a computer of its own. SuperagentOS is a
headless Linux distribution where an agent can install packages, write code
and resume unfinished work after a reboot.

<p align="center">
  <a href="https://www.youtube.com/watch?v=ytpyPU6Zjn8"><strong>▶ Watch Launch Film (0:56)</strong></a><br><br>
  <a href="https://www.youtube.com/watch?v=ytpyPU6Zjn8"><img src="docs/brand/launch.png" width="720" alt="Watch the SuperagentOS Official Launch Film (0:56)"></a>
</p>

| [First Python result](docs/benchmarks.md) | AMD64 VM image | [Architectures](docs/build.md) | [Project license](LICENSE) |
| :---: | :---: | :---: | :---: |
| **9.025 s** | **331.1 MiB** | **AMD64 + ARM64** | **Apache 2.0** |

Measured on v0.6.0. Median time from launch to a checked file on five fresh AMD64 KVM guests with
the image already downloaded. Client setup, login to a provider and inference
are separate. [See the five trials](docs/benchmarks.md).

![The optional saos setup terminal showing five unchecked clients and ACP search](docs/brand/setup-terminal.png)

Use an external agent over SSH immediately or choose clients with `saos setup`.
[Run SuperQode](docs/agents.md#use-superqode-in-a-dedicated-vm)

## Why a dedicated OS?

A container with a volume can keep files. An Ubuntu VM gives you a whole
machine. SuperagentOS comes with a common way for agents to manage the work
that lives on that machine.

- **[Agent Spaces](docs/primitives.md)** keep projects under `/work`. Save a checkpoint and fork a separate working tree for each worker.
- **[Persistent memory](docs/experience.md#store-a-result-with-its-dependencies)** survives a checkout restore. Notes bound to changed files are withheld.
- **[Recursive tasks](docs/experience.md)** record completed work and captured files so a parent can resume an interrupted run.
- **[Independent QA](docs/verification.md)** tests the submitted build in a fresh VM. The controller keeps the suite, expected answers and signing key separate.

> **We cut power halfway through a task.** One worker had finished and another
> was still running. After reboot, `saos task resume` reused the completed
> worker’s file and ran the unfinished work again.
> [See the recovery test](tests/interrupt.sh).

## Run on Mac

**[Download SuperagentOS for Mac v0.1.0](https://github.com/SuperagenticAI/SuperagentOS-Mac/releases/download/v0.1.0/SuperagentOS-0.1.0-arm64.dmg)** · [SHA-256](https://github.com/SuperagenticAI/SuperagentOS-Mac/releases/download/v0.1.0/SuperagentOS-0.1.0-arm64.dmg.sha256) · [Mac release notes](https://github.com/SuperagenticAI/SuperagentOS-Mac/releases/tag/v0.1.0)

The signed, Apple-notarized DMG requires Apple Silicon and macOS 14 or later.
Drag **SuperagentOS** into **Applications**. Choose **Create Machine**, then
**Create & Start**. The app downloads and verifies the
[official v0.6.1 Apple disk](https://github.com/SuperagenticAI/SuperagentOS/releases/download/v0.6.1/superagentos-0.6.1-arm64-apple.raw.gz)
automatically. The Mac needs internet access for the download. The guest can
stay offline and use its integrated terminal over VSOCK.

On an M4 Max, the unmodified image reached authenticated offline SSH in
3.94 seconds on first boot. [Mac installation guide](docs/mac.md) ·
[Native app source](https://github.com/SuperagenticAI/SuperagentOS-Mac)

## Start a Linux VM

> **Use a dedicated machine.** The `agent` account has unrestricted passwordless
> sudo. Anyone with its SSH key controls the guest and can read its local
> secrets. Keep personal data, signing keys and private acceptance tests elsewhere.

The `saos-vm` launcher runs on Linux with QEMU. On an Intel Mac, run
these commands on a Linux host or in a Linux VM with QEMU support.

On a Linux host with Python 3.11+, [install QEMU and the UEFI firmware](docs/quickstart.md#prepare-the-host).
Download the [SuperagentOS 0.6.1 release](https://github.com/SuperagenticAI/SuperagentOS/releases/tag/v0.6.1)
for your host. Choose [superagentos-0.6.1-amd64.zip](https://github.com/SuperagenticAI/SuperagentOS/releases/download/v0.6.1/superagentos-0.6.1-amd64.zip) for Intel or AMD x86-64
and [superagentos-0.6.1-arm64.zip](https://github.com/SuperagenticAI/SuperagentOS/releases/download/v0.6.1/superagentos-0.6.1-arm64.zip) for ARM64. Download [SHA256SUMS](https://github.com/SuperagenticAI/SuperagentOS/releases/download/v0.6.1/SHA256SUMS) from the
same release and [verify the ZIP](docs/quickstart.md#download-and-check-the-image)
before extracting it into a permanent directory. The images are unsigned.

Run these commands on the **host**. The first boot creates an SSH key and a
writable disk for `lab`. The downloaded template stays unchanged.

```sh
sha256sum -c superagentos-*.sha256 && tar -xzf saos-vm-linux.tar.gz
./saos-vm up lab
./saos-vm ssh lab saos info
./saos-vm ssh lab
```

### Run code in Agent Space

In the **guest SSH session**, create a project and run a Python command.
This example needs no API key.

```sh
saos provision --space demo --apply
saos ready --space demo --json
saos exec --space demo --track -- \
  python3 -c 'print(sum(range(101)), file=open("total.txt", "w"))' > receipt.json
jq '{exit_code, files_changed}' receipt.json
```

On the first run, the receipt identifies the file the command created.

```json
{
  "exit_code": 0,
  "files_changed": {
    "added": ["total.txt"],
    "modified": [],
    "removed": []
  }
}
```

Type `exit` to return to the **host**. Stop the VM and start it again.

```sh
./saos-vm down lab
./saos-vm up lab
./saos-vm ssh lab cat /work/demo/total.txt
./saos-vm down lab
```

The file still contains `5050`. The [first VM guide](docs/quickstart.md) shows
how to inspect the trace, save a checkpoint and reconnect. For a spare
computer, read the [hardware checklist](docs/hardware.md) before using the
[installer](docs/installation.md). Installation erases a whole disk.

## Bring your own intelligence

| SuperagentOS 0.6.1 | System details |
| :--- | :--- |
| **Images** | UEFI ISO and QCOW2 for AMD64 and ARM64, plus Apple Silicon RAW |
| **System** | Debian 13, systemd, ext4, APT, wired DHCP, firewall and key-only SSH |
| **Included** | Bash, Python 3, Git, GitHub CLI, tmux, Make, jq, curl and ripgrep |
| **Optional** | Codex, Claude Code, Antigravity CLI, Grok Build, SuperQode, uv and Monty |

The base image runs without a desktop, container runtime, model server or
vendor account. It has no dependency on the SuperQode repository.

An external agent can use SSH immediately. To run a client inside the guest,
open an interactive SSH session and type `saos setup`. Select any combination
of clients or press Enter to skip. The terminal shows a plan before downloading
anything. Sign in through the selected client or [map a credential](docs/onboarding.md#choose-access).

[Console and SSH preview](docs/brand/README.md) · [Pinned downloads](docs/onboarding.md#automate-the-same-plan) · [Run SuperQode](docs/agents.md#use-superqode-in-a-dedicated-vm) · [Client login commands](docs/agents.md) · [Host-held credentials](docs/broker.md)

## How a recursive build works

The [invoicing example](docs/invoicing.md) builds a small HTTP service. Its
worker delegates the ledger, HTML view and HTTP handler. The ledger delegates
two more tasks for money calculations and SQLite storage. Each child can
edit its own copy of the project. The parent receives file references and
assembles the service. The example uses deterministic Python so you can
reproduce all six tasks without paying for inference.

![Builder, private QA controller and disposable test VM exchanging the candidate, inputs and results](docs/brand/verification.svg)

The controller checks eight behaviors, including retrieval after a reboot.
A service that comes back online with an empty database fails. In a private
deployment, the controller keeps the suite and expected results. The candidate
sees the inputs it receives. A completed task only reports that the worker
finished. [Independent verification](docs/verification.md) binds a verdict to
the submitted artifact, image and test suite.

## Documentation

| I want to | Guide |
| :--- | :--- |
| Learn the design | [Architecture](docs/architecture.md) · [Benchmarks](docs/benchmarks.md) |
| Boot a machine | [Linux VM](docs/quickstart.md) · [Hardware checklist](docs/hardware.md) · [Installer](docs/installation.md) |
| Manage a persistent machine | [VM lifecycle](docs/vm.md) · [Troubleshooting](docs/troubleshooting.md) |
| Inspect output or recover a project | [Commands and checkpoints](docs/primitives.md) · [CLI reference](docs/cli.md) |
| Connect my own worker | [Recursive task contract](docs/experience.md) · [Memory and stale inputs](docs/experience.md#store-a-result-with-its-dependencies) |
| Use external tools | [MCP, HTTP and A2A](docs/interfaces.md) · [MCP filesystem](docs/mcpfs.md) |
| Check a release independently | [Private QA](docs/verification.md) · [GitHub Actions example](examples/private-qa.yml) |
| Build the operating system | [Build instructions](docs/build.md) · [Test coverage](docs/validation.md) · [Engineering milestones](docs/milestones.md) |

[Search the documentation](https://superagenticai.github.io/SuperagentOS/) · [Build the site locally](DOCUMENTATION.md)

## State of the OS

SuperagentOS is in alpha. We have tested Linux VMs on AMD64 and ARM64 and
the [Mac app on an M4 Max](docs/mac.md). Bare-metal support depends on your
firmware and devices. Check the [hardware guide](docs/hardware.md) before installing.

Agents have root access inside the guest. Keep personal credentials off the
machine and back up work outside the VM. See [what we test](docs/validation.md).

## Contributing

> [!NOTE]
> SuperagentOS is developed internally. We do not accept external pull requests
> or patches. See the [contribution policy](CONTRIBUTING.md).

## License and provenance

Original work is licensed under [Apache 2.0](LICENSE). See [NOTICE](NOTICE).
Debian packages and optional clients retain their own licenses. The builder
uses signed Debian archives and a pinned keyring. Keep the package manifest
and review [redistribution requirements](docs/build.md#license-and-provenance)
before sharing images.
