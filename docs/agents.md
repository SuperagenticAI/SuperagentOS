# Running coding agents

The SSH principal is the security boundary. Dedicate a guest to one trust domain.
Use the vendor's authentication flow after installation. Never bake a token,
private key, home directory or cloud login into an ISO. A program running as
`agent` can become root, change the firewall and read every secret on that guest.

## Optional clients

Run `saos setup` interactively or choose clients by name. The
[Agent Space guide](onboarding.md) lists exact versions, sources, environment
mappings and offline options. Plans are previews until you specify `--apply`.
The base OS runs independently of any client or the SuperQode repository.

```sh
saos agent list
saos agent install codex claude --apply
saos agent run codex -- login --device-auth
saos agent run claude -- auth login
```

Other optional clients provide their own login and help commands.

```sh
saos agent install agy grok superqode --apply
saos agent run agy -- login --no-browser
saos agent run grok -- login --device-auth
saos agent run superqode -- auth --help
```

The launcher supplies only explicitly mapped credentials. For noninteractive
SSH commands and systemd units use `saos agent run` or absolute paths.
Keep each project's checkout and virtual environment separate. Other native
Linux CLIs can use the same Bash, Python, SSH and systemd interfaces.

## Use SuperQode in a dedicated VM

[SuperQode](https://superqode.dev) is an optional harness for coding agents.
An external agent can connect to the OS over SSH without installing it.
To put the CLI inside a dedicated machine, connect to a running VM with
`./saos-vm ssh lab` and run these commands in the guest.

```sh
saos provision --space project --agent superqode --dry-run
saos provision --space project --agent superqode --apply
saos ready --space project --agent superqode --json
cd /work/project
saos agent run superqode -- --version
saos agent run superqode -- auth --help
```

On a new 0.6.0 image, the plan selects the pinned SuperQode 2.51.1 wheels.
The readiness check covers the installed files and project directory. For a
model-backed session, follow the [SuperQode guide](https://docs.superqode.dev/)
and give the guest only credentials intended for that machine. You can also
[bind a single API key](onboarding.md#choose-access) to the launcher.

SuperQode's [recursive harness](https://docs.superqode.dev/advanced/rlm/)
controls how a model divides a task. The [OS worker protocol](experience.md)
is a separate interface for scheduling executable workers. Installing the
client alone does not connect the two or start a background model.

## Interoperability

`saos-probe` prints JSON to stdout and exits nonzero on negotiation errors.
Run only trusted commands. The stdio probes start a subprocess, negotiate and
stop it. They do not process a prompt, submit tasks or persist an agent session.

```sh
# Model Context Protocol. Initialize, notify, list the first page of tools.
saos-probe mcp /path/to/mcp-server --stdio
# Agent Client Protocol. Negotiate version 1 and show capabilities.
saos-probe acp /path/to/acp-agent
# Agent2Agent. Discover the well-known agent card on a trusted origin.
saos-probe a2a https://agent.example.org
```

The MCP probe requests 2025-06-18 with support for 2025-03-26 and 2024-11-05.
ACP here means the Agent Client Protocol. A2A discovery uses
`/.well-known/agent-card.json`. These checks cover discovery and capability
negotiation. Full sessions, authentication and task exchange belong to your
chosen clients. Install protocol SDKs in a separate venv as needed.

```sh
python3 -m venv /work/protocols
/work/protocols/bin/python -m pip install mcp agent-client-protocol a2a-sdk
```
