# Working inside a headless machine

The CLI runs as the enrolled operator. The default working area is `/work`.
All commands in a machine share its trust and administrative privileges.
Keep private acceptance suites and signing keys on a different machine.

## Agent Spaces

`saos space` is the primary command. Existing `saos workspace` and
`--workspace` calls are aliases for the same operations and `/work/<name>`
paths. No checkout migration is needed. Use `saos space list` to find
projects and `saos space status invoices` to see checkpoints, mount state,
recent note keys, commands and task runs with trace availability and artifact
counts. Each list shows up to 20 entries. For details use `saos output RUN`,
`saos task show RUN` or `saos trace export RUN`.

The stable project ID lives under `/work/.saos/identities` and is assigned
on first use. The default operator state in `~/.local/state/superagentos`
survives checkout restore. Keep `SAOS_STATE_DIR` outside the project.
Deleting a space through the CLI retires its ID. Recreating the name starts
a new history. Checkpoints remain keyed by name. Use the CLI for deletion,
since manually replacing a directory can retain the old ID.

## Run code and request only the relevant output

```sh
saos space create invoices
saos exec --space invoices --timeout 30 --track --inline 128 -- \
  bash -c 'printf "one\ntwo\nthree\n" | tee result' > receipt.json
id=$(jq -r .run receipt.json)
saos output "$id" --lines 2:3 --grep two
saos output "$id" --stream stderr --offset 0 --limit 4096
saos output "$id" --stream changes
saos trace export "$id" > events.jsonl
```

Commands and task workers inherit the caller's umask. Private state uses
a restrictive umask of 0077. Commands run directly with stdin closed. Pass a shell explicitly for a pipeline.
The CLI propagates the command status, reports signals as 128 plus signal
number and returns 124 for a deadline. Inspect `timed_out` to disambiguate.
The receipt includes the group leader PID, elapsed milliseconds, Linux peak
RSS in KiB, byte counts and truncation flags. Default inline output is 4 KiB
per stream. The saved prefix defaults to 8 MiB per stream. Use
`--log-limit BYTES` up to 64 MiB. The process keeps draining output after
the cap. Pages use byte offsets, up to 64 KiB, with UTF-8 replacement for
invalid text. Line numbers are inclusive and grep uses a literal substring.
Resume with the returned `next_offset`, including when a matching line
spans pages. A text page can use up to three extra bytes to complete its
first UTF-8 character if the requested limit is smaller. Read raw pages
for an uninterrupted sequence. Treat logs as sensitive.

`--track` compares file contents, modes and links in quiescent trees of up
to 50,000 entries. It skips Git metadata, workspace metadata and local state.
A concurrent writer can affect the diff. It is optional because reading a
large tree adds overhead. The receipt includes up to 32 paths per change type.
The trace contains lifecycle and resource events. Host launcher observations
live in the private instance directory in `events.jsonl`. Neither mechanism
records model reasoning. Direct activity outside these commands is unobserved.

## Branch a project

```sh
saos checkpoint save invoices baseline
saos checkpoint fork invoices baseline research --overlay
saos exec --space research -- bash -c 'echo experiment >> result'
saos checkpoint diff invoices baseline
saos space unmount research
saos space mount research
saos checkpoint list invoices
```

A named project is a directory under `/work` or `SAOS_WORK_ROOT`.
Quiesce all writers before checkpointing. The runtime flushes checkpoint
files, directories and branch metadata before recording delegated children
in SQLite. Allow space and time for complete copies on ext4. A save takes a complete snapshot
using `cp -a --reflink=auto`. This costs a full copy on ext4. Forking an
already saved checkpoint with `--overlay` uses a read-only lower tree and a
private writable upper layer. The active branch needs a Linux mount using
the guest's passwordless sudo. After reboot, remount it before use.
Omit `--overlay` for an ordinary independent copy that needs no mounts.
Retain `.saos` metadata with the work root. Modifying a lower tree while
mounted is unsafe. These cooperating workers can still access sibling files.

`saos checkpoint restore invoices baseline --replace` exchanges a prepared
tree with a stopped, ordinary workspace and returns the old tree's backup
label. Use a new fork for a mounted branch. The restore replaces the directory
itself. Reopen existing shells and file descriptors to see the new tree.

## Search notes

```sh
printf '%s\n' 'Use integer cents for line totals' | \
  saos memory put billing --space invoices --tag accounting --ttl 3600 --source /work/invoices/result
saos memory search 'integer cents' --space invoices --tag accounting
saos memory get billing --space invoices
```

Use `--space NAME` on put, get, list, search and forget for project notes.
Omit it to access the original unscoped notes. After a restore, an unbound
lesson remains readable and a note bound to changed bytes becomes stale.

The per-user SQLite database uses WAL and FTS5. Search accepts a literal
token phrase. Stale notes are omitted from search. Add `--git /path/to/repo`
to bind a note to HEAD, the index, status and changed or untracked file bytes.
Use the repository root. Ignored files, nested repository contents and external
systems require explicit dependencies. Add `--receipt FILE` to track a local
receipt's hash. This does not confer trust. On first use, legacy JSON notes
are imported transactionally. Original files remain as backups. A forgotten
note is no longer returned, but backups and database pages may retain bytes.

## Reclaim storage

Run maintenance from outside the target tree. Quiesce writers first.
Workspace names refer to real top-level directories under the work root,
including manually created ones. Review the list before permanent deletion.

```sh
saos space list
saos space unmount research   # only for a mounted overlay
saos space delete research --confirm
saos checkpoint delete invoices baseline --confirm
saos logs prune --older-than-days 14
saos logs prune --older-than-days 14 --confirm
```

Workspace deletion leaves its checkpoints intact. A checkpoint stays
protected while an overlay references it, even offline. Unmount nested
filesystems first. Deleting a workspace needed by a suspended task prevents
resume. An active supervisor, command or log reader using the same state
directory blocks deletion, restore and unmount across spaces. This lock cannot detect unrelated processes.
Log pruning previews completed command directories by receipt age unless
confirmed. It removes output, receipts and change lists together. Traces,
notes, task records and saved task artifacts remain. A zero-day cutoff
selects all completed commands.

## Keep a job running after SSH disconnects

SSH runs Bash. Use Python 3, Git, Make, curl, jq, ripgrep and isolated Python
environments under `/work`. A lingering systemd user manager allows jobs to
outlive an SSH connection. Run this example on the installed guest. A transient user service ends on reboot.

```sh
cd /work
saos info | jq .
printf 'initial checkout' | saos memory put project
saos memory get project
saos task list
systemd-run --user --unit=job-1 --working-directory=/work \
  python3 -c 'from pathlib import Path; Path("result").write_text("done")'
journalctl --user -u job-1
```

[Agent setup](agents.md) covers SuperQode, Codex, Claude Code and protocol
discovery. No vendor credentials or agent binaries are baked into the image.
Inbound traffic defaults to SSH, DHCP and ICMP. Use SSH local port forwarding
to reach a guest service. Treat all agent code and installed packages as trusted.
