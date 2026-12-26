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
reviewed, pinned copies of it, `project.py`, `service.py`, `evidence.py`, [tools/vm.py](../tools/vm.py) and
[tools/seed.py](../tools/seed.py) from the
same trusted revision. No QA controller or acceptance suite is installed in
the guest. A source PR can change public tests in this repository. Those
tests only exercise the infrastructure. The private suite has an independent
owner, review process and release cadence.

The default candidate is one executable file (native binary or script with a shebang),
up to 32 MiB, that reads stdin and writes stdout. There is no dependency
installation, archive extraction or execution of candidate code on the
controller. The CLI adapter is described first. The service adapter is below.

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
errors. Output above 64 KiB fails the case. The controller stops the
transient unit after each case and verifies it is gone before the next.
An uncertain cleanup or lost SSH connection makes the run inconclusive.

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
   `qa.py`, `evidence.py`, `service.py`, `vm.py` and `seed.py` under `tools/`, the template to
   `.github/workflows/private-qa.yml` and your private suite to
   `private/suite.json`. Never copy that suite into a public workflow or a
   builder checkout.
2. Set repository variables `CANDIDATE_REPO` (`owner/name`), `QA_ISO_URL`
   (trusted HTTPS location accessible to the runner) and `QA_ISO_SHA256`
   (approved AMD64 ISO digest). Configure separate secrets `CANDIDATE_READER`
   with source contents read and `STATUS_WRITER` with source commit statuses
   write. Store a dedicated private key as `QA_SIGNING_KEY` and pin its
   Ed25519 public key at `private/controller.pub`. Keep all secrets unavailable to builders. Use a dedicated status identity.
3. Dispatch on the QA default branch with the full source commit SHA and
   expected executable SHA-256. This sample fetches a single executable Git
   blob named `candidate` at the root of that exact commit by default.
   Set the private QA repository variable `CANDIDATE_FORMAT` to `project`
   to fetch a regular `candidate.zip` blob instead (up to 100 MiB).
   For a build
   pipeline, replace only the retrieval step with your trusted artifact store,
   retaining the commit-to-digest binding. Never run PR scripts on this runner.
4. The source commit receives `SuperagentOS/independent-qa` as pending, success,
   failure or error. A separate job posts the status. Only QA can access the
   evidence artifact, retained for 14 days. No test logs or QA URLs are posted
   to the source repository. There is no automatic merge or deployment.

The template serializes dispatches per commit and counts pending status
records across runners. It allows three reservations per SHA and rejects
job reruns. Use a fresh dispatch to retry. Protect the status history and
writer identity. Enforcing a single allowance across multiple commits
requires a persistent, trusted counter keyed by change.

Require the check from the specific trusted app where supported. A context
name alone cannot authenticate a writer. If other actors can set that status,
use the protected QA evidence as the authority. A status on one commit
cannot certify a rebuilt binary, a later merge commit or a changed policy.

## Build and execute on separate machines

The optional `tools/build-candidate.py` accepts a complete, offline Git bundle
with the requested commit reachable from a branch. On a disposable restricted
guest it checks out that commit, runs `make candidate` and returns one file.
In executable mode the bundle and executable are limited to 32 MiB each. The make target must
produce a self-contained executable named `candidate` in at most five
minutes. Supply the approved disk and bundle digests independently.

```sh
python3 -I tools/build-candidate.py --arch amd64 \
  --image "$DISK" --image-sha256 "$IMAGE_SHA" \
  --bundle input.bundle --sha256 "$BUNDLE_SHA" --revision "$COMMIT" \
  --output submitted-program
```

Treat the resulting file as untrusted. The builder has no private QA data
and can choose its output. An authoritative source-to-binary binding requires
a trusted build pipeline. Preserve the returned artifact digest and transfer
only the candidate bytes and their provenance to QA. Do not run those bytes
on the controller.

## Multi-file applications

Pass `--format project` to the builder, controller and release verifier.
This is an offline deployment tree, with a fixed executable entry point and
any supporting code, data and vendored dependencies. The guest still needs
the appropriate CPU architecture, interpreters and system libraries.

For example, a repository with `main.py` (an executable Python script
with a shebang) and `pricing.py` can define this Makefile target.

```make
.PHONY: candidate
candidate:
	mkdir -p dist
	install -m 755 main.py dist/candidate
	install -m 644 pricing.py dist/pricing.py
```

On a trusted host, pass a pinned offline bundle to the disposable builder.
Use an independent QA environment to receive the resulting ZIP and check
its approved digest. Keep the expected digest and revision under operator
control throughout.

```sh
python3 -I tools/build-candidate.py --arch amd64 --format project \
  --image "$DISK" --image-sha256 "$IMAGE_SHA" --revision "$COMMIT" \
  --bundle input.bundle --sha256 "$BUNDLE_SHA" --output candidate.zip
```

Alternatively, inside an existing builder run
`python3 -I tools/project.py pack dist > candidate.zip`. Transfer the
complete ZIP as opaque bytes. Preserve the matching trusted `project.py`
beside the QA scripts. In the independent environment run the following
with a private CLI or HTTP suite.

