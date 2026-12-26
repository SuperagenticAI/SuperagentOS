![SuperagentOS | The Agent Operating System for Recursive Intelligence. Bring your own intelligence. Give it a better Agent Experience.](docs/brand/banner.svg)

<p align="center">
  <a href="docs/quickstart.md"><strong>Start a VM</strong></a> &nbsp; · &nbsp;
  <a href="#documentation">Documentation</a> &nbsp; · &nbsp;
  <a href="docs/architecture.md">Architecture</a> &nbsp; · &nbsp;
  <a href="docs/benchmarks.md">Benchmarks</a> &nbsp; · &nbsp;
  <a href="#contributing">Contributing</a> &nbsp; · &nbsp;
  <a href="https://github.com/SuperagenticAI/SuperagentOS/releases">Releases</a>
</p>

# SuperagentOS

Give a coding agent root access on a computer of its own. SuperagentOS is a
headless Linux distribution where an agent can install packages, write code
and resume unfinished work after a reboot.

| [First Python result](docs/benchmarks.md) | AMD64 VM image | [Architectures](docs/build.md) | [Project license](LICENSE) |
| :---: | :---: | :---: | :---: |
| **9.025 s** | **331.1 MiB** | **AMD64 + ARM64** | **Apache 2.0** |

Median time from launch to a checked file on five fresh AMD64 KVM guests with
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

## Start a Linux VM

> **Use a dedicated machine.** The `agent` account has unrestricted passwordless
> sudo. Anyone with its SSH key controls the guest and can read its local
> secrets. Keep personal data, signing keys and private acceptance tests elsewhere.

The `saos-vm` launcher targets Linux with QEMU. On a Mac, including Apple
Silicon, use SSH to a Linux host. Native macOS launch is untested.

On a Linux host with Python 3.11+, [install QEMU and the UEFI firmware](docs/quickstart.md#prepare-the-host).
Choose the matching 0.6.0 archive from [GitHub Releases](https://github.com/SuperagenticAI/SuperagentOS/releases)
when available. For a candidate build, download `superagentos-amd64` or
`superagentos-arm64` from a trusted, successful [Build and boot run](https://github.com/SuperagenticAI/SuperagentOS/actions/workflows/iso.yml).
Extract it into a permanent directory. The images are unsigned. Check the
source revision before relying on the accompanying checksums.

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

| SuperagentOS 0.6.0 | System details |
| :--- | :--- |
| **Images** | UEFI installer ISO and preinstalled QCOW2 for AMD64 and ARM64 |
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

These Markdown guides also build as a
[searchable GitHub Pages site](DOCUMENTATION.md).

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
