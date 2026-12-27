---
title: Overview
description: Boot a Linux machine for a coding agent, preserve work across reboots and verify the resulting software independently.
hide:
  - navigation
  - toc
---

<div class="sa-home" markdown="1">
<div class="sa-hero" markdown="1">
<div class="sa-intro" markdown="1">

SuperagentOS 0.6.1 / Apple Silicon · Linux · Bare Metal

# The Agent Operating System for *Recursive Intelligence.*

**Bring your own intelligence.<br>Give it a better Agent Experience.**

SuperagentOS is a headless Linux operating system built for autonomous coding agents. It keeps memory on disk, resumes interrupted recursive tasks and supports independent verification.

[Download for Mac](https://github.com/SuperagenticAI/SuperagentOS-Mac/releases/download/v0.1.0/SuperagentOS-0.1.0-arm64.dmg) [Start on Linux](quickstart.md) [Why an Agent OS →](vision.md)

</div>
<div class="sa-terminal" markdown="1">

[![The integrated SwiftTerm terminal running saos setup on an M4 Max](screenshots/setup.png)](screenshots/setup.png)

</div>
</div>

<div class="sa-proof" markdown="1">

* [**Apple Silicon**](mac.md) Native Virtualization.<wbr>framework
* [**9.025 s**](benchmarks.md) Median to first result on Linux KVM
* [**331 MiB**](benchmarks.md) Headless Debian 13 AMD64 image
* [**Offline first**](mac.md) VSOCK terminal · [Apache 2.0](../LICENSE)

</div>

[Download SuperagentOS 0.6.1](https://github.com/SuperagenticAI/SuperagentOS/releases/tag/v0.6.1) · [Linux measurements from v0.6.0](benchmarks.md) · [UEFI installation guide](installation.md)

## Launch Film

<div class="sa-film" markdown="1">
<iframe src="https://www.youtube-nocookie.com/embed/ytpyPU6Zjn8?rel=0" title="SuperagentOS Official Launch Film (0:56)" loading="lazy" referrerpolicy="strict-origin-when-cross-origin" allow="encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>

[Watch on YouTube](https://www.youtube.com/watch?v=ytpyPU6Zjn8) · 0:56

</div>

## From Human OS to Agent OS

<div class="sa-eras" markdown="1">

1. **Desktop OS** Windows, macOS and Linux desktops put a person’s apps and files in one place.
2. **Cloud and containers** VMs, Docker and Kubernetes let teams package services and run them at scale.
3. **Ephemeral sandboxes** A fresh environment isolates a run. Discard it and any unsaved context goes with it.
4. **Agent OS** SuperagentOS gives agents durable project files, memory, task recovery and a separate path for QA.

</div>

[Read the full vision →](vision.md)

<div class="sa-mac" markdown="1">
<div markdown="1">

## Native macOS App

Create a Linux machine on Apple Silicon with Apple’s Virtualization.framework. Each guest has a sparse disk on APFS. No Docker, QEMU, Homebrew or UTM is required.

Install the signed, Apple-notarized v0.1.0 DMG on macOS 14 or later. **Create & Start** downloads and verifies the v0.6.1 image on first use. On an M4 Max, first boot to authenticated SSH took **3.94 seconds** with no EFI changes.

Choose **Connect**, **Restart** or **Stop** in the manager. Offline is the default. SwiftTerm connects over VSOCK without a network adapter and blocks OSC 52 clipboard requests.

[Download for Mac](https://github.com/SuperagenticAI/SuperagentOS-Mac/releases/download/v0.1.0/SuperagentOS-0.1.0-arm64.dmg){ .sa-button } [Installation guide →](mac.md) · [GitHub](https://github.com/SuperagenticAI/SuperagentOS-Mac)

</div>

![A running ARM64 machine with Connect, Restart and Stop controls and no network adapter](screenshots/manager-light.png#gh-light-mode-only)
![A running ARM64 machine with Connect, Restart and Stop controls and no network adapter](screenshots/manager-dark.png#gh-dark-mode-only)

</div>

<div class="sa-setup" markdown="1">
<div markdown="1">

## Bring Your Own Intelligence

Connect an external agent over SSH or run `saos setup` in the guest. Choose the clients you need, review the package sizes and sign in with each provider.

<div class="sa-tools" markdown="1">

[Codex](agents.md) [Claude Code](agents.md) [Antigravity CLI](agents.md) [Grok Build](agents.md) [SuperQode](agents.md#use-superqode-in-a-dedicated-vm) [Monty](onboarding.md) [uv](onboarding.md) [MCP / A2A](interfaces.md)

</div>

[Set up your first Agent Space →](onboarding.md)

</div>

[![The hardware console and an interactive SSH session in SuperagentOS](brand/terminal.png)](brand/terminal.png)

</div>

**One trusted operator per machine.** The `agent` account has passwordless sudo. Keep personal files, private tests and signing keys outside the guest. [Review the trust boundaries](architecture.md#who-controls-what).

## What happened when we cut power

<div class="sa-paths" markdown="1">
<div markdown="1">

### Cut power

One worker had saved its result. A second was still running when the test cut power to the VM.

</div>
<div markdown="1">

### Reboot

The VM restarted from the same disk. The task record and the first worker’s output survived.

</div>
<div markdown="1">

### Resume

`saos task resume ID` reused the saved result and finished the pending work.

</div>
</div>

[Read the recovery test](benchmarks.md#what-survived-an-interruption) · [Write a recursive worker](experience.md) · [Inspect a command](primitives.md)

## Independent verification

The agent submits its build to a separate QA controller. The controller runs checks in a fresh VM and signs the result. The builder receives a receipt while the test suite and signing key stay with the controller.

[![A builder sends an artifact to private QA, which tests it on a fresh VM and returns a signed receipt.](brand/verification.svg)](verification.md)

In the [invoice service test](invoicing.md), one build returned HTTP 200 after a restart but lost its data. The controller rejected it. [Set up private verification](verification.md).

## Reference by task

| Task | Documentation |
| --- | --- |
| Understand the OS | [Architecture](architecture.md) · [CLI reference](cli.md) |
| Choose boot media | [VM template](vm.md) · [UEFI installer](installation.md) |
| Use external services | [Host credential broker](broker.md) · [MCP filesystem](mcpfs.md) |
| Connect a harness | [MCP, HTTP and A2A](interfaces.md) · [Worker contract](experience.md#connect-an-agent) |
| Check performance | [Boot times and first Python result](benchmarks.md) |
| Diagnose a failure | [Troubleshooting](troubleshooting.md) · [Validation procedures](validation.md) |
| Build your own images | [Native Linux build](build.md) · [Engineering milestones](milestones.md) |
| Preview first login | [Console, SSH and brand artwork](brand/README.md) |

</div>
