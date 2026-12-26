# Troubleshooting

Start with the first failing step. Keep the original VM overlay, base image
and operator key together until you know what went wrong. Remove private keys,
credentials, host identifiers and sensitive output before sharing logs.

## The VM fails to start

From the **host** in the extracted artifact directory, check the instance and
the files it needs. Substitute your VM name for `lab`.

```sh
./saos-vm status lab
python3 --version
uname -m
sha256sum -c superagentos-*.sha256
```

| Symptom | Next check |
| --- | --- |
| Launcher cannot choose an image | Keep one matching QCOW2 and its digest file beside `saos-vm`. From a checkout, place them under `out/`. |
| Checksum or backing file mismatch | Stop. Recover the exact trusted base at the original path. Never substitute another image under an existing overlay. |
| Firmware or QEMU missing | Check the guest architecture and [host packages](quickstart.md#prepare-the-host). |
| Boot takes several minutes | Software emulation is slower than KVM. Inspect the private `boot.log` under the instance directory. |
| Instance settings changed | Network mode, architecture and size are fixed on creation. Use another name for a different configuration. |
| Guest or host disk full | Check space on the host volume and run `df -h /work` inside the guest. Review [log retention](primitives.md#reclaim-storage) before deleting anything. |

The default log path is `~/.local/state/superagentos/vms/lab/boot.log` on
the host. If you set `SAOS_VM_HOME`, look under that directory instead.

## SSH never becomes available

**VM template.** Enrollment is a one-time operation. An interrupted or
invalid first boot can consume it. Inspect the boot log and try a fresh
instance name once the cause is fixed. Attaching a new seed cannot reset an
existing instance. See [identity and storage](vm.md#identity-and-storage).

**Live installer.** Check wired DHCP, the `SAOS_SEED` label and the name
`agent.pub`. The seed should contain one Ed25519 public key. If the console
has no fingerprint, follow the [live boot checklist](hardware.md#start-without-installing).

**Changed fingerprint.** Stop and compare it with the trusted console. A new
fingerprint is expected when switching from live media to the newly installed
disk. An ordinary reboot of that installation should keep the same identity.
Do not disable host key checking.

## Setup reports a missing terminal or a live boot

Run `./saos-vm ssh lab` in an interactive host terminal, then type `saos setup`
as `agent`. For automation use `saos provision --space demo --dry-run` and
review the JSON before applying. Finish installation before applying changes.
Pressing Enter at the initial menu skips setup.

## A client is installed but cannot authenticate

```sh
saos agent list
saos doctor --agent codex --check-auth
saos ready --space demo --agent codex --json
```

Replace `codex` with your client. A local executable can be present while
its account is unavailable. A status of `unsupported` means the requested
probe cannot establish access. Check the provider's login flow, connectivity
and [credential mapping](onboarding.md#choose-access). Use `saos agent run`
to apply a mapping. Never paste tokens into a support issue.

## A note disappeared or a task stopped

A stale note is omitted from search. Run `saos memory get KEY --space NAME`.
Exit 3 means at least one dependency changed or became unreadable. Review the
paths and recompute the result before replacing the note.

For an interrupted task, inspect `saos task show RUN` and `saos trace export RUN`.
Verify the worker, stored artifacts and project paths. Stop leftover processes
before [resuming](experience.md#roles-branches-and-resuming). A retried call can
repeat external side effects.

## QA returns inconclusive

Keep the release on hold. The controller may have rejected the input, lost
SSH, exhausted its attempt budget or failed to record evidence. Review
private controller logs and check the pinned digests with the QA operator.
A fresh submission still needs a matching pass receipt. Follow
[the verification procedure](verification.md#run-on-a-qa-machine).