```sh
python3 -I tools/qa.py --arch amd64 --format project \
  --image "$DISK" --image-sha256 "$IMAGE_SHA" --revision "$COMMIT" \
  --artifact candidate.zip --sha256 "$ARTIFACT_SHA" --suite private/suite.json \
  --sign-key "$QA_KEY" --evidence private/evidence > receipt.json &&
id=$(jq -er .id receipt.json) &&
python3 -I tools/evidence.py "private/evidence/$id.intoto.json" --format project \
  --public-key private/controller.pub --receipt "$id" --revision "$COMMIT" \
  --sha256 "$ARTIFACT_SHA" --image-sha256 "$IMAGE_SHA" --suite-sha256 "$SUITE_SHA"
```

The controller hashes the original bytes. Only the execution VM unpacks
them. The unpacker accepts up to 8,192 regular files totaling 128 MiB in
an uncompressed ZIP. The project bundle and ZIP transfer caps are 144 MiB
each. Links, duplicate names, traversal, encrypted and compressed entries
are rejected. Empty directories are omitted. Resolve resources relative
to the executable in `/opt/saos-app/tree`. For HTTP services keep mutable
data in the working directory so it survives a service restart.
A package or delivery error blocks verification as inconclusive. Signed
evidence binds both the format and the digest. Old statements default to
the executable format.

## HTTP, crash and reboot checks

Use the same controller with `--image TEMPLATE.qcow2 --image-sha256 HEX`.
The HTTP adapter boots a fresh disposable overlay and starts the candidate
under a dynamic user in `/var/lib/saos-candidate`. Listen on
`127.0.0.1:8080` inside the guest. Use the working directory for durable
state. QEMU networking is restricted. The controller makes each HTTP request
over a private SSH forward. A single submission intentionally shares state
across requests. The VM and its disk are destroyed afterward.

```json
{"adapter":"http","checks":[
  {"method":"POST","path":"/value","body":{"cents":1700},"status":201,"text":"saved"},
  {"action":"crash"},
  {"path":"/value","status":200,"json":{"cents":1700},"max_ms":5000},
  {"action":"reboot"},
  {"path":"/value","status":200,"json":{"cents":1700}}
]}
```

The controller compares exact text or JSON and stops at the first failed
case. It rejects duplicate JSON fields and truncated or ambiguous responses.
`max_ms` is a positive integer. It bounds the complete HTTP exchange up to
30 seconds. An idle socket can time out sooner. The controller also bounds
forwarding startup and refuses incomplete runs. A crash requires a replacement
process. A reboot requires a different Linux boot ID, the original SSH host
key and a successful service start. Include a subsequent request to establish
what survived. Test with `make service-smoke`.

A broken HTTP connection, missing candidate process or failure to start
after reboot fails the check. Loss of the controller's SSH transport makes
the run inconclusive. The guest checks TCP readiness and gives each service
invocation private temporary shared memory.

For static pages, use a `dom` expectation such as
`{"selector":"main h1","text":"Invoice"}` in place of `json`. A Python
parser compares the exact descendant text of a single matching element.
It accepts up to eight space-separated tags, IDs or classes as a descendant
selector. Use balanced UTF-8 HTML up to 64 KiB and 128 levels deep. Script,
style and template content is skipped. The controller never launches a
browser, executes JavaScript or fetches resources. This check cannot
establish rendered appearance or interactive behavior.

## Signed evidence and repeat attempts

The QA owner provisions an Ed25519 signing key on the controller and distributes
its public key independently. Use a dedicated key distinct from SSH login keys.
The optional topic is assigned by the controller. Set the same topic for all
revisions of a protected change. Its SQLite counter is local to the evidence
directory, which must persist across attempts. Fresh CI runners need a trusted
external retry policy or persistent storage. Attempts including infrastructure
failures count once the budget is reserved. A budget error is inconclusive.

```sh
python3 -I tools/qa.py --arch amd64 --suite private/suite.json \
  --artifact submitted-program --sha256 "$ARTIFACT_SHA" \
  --image "$DISK" --image-sha256 "$IMAGE_SHA" --revision "$COMMIT" \
  --topic "$CHANGE" --attempts 3 --sign-key "$QA_KEY" \
  --evidence private/evidence > receipt.json
id=$(jq -er .id receipt.json)
python3 -I tools/evidence.py "private/evidence/$id.intoto.json" \
  --public-key private/controller.pub --max-age 900 --receipt "$id" --revision "$COMMIT" \
  --sha256 "$ARTIFACT_SHA" --suite-sha256 "$SUITE_SHA" --image-sha256 "$IMAGE_SHA"
```

Use trusted expected hashes at the release gate. Require both commands to
succeed and match the fresh receipt. The verifier requires `--receipt` and
the signed count of expected checks. It rejects duplicate keys and unknown
schemas. Set `--max-age` in seconds to limit time since completion (shown
above with a 15-minute window). Results must cover every check in order.
Use the matching verifier from the original commit for older demonstration
statements without that count. Completed checks produce an in-toto
Statement v1 with a SuperagentOS predicate. A detached OpenSSH signature
covers the exact statement bytes under the `superagentos.qa.v1` namespace.
This is a signed statement with a custom predicate, without a DSSE envelope.
The private statement contains case metadata and hashes. Do not publish it
or let a builder choose the signing key, trust root, suite or allowed image.
A signature attests to a controller's record. It cannot establish test
coverage beyond the assertions that controller performed.
