# How SuperagentOS works

SuperagentOS boots a Debian 13 kernel and userspace on a dedicated UEFI
machine. It adds key enrollment, an installer, a persistent project layout
and a Python CLI for software agents. An operator can run a model-backed
harness on another machine or install a client in the guest. The OS ships without a model server.

## From boot to a shell

Both images come from the same clean operating system tree. Choose the
format according to who manages the disk.

| | VM template | Installer ISO |
| --- | --- | --- |
| Boot path | [Linux launcher](vm.md) with a QCOW2 backing image | [UEFI live environment](installation.md) |
| Identity | Launcher creates a unique key pair and reads the host key from the serial console | Supply a public key on separate seed media and compare the fingerprint on the monitor |
| Writes | A private overlay per instance, sized at creation | Temporary until you explicitly install to a blank disk |
| Next boot | Start the same named instance with its original base | Remove both media and check the installed system's new fingerprint |

The installed system starts systemd, wired networking, a firewall and
OpenSSH. There is no desktop or web administration panel. Bash opens for
interactive logins. An SSH command gets its own stdout and exit status
without the welcome message. The system uses APT for Debian packages.
[See the console and login sequence](brand/README.md).

## Who controls what

The unit of administrative access is the entire machine. Workers running as
`agent` can use passwordless sudo, read one another's files and change local
records. Assign a separate VM to each operator or project that must be
isolated. A branch keeps edits apart but offers no access control.

| Location | Responsibility | What stays there |
| --- | --- | --- |
| Operator host | Start and stop VMs, authenticate to SSH, optionally approve API routes | Operator private key, base image and VM state, [broker credentials](broker.md) |
| Agent machine | Execute code, manage dependencies, delegate and collect work | Project files, checkpoints, notes, task state and local traces |
| QA controller | Decide what counts as success and compare observations | [Test suite, expected results, signing key and evidence](verification.md) |
| Disposable test VM | Run the submitted candidate and expose behavior to QA | A copy of the candidate and the inputs it receives during testing |

## Follow a command

Suppose a worker needs to check an invoice total. In the installed guest,
give the project a name and run one Python process.

```sh
saos space create billing
saos exec --space billing --track -- python3 -c 'print(3 * 425 + 75)' > total.json
jq '{exit_code, stdout, timed_out}' total.json
```

The process starts in `/work/billing`. Its stdout is `1350` followed by a
newline. The supervisor stores a bounded log and returns a JSON receipt.
A caller can fetch a later slice of a large log with `saos output` or export
the run's lifecycle events with `saos trace export`. A command invoked directly
in Bash bypasses that recording. [Output and retention limits](primitives.md)

## What persists

| Path | Contents | Effect of restoring a project checkpoint |
| --- | --- | --- |
| `/work/NAME` | Code, dependencies and project data | Replaced with the saved tree |
| `/work/.saos` | Project identities, checkpoints and branch metadata | Managed separately from project files |
| `~/.local/state/superagentos` | Command history, SQLite notes, task records, traces and captured artifacts | Retained, including notes whose dependencies may now be stale |
| `~/.local/share/superagentos/tools` | Managed client and runtime installations | Retained |

A note can name its inputs. If their bytes change, the next lookup withholds
the old result. Save the input paths with [`saos memory put`](experience.md#store-a-result-with-its-dependencies).
For backups, keep the complete stopped machine. A checkpoint cannot restore
an erased disk or reverse an external API call.

## Recursive execution

A worker is an executable selected by the operator. The supervisor sends
one JSON request to its stdin. The worker can return a result or ask for
children. The supervisor schedules those children within the task budgets
and calls the parent again with their results in order. The worker decides
whether to delegate another round.

With `--space`, children receive separate copies or OverlayFS branches. A
parent can use artifact paths to assemble a final deliverable. The supervisor
keeps completed nodes across a restart. Resuming an interrupted task can repeat
unfinished calls, so workers should make retries safe. Try the
[Python range-sum worker](experience.md) before wiring in a paid model.

## Check a deliverable independently

![A controller sends candidate code and individual inputs to a fresh VM and returns a receipt to the builder](brand/verification.svg)

A builder can change its own logs. The controller hashes the submitted
bytes, boots an approved image and compares the candidate's behavior with
expectations it holds separately. A production gate can require a signed
statement covering the exact artifact, suite, revision and image. Read
[how to verify the evidence](verification.md#signed-evidence-and-repeat-attempts).

For a working example, follow [one service from six tasks through eight
checks](invoicing.md). One check deliberately reboots the test machine before
retrieving a saved invoice.
