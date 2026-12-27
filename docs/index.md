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

SuperagentOS 0.6.1 / Apple Silicon + Linux AMD64 & ARM64

# The Agent Operating System for *Recursive Intelligence.*

Give an agent its own Linux machine. It can install packages, write code in a persistent Agent Space and resume unfinished tasks after a reboot.

[Run on Mac](mac.md) [Start on Linux](quickstart.md) [Architecture](architecture.md)

</div>
<div class="sa-shell" markdown="1">

![SuperagentOS](brand/superagentos.svg) Agent Space &nbsp; / &nbsp; SSH

```console
$ saos provision --space demo --apply \
    | jq .space
{
  "action": "create",
  "name": "demo",
  "path": "/work/demo",
  "repository": null
}
$ saos ready --space demo --json \
    | jq .ready
true
$ saos exec --space demo -- \
    python3 -c 'print(sum(range(101)))' \
    | jq -r .stdout
5050
```

</div>
</div>

<div class="sa-proof" markdown="1">

* [**Apple Silicon**](mac.md) Native Virtualization.framework
* [**9.025 s**](benchmarks.md) Median to first result on Linux KVM
* [**331 MiB**](benchmarks.md) Headless Debian 13 AMD64 image
* [**Offline first**](mac.md) VSOCK terminal · [Apache 2.0](../LICENSE)

</div>

The Mac app is a development preview. Linux downloads and [benchmark results](benchmarks.md) use v0.6.0. For a dedicated physical machine, see the [UEFI installation guide](installation.md).

<div class="sa-setup" markdown="1">
<div markdown="1">

## Bring your own intelligence

Connect an external agent over SSH or run `saos setup` in the guest. Choose the clients you need, review the package sizes and sign in with each provider.

<div class="sa-tools" markdown="1">

[Codex](agents.md) [Claude Code](agents.md) [Antigravity CLI](agents.md) [Grok Build](agents.md) [SuperQode](agents.md#use-superqode-in-a-dedicated-vm) [Monty](onboarding.md) [uv](onboarding.md) [MCP / A2A](interfaces.md)

</div>

[Set up your first Agent Space →](onboarding.md)

</div>

[![Client and tool selection in the saos setup terminal](brand/setup-terminal.png)](brand/setup-terminal.png)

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
| Choose boot media | [VM template](vm.md) · [UEFI installer](installation.md) |
| Use external services | [Host credential broker](broker.md) · [MCP filesystem](mcpfs.md) |
| Connect a harness | [MCP, HTTP and A2A](interfaces.md) · [Worker contract](experience.md#connect-an-agent) |
| Check performance | [Boot times and first Python result](benchmarks.md) |
| Diagnose a failure | [Troubleshooting](troubleshooting.md) · [Validation procedures](validation.md) |
| Build your own images | [Native Linux build](build.md) · [Engineering milestones](milestones.md) |
| Preview first login | [Console, SSH and brand artwork](brand/README.md) |

</div>
