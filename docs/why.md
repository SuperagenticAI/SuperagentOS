# Why I built SuperagentOS

I wanted to tell my coding agent, “Install whatever you need.”

Then I remembered what else was on my Mac.

I run [SuperQode](https://superqode.dev) there, alongside my personal files
and credentials. We built a Mac app to make SuperQode easier for people to
use. An agent can drive it from the command line. What I wanted to give
that agent was root access on a computer of its own.

DHH’s [Omarchy](https://omarchy.org) got me thinking about the choices an
operating system makes before the first login. What would I choose if the
first user were an agent?

## What should survive a reboot?

Our work on [SpecMem](https://github.com/SuperagenticAI/specmem) and
[SuperQode’s recursive harness](https://docs.superqode.dev/advanced/rlm/)
kept bringing me back to that question. [FlashDrive](https://flashdrive.com)
explores how agents share files. I was interested in what a worker could
recover on its own machine after an interruption.

In one test, we cut power to a VM just after one child task had finished.
A second was still running. When we booted the VM again and asked it to
[resume](experience.md#roles-branches-and-resuming), the parent picked up the
first worker’s saved file. Only the unfinished work ran again.

## Why ship an operating system?

For a single build, I’d happily use a container or a hosted sandbox. Give
me an Ubuntu VM and I can set up a persistent machine myself.
[t3os](https://github.com/pingdotgg/t3os) also starts with a computer
dedicated to agents. I wanted every fresh machine to know how to resume
a task and how to tell when a saved answer is out of date.

That’s why SuperagentOS keeps task records and [notes](primitives.md#search-notes)
outside the project checkout. Restoring yesterday’s code leaves the notes
intact. If a note depends on a file that changed, the OS withholds the old
answer until the bytes match again or the worker updates the note.

Giving a worker root also means it can edit its own test reports. So we
let a [separate QA controller](verification.md) judge the submitted build.
It keeps the expected answers and signing key off the agent’s machine.

I built this for SuperQode. You can bring your own agent.

[Start a VM](quickstart.md) · [Run SuperQode](agents.md#use-superqode-in-a-dedicated-vm) · [Walk through the invoice service](invoicing.md)
