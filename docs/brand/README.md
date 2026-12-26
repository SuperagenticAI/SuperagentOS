# SuperagentOS identity

![SuperagentOS](banner.svg)

*The Agent Operating System for Recursive Intelligence.*

**Bring your own intelligence. Give it a better Agent Experience.**

The **A** carries the angled strokes of Superagentic AI. The terminal
chevron, cursor and three pixels carry SuperQode's command-line motif.
The operating system has its own mark. Neither product is a runtime dependency.

## What you see

![Example hardware console and SSH session](terminal.svg)

The preview uses an example address and fingerprint. Compare the actual
fingerprint on the trusted local monitor with SSH before accepting a key.
The frames above are presentation graphics. The OS draws only terminal text.

- **Boot** — GRUB identifies the live installer, VM or installed system and
  continues immediately. Boot diagnostics remain visible.
- **Local console** — A compact ASCII mark sits beside the version,
  architecture and network address. Enrollment prints the host fingerprint.
  If the address has not appeared, check the DHCP lease for `superagentos`.
  Local passwords are locked. Use SSH from your operator machine.
- **Interactive SSH** — The wide UTF-8 banner shows the system or live
  installer, a machine information command and the workspace path. The live
  session also warns that its changes are temporary. Narrow terminals and
  `TERM=dumb` get compact text. To keep the default Bash prompt and skip
  the welcome on future logins, run `touch ~/.hushlogin`. To disable just
  the welcome colors, set `NO_COLOR=1` before the welcome line in `~/.bashrc`.
- **Automation** — No banner in SSH commands, pipes, CLI JSON or MCP stdio.
  The VM launcher requests a terminal only for a person opening a shell.

## Assets

Use the [transparent vector mark](superagentos.svg) on light or dark
backgrounds. Leave at least one cursor height clear on all sides. Use the
[banner](banner.svg) for documentation and the [launch artwork](launch.png)
for a release cover. Only the small vector icon ships in the filesystem.
The OS advertises it in `/etc/os-release` as `LOGO=superagentos`.

| Color | Value | Use |
| --- | --- | --- |
| Ink | `#0B0913` | Dark background |
| Violet | `#8F39F6` | Left stroke |
| Rose | `#EA208D` | Command chevron |
| Amber | `#FFAB08` | Pixels and cursor |
| White | `#F9F6FF` | Text on ink |

ANSI colors follow the operator's terminal palette. The OS does not
install fonts, a graphics server or a boot splash service.
