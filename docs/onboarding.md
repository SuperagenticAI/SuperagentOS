# First session in Agent Space

![SuperagentOS](brand/banner.svg)

Connect as `agent` using the enrolled SSH key after installation. Verify the
host fingerprint on the trusted console. On the live installer, finish the
installation first. The installed system boots straight to SSH. No wizard,
agent client or account is required.

## Start working immediately

An external agent can use a project over SSH with no vendor credentials on
the guest. These commands create a project, check the environment and run code.

```sh
saos provision --space demo --apply
saos ready --space demo --json
saos exec --space demo -- python3 -c 'print(6 * 7)'
saos space status demo
```

The checkout is `/work/demo`. See [Agent Spaces](primitives.md) for snapshots,
scoped memory, history and deletion. Use `tmux new -s demo` for a persistent
terminal session across SSH disconnects. Reboots end tmux sessions.

## Pick tools at a terminal

Run **`saos setup`** on an installed machine. All five clients start unchecked.
Enter numbers like `1 3`, choose `none` for a project or utilities only, or
press Enter to skip setup at the first prompt. Review the download sizes,
sources, access settings and project path. At the review prompt, **press Enter
to apply** the plan. Type `back` to edit your choices or `cancel` to exit.
Setup can be run again. It never signs in automatically.

![Terminal capture of the 0.6 client selection prompt](brand/setup-terminal.png)

The image shows the actual `saos setup` prompt with terminal styling added for readability. The [interactive design preview](brand/onboarding.html) runs separately in a browser and cannot configure your machine.

