# Agent Space onboarding plan

![SuperagentOS](brand/banner.svg)

**Design for 0.6.** The image already boots to a headless system with key-only
SSH, Bash, Git, Python and a writable `/work` directory. The agent picker is
an [offline design preview](brand/onboarding.html). Download and open the
HTML file to try the flow. It keeps choices in memory and never reads files,
runs commands or signs in.

## First session

Boot the installer or VM, verify the host fingerprint and connect as `agent`.
On the live installer, keep the temporary-session warning visible and defer
account setup until after installation. On an installed system the shell
should be usable immediately. Offer setup as an explicit command on first
interactive login. A user can skip it, return later or use only SSH. Never
wait for input during boot or when handling an SSH command, JSON or MCP.

### 1. Choose agents

Show five unchecked shortcuts in one screen. Offer **OpenAI Codex, Claude
Code, Antigravity CLI, Grok Build and SuperQode**. Allow multiple choices.
Skip setup goes straight to the shell. Keep GitHub optional even with zero
local agents. Each distribution still needs compatibility testing.

Keep **More agents in the ACP registry** closed until requested. On search,
show at most five matches and a link to the
[Agent Client Protocol registry](https://agentclientprotocol.com/registry).
The demo uses a small sample of names. Registry entries may describe adapters
or require an existing client. Treat these as leads for manual review. Never
run a registry-supplied command automatically or assume an ACP connection is
required to use a CLI. An offline machine can still use an external agent.

### 2. Choose access

Show only the selected clients and optional GitHub access. Default to the
vendor's own sign-in flow and allow deferral. Keep subscriptions in their
official clients. Only offer a named environment variable where the client
supports it. The proposed file picker would read a user-selected file as
data, list variable names and pass only explicitly mapped values to the
chosen process. Keep values out of the screen, shell history, plans and
traces. Do not source a file or export every value into every shell.

Prefer the [host broker](broker.md) for supported external API operations.
The guest's privileged account can read any local secret. Use scoped,
revocable credentials and keep private verification material off the guest.

### 3. Review and enter Agent Space

List proposed package sources, versions, architecture, access methods and
manual-only entries before making changes. Let the user go back without
losing earlier choices. Require explicit approval to install. With no
selections, leave packages and credentials untouched. Reopening setup should
detect existing clients and avoid reinstalling them.

Use **Agent Space** for the working area. Keep `/work`, `WORKSPACE` and the
existing `saos workspace` commands stable. Offer GitHub cloning only after the
operator chooses a repository. A local project needs no GitHub account.

## Before enabling installs

- Verify each offered distribution, its license, pinned version and integrity
  on Linux AMD64 and ARM64. Hide unsupported installs on the current CPU and
  explain how to use an external agent. Keep the base image free of clients.
- Test skip, back, offline operation, interrupted downloads, retries and a
  second login. Check narrow terminals, no-color mode and silent automation.
- Report executable availability, sign-in, repo permission and writable
  storage separately. Verify that a rejected sign-in leaves the shell usable.
  Check logs for secret leakage with dummy values. Package readiness and
  [independent work verification](verification.md) are separate results.
