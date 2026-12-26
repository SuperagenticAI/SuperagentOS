# Running coding agents

The SSH principal is the security boundary. Dedicate a guest to one trust domain.
Use the vendor's authentication flow after installation. Never bake a token,
private key, home directory or cloud login into an ISO. A program running as
`agent` can become root, change the firewall and read every secret on that guest.

## Optional clients

See the [Agent Space onboarding plan](onboarding.md) for the proposed
optional picker.

These are independent examples for the installed guest with internet access.
Review vendor releases and pin the versions you trust. Package names here
refer to public registries. None of these clients is required to boot or install.

### SuperQode

Debian 13 provides Python 3.13. Use the released Python package in its own
environment. The OS build never checks out or imports the SuperQode repository.

```sh
python3 -m venv /work/superqode-env
/work/superqode-env/bin/python -m pip install superqode
/work/superqode-env/bin/superqode --help
```

### Codex and Claude Code

Install the desired vendor CLI under the unprivileged user's home. Select
the package you need. Use a release compatible with the installed Node.js version.

```sh
sudo apt-get update
sudo apt-get install nodejs npm
export PATH="$HOME/.local/bin:$PATH"
npm install --global --prefix "$HOME/.local" @openai/codex
codex --version
npm install --global --prefix "$HOME/.local" @anthropic-ai/claude-code
claude --version
```

For noninteractive SSH commands and systemd units use absolute executable paths.
Keep each job's checkout and virtual environment separate. Other native Linux
CLIs can use the same Bash, Python, SSH and systemd interfaces.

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
