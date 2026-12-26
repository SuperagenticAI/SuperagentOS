# SuperagentOS engineering milestones

A machine belongs to one trusted operator. The operator chooses the worker,
provider and goals. The OS supplies the execution, storage and communication
interfaces. A controller outside the machine decides which evidence it trusts.
There is no bundled coding agent, model daemon, desktop or container dependency.

## 1. Boot and provision

Build a clean Debian 13 base on native Linux AMD64 and ARM64 runners. Check
the UEFI ISO and uninitialized QCOW2, then exercise both in disposable QEMU.
The template has no embedded SSH identity. A first boot consumes its marker
before reading removable media. A writable overlay has its own identity and
root size. The installer still works with a blank virtual disk.

The release gate includes disk-only boot, networking, APT, externally supplied
client execution, reboot, durable data, independent QA fixtures and downloadable
media. Only the exact commit tested on both architectures qualifies.

## 2. Command execution, durable state and host credentials

- Give the worker a JSON receipt for a direct command. Bound inline output and
  local logs. Permit targeted reads of saved output and export lifecycle events.
  Distinguish output truncation, timeouts, signals and ordinary nonzero exits.
- Use SQLite WAL and FTS5 for local memory. Preserve the alpha file-dependency
  contract, support Git provenance and expiration, and withhold stale values.
  Local notes can point to evidence, but they cannot issue a QA verdict.
- Keep ext4 as the root filesystem. Work in named directories under /work.
  Make checkpoints, compare changes, restore explicitly and fork independently.
  Linux OverlayFS can share the frozen lower tree across writable branches.
  A portable copy mode must work without privileged mounts. Sibling workspaces
  prevent accidental file collisions. They share the same administrative account.
- Keep provider credentials on the host when using the optional broker. A
  trusted operator pins a route to an HTTPS origin, method, path and credential.
  Guests cannot choose arbitrary upstream destinations, credentials or headers.
  Constrain usage and retain request metadata on the host. Guests still control
  what data they send through an authorized route. A supplier can misuse a
  credential it receives. Restrict VM egress separately at the host.

Exercise the interfaces without a model. Include stale state, concurrent writes,
oversize logs, failure and timeout cases, workspace collisions, a restricted VM
and a synthetic provider. Test the actual overlay mount on Linux in a guest.

## 3. Independent verification

1. The build machine turns source into candidate bytes. It can run its own tests.
2. A separate disposable execution machine receives the candidate and individual
   requests. It never receives the private suite, expected responses, controller
   keys or storage.
3. The independent controller checks externally observable behavior, including
   CLI output and HTTP state across failure and recovery. It owns the expected
   outcomes, attempt budget and evidence. A signing key stays on this side.

Only a matching passing statement from a trusted controller can authorize a
release. Bind evidence to the candidate, image and suite. Treat transport and
infrastructure failures as inconclusive. Return a minimal public receipt. Test
for forged success, modified evidence, a changed artifact, exhausted retries
and service state lost on restart. Public CI fixtures exercise this boundary.
Private suites belong in separate, independently administered infrastructure.

## 4. Recursive work and an end-to-end demonstration

Keep decomposition, role assignment and model calls in an external worker.
The OS schedules bounded calls, records durable progress, preserves successful
siblings across resume and supports file references for large outputs. Expose
the same machine functions over a small, opt-in set of headless interfaces.
Keep the CLI usable without a server.

The demonstration starts from an objective, uses an external worker to split
work on a small invoicing service, produces an executable and checks its
behavior from a separate machine. Run deterministic fixtures for reproducibility.
Separate observed timings, bytes and catch rates from any claim about model
quality or token cost. A comparison requires identical workloads, models and
harnesses on each platform.

## Release boundaries

These milestones target Linux QEMU on AMD64 and ARM64. No physical devices
or Mac hosts are needed. Hardware-bound capabilities must be identified as
untested until exercised. A production signing identity, real subscription,
external service deployment and public bounty are operator decisions.
