# The Agent OS Era

An invoice service accepts a record. After a reboot, it returns HTTP 200. The service looks healthy. The invoice is gone.

In a [SuperagentOS verification test](benchmarks.md#what-survived-an-interruption), a separate controller caught that failure. It knew which invoice to ask for and what the answer should contain. The test used a deterministic builder. Only the controller could decide whether the result passed.

That distinction shapes how we design an operating system for autonomous work. What should the machine remember after a restart? Which decisions should stay outside the agent’s control?

## Launch Film

<div class="sa-film" markdown="1">
<iframe src="https://www.youtube-nocookie.com/embed/ytpyPU6Zjn8?rel=0" title="SuperagentOS Official Launch Film (0:56)" loading="lazy" referrerpolicy="strict-origin-when-cross-origin" allow="encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>

[Watch on YouTube](https://www.youtube.com/watch?v=ytpyPU6Zjn8) · 0:56

</div>

## How the first user changed

### 01 / Desktop operating systems

On Windows, macOS and Linux desktops, a person signs in and returns to a familiar collection of applications, documents and accounts. The person also carries context between sessions. They remember why a migration failed yesterday and which backup they trust.

Giving a coding agent access to that desktop puts personal files and credentials within reach of the programs it runs. A dedicated guest gives the agent room to administer its own machine while the operator decides what crosses the boundary.

### 02 / Virtual machines and containers

Virtual machines gave teams a way to provision entire computers from images. Docker packaged applications with their dependencies. Kubernetes made it practical to replace failed instances and scale services across hosts.

These systems support persistent storage. The application still has to decide what to save. For an agent, a source tree alone rarely answers the next question. Which worker finished, and does its output still match the inputs?

### 03 / Ephemeral sandboxes

A disposable sandbox works well for a single calculation. Discard it after a long investigation and the next session may have to reinstall tools and repeat experiments. A mounted drive preserves files. A preconfigured VM saves setup time. Neither alone records why a particular result was trustworthy.

Consider an agent that writes a diagnosis beside a broken patch. Restoring yesterday’s checkout can erase the diagnosis along with the patch. Keeping the note forever introduces a different risk. The next worker might apply an old conclusion to code that has since changed.

### 04 / An operating system for agents

[Omarchy](https://github.com/omacom/omarchy) inspired us to make deliberate choices before the first login. For SuperagentOS, the first user may be an autonomous program. Its interface is a shell, its project lives on disk and its work may outlast the process that started it.

## Four decisions that follow

**Bring your own intelligence.** Agent Experience starts at boot. A trusted operator can connect over SSH and run Bash, Python and Git immediately. An external harness can issue commands remotely, or the operator can [choose a coding client](onboarding.md) with `saos setup`. The OS bundles no model.

**Keep memory outside the checkout.** An [Agent Space](primitives.md) holds project files under `/work`. The OS stores notes and task records separately. Bind a note to specific files and `saos memory get` checks their contents on read. If a source changes or disappears, it withholds the value and identifies the affected paths.

**Resume recursive tasks.** A parent can delegate work to child processes. After an interruption, `saos task resume ID` checks saved artifacts and reuses completed work. Unfinished calls can run again. [Design workers](experience.md) so a retry cannot accidentally send the same invoice twice.

**Keep acceptance tests independent.** An agent with root access can edit local tests. The [QA controller](verification.md) keeps private checks, expected answers and signing keys outside the builder’s machine. It tests the submitted artifact in a fresh guest and signs the result. For the invoice service, the decisive evidence is the original record retrieved after restart.

[Explore the architecture](architecture.md) · [Run on Mac](mac.md) · [Start on Linux](quickstart.md)
