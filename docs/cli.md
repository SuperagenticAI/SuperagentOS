# Command guide

Use `./saos-vm` on the Linux host in the unpacked image directory. Run
`saos` inside the guest as `agent`. From the host, prefix a guest command
with `./saos-vm ssh lab`. Substitute the actual instance name for `lab`.
Uppercase words in command patterns stand for values you supply.

## Host launcher

| Command | Effect |
| --- | --- |
| `./saos-vm up lab --disk-gib 20` | Create a machine with a 20 GiB disk. Choose the size on first boot. |
| `./saos-vm up lab` | Start a stopped instance. A new name creates a new machine. |
| `./saos-vm status lab` | Read instance status as JSON. |
| `./saos-vm ssh lab` | Open a shell from an interactive terminal. |
| `./saos-vm ssh lab saos info` | Run a single command and return its exit status. |
| `./saos-vm down lab` | Request a clean shutdown and keep the overlay. |

Use [restricted networking](broker.md) at creation if a host broker will
mediate requests. See [VM recovery](vm.md#recovery) before forcing a shutdown.

## Guest setup

| Command | Purpose |
| --- | --- |
| `saos info` / `saos disks` | Identify the running system or inspect disk inventory. |
| `saos setup` | Review optional software, credentials and a project interactively. |
| `saos provision --space NAME --dry-run` | Preview project setup. Use `--apply` to make changes. |
| `saos ready --space NAME --json` | Check the requirements of an automated job. |
| `saos doctor --agent codex --check-auth` | Diagnose a client with an explicit, potentially online login check. |
| `saos agent list` / `saos runtime list` | Inspect optional clients and runtimes. |
| `saos agent run CLIENT -- ARGUMENTS` | Use the managed launcher and selected credential mapping. |
| `saos monty` | Read a bounded Python program from stdin after installing [Monty](onboarding.md#run-a-bounded-calculation). |

## Projects and execution

| Command | Purpose |
| --- | --- |
| `saos space create NAME` | Create a project in `/work`. |
| `saos space list` / `saos space status NAME` | Find projects or inspect recent work. |
| `saos exec --space NAME --track -- COMMAND` | Capture the command receipt and optional file diff. |
| `saos output RUN --stream stderr` | Read saved error output. Use `--offset` and `--limit` to page. |
| `saos trace export RUN` | Stream lifecycle events as JSON Lines. |
| `saos checkpoint save NAME LABEL` | Snapshot a project after stopping writers. |
| `saos checkpoint fork NAME LABEL NEW` | Make a new project from a snapshot. |
| `saos logs prune --older-than-days 14` | Preview expired command logs. Deletion requires confirmation. |

The legacy `workspace` spelling is an alias for `space`. For restore and
deletion semantics, see [Commands and checkpoints](primitives.md).

## Notes and tasks

| Command | Purpose |
| --- | --- |
| `saos memory put KEY --space NAME --source FILE` | Read a note from stdin and bind it to file contents. |
| `saos memory get KEY --space NAME` | Retrieve the note when its sources still match. |
| `saos memory search QUERY --space NAME` | Search current project notes. |
| `saos context read FILE --offset 0 --limit 4096` | Read a bounded portion of a file. |
| `saos task run GOAL --worker PATH --space NAME` | Start a [recursive task](experience.md) with a trusted executable. |
| `saos task list` / `saos task show RUN` | Find a run and inspect its tree. |
| `saos task resume RUN` | Reuse completed nodes and retry pending work. |

## Connections

Use [`saos mcp serve`](interfaces.md#mcp-over-stdio) for trusted stdio callers
or [`saos api serve --socket PATH`](interfaces.md#http-and-a2a-over-a-private-unix-socket)
for local HTTP and A2A. For outbound calls see [`saos request`](broker.md)
and [`saos mcpfs`](mcpfs.md). The `saos-probe` utility checks
[protocol discovery](agents.md#interoperability).

## Exit status

| Operation | Status to handle |
| --- | --- |
| `saos exec` | Child exit code, 128 plus signal number, or 124 for a deadline. Inspect `timed_out`. |
| `saos ready` | 0 for ready, 1 for unmet requirements, 2 for invalid configuration or usage. |
| `saos memory get` | 0 for current, 2 for missing or invalid, 3 for stale dependencies. |
| `tools/qa.py` on the QA controller | 0 for pass, 1 for failure, 2 for inconclusive. Validate the [matching evidence](verification.md) before release. |

For the exact flags available in a running image, use `saos --help` or
append `--help` to a subcommand such as `saos task run`.
