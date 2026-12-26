# SuperagentOS 0.6.0 benchmarks

## How soon can an agent write a file?

**9.025 seconds** was the median from invoking `saos-vm up` to reading
the correct Python result back on the host. Five fresh AMD64 guests on
one Ubuntu 24.04 GitHub Actions runner used KVM. Individual results ranged
from 8.915 to 12.559 seconds.

Each trial used the same downloaded template with a new 8 GiB overlay and
fresh SSH credentials, two vCPUs and 3 GiB of guest RAM. Host caches could
stay warm. The timer included checking the base image, preparing the
overlay, enrolling the machine and logging in. The launcher checked sudo
and project storage. An external script then created an Agent Space and
ran `saos ready`. Python wrote the sum of the integers from 1 through 100
to `total.txt`. The host checked that the receipt listed the new file and
read `5050` followed by a newline over a separate SSH connection.

| Trial | QEMU to SSH readiness | Full launcher | Launch to checked file |
| ---: | ---: | ---: | ---: |
| 1 | 7.688 s | 9.703 s | 10.969 s |
| 2 | 7.314 s | 7.683 s | 8.915 s |
| 3 | 7.325 s | 7.711 s | 9.025 s |
| 4 | 10.898 s | 11.260 s | 12.559 s |
| 5 | 7.306 s | 7.682 s | 8.984 s |

The columns overlap. The final column measures the entire sequence.
The template was already downloaded and extracted. No coding client,
provider login or model response is included in the first-file time.
The readback checks a known result on a trusted test VM. Independent
verification of a submitted program uses a [separate controller](verification.md).

[Raw measurements](data/0.6.0-first-result.json) ·
[Benchmark job](https://github.com/SuperagenticAI/SuperagentOS/actions/runs/51988130834) ·
[Image revision](https://github.com/SuperagenticAI/SuperagentOS/commit/2727b272603263f26f2ec12a132f70968fa30d4c)

An [earlier trial](https://github.com/SuperagenticAI/SuperagentOS/actions/runs/51986821007)
switched from KVM to software emulation after the first guest and timed out
during client setup. We excluded that entire run, applied the image builder's
KVM access rule and checked every recorded accelerator before calculating this median.

## Repeat the measurement

Use an AMD64 Linux host with [QEMU and UEFI firmware](quickstart.md#prepare-the-host).
Check the archive and extract `saos-vm-linux.tar.gz` as described in the
[first VM guide](quickstart.md#download-and-check-the-image). From a checkout
containing the [measurement script](https://github.com/SuperagenticAI/SuperagentOS/blob/3e02b53c90ed8c07b74675e9c598096a6930ad65/bench/first_result.py),
run the following, substituting the path to your launcher.

```sh
python3 bench/first_result.py --launcher /path/to/saos-vm --repeat 5 > first-result.json
```

Each trial starts a disposable VM, checks the result, shuts down and removes
its private state. The probe stops on an error. Use `--superqode` to include
a separate network download, integrity check and CLI version check on the
last VM. That option installs the client inside the disposable guest only.

### Installing SuperQode

In a [sixth fresh KVM guest](data/0.6.0-client.json), the Python check finished
in 8.982 seconds. We then ran the [SuperQode installation](agents.md#use-superqode-in-a-dedicated-vm).
Downloading the pinned wheels, installing them, checking the installed files
and running `superqode --version` took **40.49 seconds** in that one trial.
The CLI reported version 2.51.1. Download speed varies by network. The check
did not include sign-in or a model call.

To repeat the client check on its own fresh guest, run the following.

```sh
python3 bench/first_result.py --launcher /path/to/saos-vm --superqode > client.json
```

## Boot readiness on AMD64 and ARM64

The [image build](https://github.com/SuperagenticAI/SuperagentOS/actions/runs/51977826544)
used two virtual CPUs and 3 GiB of RAM per guest. The launcher starts its
timer at QEMU launch. It stops after an authenticated SSH command confirms
passwordless sudo and a writable `/work`. The host has already checked the
base image and prepared the disk at that point.

| Measurement | AMD64, KVM | ARM64, TCG |
| :--- | ---: | ---: |
| First boot, 8 GiB disk | 9.414 s | 123.630 s |
| First boot, 20 GiB disk | 9.458 s | 123.251 s |
| Restart, 20 GiB disk | 7.351 s | 113.789 s |
| Guest RAM after readiness, 8 GiB disk | 274.4 MiB | 144.4 MiB |
| QCOW2 template | 331.1 MiB | 325.4 MiB |
| Installer ISO | 370.8 MiB | 385.8 MiB |

Each cell represents one observation. The AMD64 runner used hardware
virtualization. The ARM64 runner used QEMU software emulation. These results
cannot isolate the effect of CPU architecture. The VM boot times exclude
installation from the ISO. See [the measurement definitions](vm.md#measurements)
and `*.benchmarks.json` in each build archive.

## How much output reaches the caller?

The [log retrieval probe](invoicing.md#axbench) emits 4,096 routine build
messages and one diagnostic, changes a file and then restores the original.
Each method found the diagnostic and restored the file. The AMD64 guest
recorded these single samples.

| Method | Bytes returned | Run and retrieve | Restore |
| :--- | ---: | ---: | ---: |
| Return the whole log | 204,827 | 25.41 ms | 0.32 ms |
| Filter for a known marker | 27 | 26.42 ms | 0.33 ms |
| `saos` receipt and a query against the stored log | 939 | 421.39 ms | 137.16 ms |

Filtering is the cheapest choice when the marker is known in advance.
The `saos` path pays for a checkpoint, a command record and a saved log
that a worker can query again. The byte counts describe the payload that a
caller could forward to a model. No model participated. The experiment
cannot establish token savings, coding accuracy or a speed advantage over
other operating systems. The raw samples are in `*.axbench.json`.

## What survived an interruption?

On both architectures the test cut power to a disposable VM with one child
task complete and a second in progress. After restart, `saos task resume`
reused the completed child's artifact and finished the pending work.
[Crash recovery procedure](validation.md#reproduce-the-test-gates)

A separate test used a deterministic worker to build an
[invoice service](invoicing.md). An independent controller checked eight
behaviors on each architecture. It accepted the working service and
rejected a second service that returned HTTP 200 after reboot but had lost
its data. The fixtures are public and the demonstration keys are disposable.
For a release gate, use a [private suite and an independently trusted key](verification.md).
