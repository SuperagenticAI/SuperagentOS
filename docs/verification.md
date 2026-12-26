# Independent verification

A builder with root can change the files, processes and reports on its own
machine. Keep acceptance policy in a **separate QA trust domain**. This includes
the test definitions, expected answers, trusted OS image, verification code,
CI credentials and private evidence. Do not grant the builder access to that
repository, runner, identity or storage. An extra account on the builder's
machine is insufficient.

## Boundary

```text
Builder machine                 Private QA controller         Fresh test VM
  executable bytes ───────────► pin artifact + ISO
                                boot approved media ────────► live SuperagentOS
                                send executable ────────────► /opt/candidate
                                send one input ─────────────► transient unit
                                compare to expected ◄──────── exit + stdout
                                save private evidence
  public verdict ◄───────────── emit receipt                  destroy VM
```

[tools/qa.py](../tools/qa.py) runs on a dedicated Linux controller. Use
reviewed, pinned copies of it, [tools/vm.py](../tools/vm.py) and
[tools/seed.py](../tools/seed.py) from the
same trusted revision. No QA controller or acceptance suite is installed in
the guest. A source PR can change public tests in this repository. Those
tests only exercise the infrastructure. The private suite has an independent
owner, review process and release cadence.

A candidate is one executable file (native binary or script with a shebang),
up to 32 MiB, that reads stdin and writes stdout. There is no dependency
installation, archive extraction or execution of candidate code on the
controller. This first adapter covers CLI behavior only.

The controller verifies the artifact digest, pins the ISO digest, boots
read-only media with a fresh enrollment key, copies the bytes and compares
the received digest before starting any program. The private key stays on
the controller. There is no shared workspace, forwarded SSH agent or persistent
disk. QEMU restricts outbound networking and allocates the loopback port.
The controller pins the host key from the VM console before logging in.
Use an ISO from alpha.3 or later. Each case gets a transient systemd service
with a dynamic user, private network, IPC, devices and 16 MiB shared memory
mount. It has a 15-second runtime, two-second stop grace period, 512 MiB of
memory and a 64-task limit. The VM is destroyed
after each submission. Cases share a kernel within that submission.

**The program necessarily observes the input delivered to it.** The QA
controller keeps the suite, comparisons and expected values private. Never
use real secrets as test inputs. Use synthetic cases and rotate them. Repeated
submissions, timing and pass/fail signals can reveal information. Limit retries
at the CI boundary. This alpha has no claim of perfect isolation. Use a
disposable, patched runner with independently restricted egress and no
unrelated secrets. Do not use it to evaluate hostile code on a valued machine.

## Run on a QA machine

Install Python 3.11+, OpenSSH client, xorriso, QEMU and the UEFI firmware for
the selected architecture. The same packages used for the boot tests suffice.
Use a trusted, immutable ISO path and independently approved SHA-256. Never
take the verifier or ISO from the candidate submission.

Create a private JSON array outside the builder's workspace. Each object has
exactly two UTF-8 strings, `stdin` and `stdout`. The suite is limited to 4 MiB,
1–100 cases and 64 KiB per string. This **public example** targets a program
that uppercases its input.

```json
[{"stdin":"hello\n","stdout":"HELLO\n"},{"stdin":"42","stdout":"42"}]
```

Use approved values for both digests. For a local rehearsal, `make qa-smoke`
creates synthetic fixtures and uses the local build manifest. For actual QA,
a trusted handoff must identify the bytes to test.

```sh
python3 -I tools/qa.py --arch amd64 \
  --artifact /incoming/candidate --sha256 "$ARTIFACT_SHA256" \
  --iso /qa/approved.iso --iso-sha256 "$IMAGE_SHA256" \
  --suite /qa/private/suite.json --evidence /qa/private/evidence
```

Only the receipt goes to stdout. A typical receipt contains three fields.

```json
{"id":"…","artifact_sha256":"…","verdict":"pass"}
```

| Exit | Verdict | Interpretation |
| --- | --- | --- |
| 0 | pass | Every invocation returned zero and matched stdout byte for byte |
| 1 | fail | At least one mismatch, oversized output or unsuccessful guest execution |
| 2 | inconclusive | Invalid input, digest mismatch, transport error, missing evidence or another controller failure |

An invocation or infrastructure failure may produce no valid receipt.
**Require exit 0, a valid pass receipt and the correct artifact hash together.**
A guest service failure can also surface as a failed check. Investigate
infrastructure problems in QA before attributing a failure to the change.
Success covers only the specified behavior of the tested bytes. Repeat QA
when the artifact, suite, platform or trusted image changes.

Guest exit 255 is recorded as 254 to reserve SSH status 255 for transport
errors. Output above 64 KiB fails the case.

The private file `<id>.json` records the suite and image digests, artifact
identity, architecture, timestamps, phase, per-case index, exit code, outcome
and stdout digest. It contains no raw stdout, stderr or test inputs. Evidence
is private to QA and unsigned. Keep it in protected storage. A local copy of
a receipt on a builder is advisory. Bind release automation to the trusted
status issuer and release only the tested bytes.

## Optional GitHub integration

[examples/private-qa.yml](../examples/private-qa.yml) is a manual dispatch
template. The normal image workflow uses **public synthetic fixtures only**.

1. Create a separate private QA repository. Limit access to QA maintainers,
   protect the default branch and restrict workflow changes. Copy the reviewed
   `qa.py`, `vm.py` and `seed.py` under `tools/`, the template to
   `.github/workflows/private-qa.yml` and your private suite to
   `private/suite.json`. Never copy that suite into a public workflow or a
   builder checkout.
2. Set repository variables `CANDIDATE_REPO` (`owner/name`), `QA_ISO_URL`
   (trusted HTTPS location accessible to the runner) and `QA_ISO_SHA256`
   (approved AMD64 ISO digest). Configure separate secrets `CANDIDATE_READER`
   with source contents read and `STATUS_WRITER` with source commit statuses
   write. Keep both unavailable to builders. Use a dedicated status identity.
3. Dispatch on the QA default branch with the full source commit SHA and
   expected executable SHA-256. This sample fetches a single executable Git
   blob named `candidate` at the root of that exact commit. For a build
   pipeline, replace only the retrieval step with your trusted artifact store,
   retaining the commit-to-digest binding. Never run PR scripts on this runner.
4. The source commit receives `SuperagentOS/independent-qa` as pending, success,
   failure or error. A separate job posts the status. Only QA can access the
   evidence artifact, retained for 14 days. No test logs or QA URLs are posted
   to the source repository. There is no automatic merge or deployment.

Require the check from the specific trusted app where supported. A context
name alone cannot authenticate a writer. If other actors can set that status,
use the protected QA evidence as the authority. A status on one commit
cannot certify a rebuilt binary, a later merge commit or a changed policy.