Type `? name` or run `saos agent search name` to see at most five matches.
The offline list contains names and IDs from the [ACP registry](https://agentclientprotocol.com/registry)
snapshot of 26 December 2026. Entries can be adapters or depend on other
software. No registry commands, package URLs or scripts are imported.
Discovering a name does not add it to the install list.

### Follow an installation

Once you confirm, setup shows the current tool and an elapsed clock for each
stage. Downloads show transferred MiB and the current file. Python installs
show how many wheels have written their records. Verification counts files
as it hashes them. Sample updates from a SuperQode installation follow.

```text
  [1/3] SuperQode
    Downloading  0:04   33%  17.7/53.3 MiB  40/86  ~0:08 left
    Installing wheels  0:10  44/86
    Verifying  0:01   62%  11,212/18,033 files
    Saving to disk  0:00
    Installed SuperQode 2.51.1
```

Time remaining applies to the current download or verification stage.
If its counter stops moving for ten seconds, `unchanged` replaces the
estimate. Keep the terminal open through the disk write. The installer
creates the selected Agent Space after the packages finish.

If a step fails, correct the problem and repeat setup. It checks completed
packages before reusing them. The final message reports elapsed time.
Sign in separately with the client's own command.

## Automate the same plan

```sh
# Plans are JSON. Omit --apply to preview changes.
saos provision --space demo --agent codex --agent claude --runtime monty --dry-run
saos provision --space demo --agent codex --agent claude --runtime monty --apply
saos agent list
saos runtime list
saos agent install agy grok --apply
saos runtime install uv --apply
```

Use `saos provision` for SSH commands and jobs. It returns JSON without
interactive progress or prompts.
Choose only tools you trust and whose vendor terms you accept. A request can
succeed partially. If the second package fails, the first remains installed.
Correct the cause and repeat the same command. Each tool is staged privately
and becomes available through a single link on success. No installer runs as
root. The system rejects applying changes from live media.

| Choice | Locked version | Source | AMD64 download | ARM64 download |
| --- | --- | --- | ---: | ---: |
| OpenAI Codex · `codex` | 0.180.0 | OpenAI native npm package | 155.9 MiB | 158.1 MiB |
| Claude Code · `claude` | 2.1.358 | Anthropic native npm package | 158.1 MiB | 162.4 MiB |
| Antigravity CLI · `agy` | 1.6.4 | Google Storage | 127.2 MiB | 116.6 MiB |
| Grok Build · `grok` | 1.0.116 | xAI native npm package | 58.8 MiB | 53.6 MiB |
| SuperQode · `superqode` | 2.51.1 | PyPI wheels | 53.3 MiB | 52.9 MiB |
| Monty · `monty` | 1.7.0 | PyPI wheels | 21.0 MiB | 20.0 MiB |
| uv · `uv` | 0.14.0 | PyPI wheel | 17.0 MiB | 16.3 MiB |

These are compressed transfer sizes. Allow space for extraction and installed
files. The image uses signed Debian 13 main packages including Git, GitHub CLI,
tmux and Python with venv and Brotli support. All seven optional packages
are downloaded separately. No Node.js, npm lifecycle scripts or source builds
are needed for these pins. Each wheel environment uses Debian Python 3.13
and its pip wheel with indexes and dependency resolution disabled, followed
by `pip check`.

The [package lock](../rootfs/usr/local/lib/superagentos/packages.json) records
exact HTTPS locations, lengths and SHA-512 for native archives or SHA-256
for every wheel. The lock checks bytes against the chosen releases. Review
publishers, dependencies, licenses and updates separately. The OS license
does not cover third-party downloads. To work offline, supply the original
files in one directory using the final filenames in the lock. For example,
`saos runtime install monty --offline-dir /media/cache --apply` needs all
four wheels for the current CPU. Missing or altered files stop the install.
Offline mode refuses a new repository clone.

Clients and uv are linked under `~/.local/bin`. Managed files and receipts
live under `~/.local/share/superagentos/tools`. The launcher and readiness
checks compare the full installed tree against its local receipt, including
library files, helpers, permissions and symlink targets. A mismatch or a
receipt from a development build that covered only the executable requires
manual review and a fresh install. The receipt can detect local changes.
Anyone controlling the guest can replace both the payload and the receipt.

External clients in `~/.local/bin`, `/usr/local/bin` or the system path are
reused as `use-existing`. Plans and readiness checks mark them
`verified: false`. An executable can satisfy an availability check even
when its contents have no verified provenance. Audit these tools before use.

## Choose access

Sign in through each vendor's own client. For example, run
`saos agent run codex -- login --device-auth` or
`saos agent run agy -- login --no-browser`. See [client commands](agents.md).
Keep subscription sessions in the official clients. Authentication, pricing
and acceptable use depend on each provider.

For a private credentials file, use a trusted transfer method and store it
**outside `/work`**, for example at `~/.config/saos/credentials.env`.
Use a regular file owned by `agent` with mode 0600, no links and at most
64 KiB. Use one UTF-8 `NAME=value` per line. Blank lines and lines beginning
with `#` are ignored. A single pair of matching quotes is stripped.
No shell evaluation, expansion, `export` or duplicate names are allowed.

```sh
saos provision --github --agent claude --env-file ~/.config/saos/credentials.env \
  --bind gh=GH_TOKEN --bind claude=ANTHROPIC_API_KEY --apply
saos agent run gh -- auth status
saos agent run claude -- --help
# Clear the mapping and use vendor login again.
saos provision --agent claude --bind claude=login --apply
```

An explicit `--env-file` requires `--bind`. Select one variable per client. Codex supports `CODEX_API_KEY` for exec
and forwarding `OPENAI_API_KEY` for configurations that use it. Claude Code
uses `ANTHROPIC_API_KEY`. SuperQode accepts `OPENAI_API_KEY`,
`ANTHROPIC_API_KEY`, `GEMINI_API_KEY` or `XAI_API_KEY`. GitHub CLI accepts
`GH_TOKEN`. Use vendor sign-in for Grok Build and Antigravity.

The mapping stores only a file path and variable name in private
`access.json`. The launcher rereads the file on each invocation and passes
only the selected secret in a filtered environment. Launching a client
directly bypasses these mappings. Child processes can inherit the value.
Never put secrets in command arguments. Clients can read their own config,
store credentials or log sensitive output. A local agent has passwordless sudo
and can read every local file. Use revocable credentials and the
[host broker](broker.md) for supported operations that must keep secrets
off the guest.

### Optional GitHub checkout

Use `gh auth login` explicitly or map `GH_TOKEN` first. To check repository
visibility and clone after review, run the following.

```sh
saos doctor --repo OWNER/REPO
saos provision --space demo-repo --repo OWNER/REPO --apply
cd /work/demo-repo
```

Use `OWNER/REPO` without a `.git` suffix. A matching Git origin is reused without
pulling or resetting files. A different origin or unrelated nonempty
directory stops provisioning. Choose a different space to keep both.
No signing keys, global Git identity or credentials are written by setup.

## Check the requirements of one job

```sh
saos doctor
saos ready --json --space demo --runtime monty
saos doctor --agent codex --check-auth
saos ready --github --check-auth --json
```

The default checks require Bash, Python, Git and readable, searchable,
writable project storage. A full filesystem reports `no-space` separately.
GitHub CLI and tmux are informational by default. Specify agents, runtimes,
a space or GitHub as needed. Use `--check-auth` for explicit status probes.
`--repo` requests a GitHub sign-in and repository visibility check. These
probes may contact providers. Repository visibility does not guarantee push
access. A failed probe can mean an expired login or a connectivity problem.

An unchecked login or readable key is never evidence of a working account.
Codex, Claude Code, Antigravity and GitHub have supported status probes.
A required check with no reliable probe, including a mapped model API key,
returns `unsupported` and fails closed. JSON output uses schema 1. Exit 0
means all requested checks passed, 1 indicates unmet requirements and 2
indicates a usage or configuration error. Independent QA is a separate step.

## Run a bounded calculation

```sh
saos runtime install monty --apply
printf '%s\n' 'print(sum(range(101)))' | saos monty
```

The optional Monty interpreter receives one program on stdin. Each call
starts a fresh process with a minimal environment, no host mounts, no host
callbacks, no inherited input and Linux `no_new_privs`. The limits are 64 KiB
of source, 32 MiB of interpreter heap, 128 recursion levels, no sleep budget,
two CPU seconds, four wall seconds, 1 GiB of process address space and
64 KiB per output stream. The runtime works in a private directory under
`/tmp` with a 64-descriptor limit. On exit or timeout the launcher stops
the process group. Unsupported code, timeouts and overflows fail.
**There is no automatic retry under CPython.**

The JSON result includes bounded stdout and stderr. The trace records the
source digest, runtime version, limits and outcome without source or output.
Treat the returned streams as sensitive. Monty is for restricted computations
on a trusted machine. Use ordinary Linux explicitly for general programs.
Keep hidden tests, QA credentials and signing keys on the
[separate verification controller](verification.md).
