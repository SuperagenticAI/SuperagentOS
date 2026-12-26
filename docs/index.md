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

SuperagentOS 0.6.0 &nbsp; / &nbsp; AMD64 + ARM64

# The Agent Operating System for *Recursive Intelligence.*

Give a coding agent root access on its own Linux machine. If a task is interrupted, the agent can resume after reboot and reuse the work it already finished.

[Start a Linux VM](quickstart.md) [See the architecture](architecture.md)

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

## Where to start

<div class="sa-paths" markdown="1">
<div markdown="1">

### [First boot](quickstart.md)

Launch a preinstalled VM and check that a file survives a reboot. For a spare machine, start with the hardware checklist.

[Hardware checklist](hardware.md)

</div>
<div markdown="1">

### [Bring your own intelligence](onboarding.md)

Run an external agent over SSH or choose a client at the terminal. Review the downloads and decide how it gets credentials.

[Supported clients](agents.md)

</div>
<div markdown="1">

### [Independent verification](verification.md)

Hand the candidate to a private QA controller. Learn what the agent sees and how to check a signed result.

[Example service](invoicing.md)

</div>
</div>

## What happened when we cut power

One worker had finished and a second was still running. After reboot, the parent reused the completed worker’s file and resumed the pending task. [See the recovery test and first-boot measurements](benchmarks.md).

[How SuperagentOS works](architecture.md) · [Use SuperQode](agents.md#use-superqode-in-a-dedicated-vm)

## A project that survives a reboot

An Agent Space is a directory under `/work`. Save a checkpoint before a large edit, fork a branch for each worker and look up the output of one command by its run ID. The task supervisor records progress separately so a later session can resume unfinished work.

[Inspect a command](primitives.md) · [Write a recursive worker](experience.md) · [Browse the CLI](cli.md)

![Interactive terminal capture showing the optional client choices](brand/setup-terminal.png)

**One trusted operator per machine.** The `agent` account has passwordless sudo. Keep private tests and signing keys outside the guest. Read the [trust boundaries](architecture.md#who-controls-what) before connecting an agent.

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
