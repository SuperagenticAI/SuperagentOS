# SuperagentOS identity

![SuperagentOS](banner.svg)

*The Agent Operating System for Recursive Intelligence.*

**Bring your own intelligence. Give it a better Agent Experience.**

One continuous stroke forms an A inside another A. The inner shape repeats
the outer one, like an agent delegating a smaller version of its task.
The colors tie the mark to Superagentic AI and SuperQode. The terminal keeps
the `>_` prompt. The OS runs independently of either project.

## From boot to Agent Space

![Example hardware console and interactive SSH session](terminal.png)

These examples use a development version, sample address and sample fingerprint.
Compare the full fingerprint on your own trusted local monitor before accepting
an SSH key. The [terminal frames](terminal.svg) are illustrations. The OS remains headless.

1. GRUB prints the same ASCII mark and tagline on the live installer, VM and
   installed disk. Boot continues immediately with diagnostics visible.
2. The hardware console shows the architecture, address and SSH command.
   Enrollment adds the Ed25519 fingerprint. Use the enrolled key from your
   operator computer. If the address is missing, look for the `superagentos`
   DHCP lease. Local passwords stay locked.
3. Interactive SSH shows a block version of the mark on UTF-8 terminals at
   least 80 columns wide. Use `saos setup` for optional tools, `saos space list`
   for projects and `cd /work` to enter Agent Space. Live sessions warn that
   changes disappear on reboot. Narrow, non-UTF-8 and dumb terminals receive
   a compact greeting.
4. SSH commands, pipes, JSON and MCP stdio receive no greeting or prompt.
   To silence future interactive logins and keep Bash's normal prompt,
   run `touch ~/.hushlogin`. For plain text, set `NO_COLOR=1` before the
   welcome line in `~/.bashrc`.

## Optional onboarding

See the [terminal setup guide](../onboarding.md) or download the
[interactive preview](onboarding.html) and open it locally. The preview
uses sample data and does not run in the guest. It makes no connection to
the machine. The ACP registry link opens an external site when selected.

![Browser preview of the optional client selection, with all choices unchecked](setup-preview.png)

## Artwork

Use the [vector mark](superagentos.svg) on light or dark backgrounds.
Leave one stroke width of clear space on every side. Use the
[banner](banner.svg) for documentation and the [launch cover](launch.png)
for announcements. The system icon is installed under the hicolor theme.
`/etc/os-release` advertises it as `LOGO=superagentos`.

| Color | Value | Use |
| --- | --- | --- |
| Ink | `#0B0913` | Dark background |
| Violet | `#8F39F6` | Left tip |
| Rose | `#EA208D` | Inner A |
| Orange | `#FF553C` | Right slope |
| Amber | `#FFAB08` | Right corner and prompt |
| White | `#F9F6FF` | Text on ink |

The SSH greeting uses these RGB values on true-color terminals. It falls
back to the terminal's 256-color or ANSI palette. The boot art and shell
use text only. They require no graphical service, font package or network.
