# Six-task invoicing example

The demo tests one complete workflow with deterministic external code.
It does not call a paid model. The example worker composes a fixed service
from Python fragments under roles it selects itself. An operator can replace
that executable with a model-backed harness using the same task contract.
The worker, its application and the QA suite stay out of both OS images.

## Builder

Start a fresh Linux VM from the checked archive. Run these commands in a
source checkout with the matching QCOW2 and manifest in `out/`.

```sh
tools/saos-vm up builder --network restricted
tar -C examples -cf - invoice-worker.py invoice-build.sh | \
  tools/saos-vm ssh builder bash -c \
  'mkdir -p /work/demo && cd /work/demo && tar xf - && bash invoice-build.sh' > out/build.json
tools/saos-vm ssh builder cat /work/invoice-demo/candidate > out/invoice.py
tools/saos-vm ssh builder saos trace export "$(jq -r .run out/build.json)" > out/build.jsonl
tools/saos-vm down builder
test "$(sha256sum out/invoice.py | cut -d' ' -f1)" = "$(jq -r .artifacts[0].sha256 out/build.json)"
```

The root asks for ledger, view and HTTP components. The ledger delegates to
two more roles for integer-cent validation and SQLite storage. Separate
OverlayFS branches allow the roles to write the same filename independently.
The parent receives artifact paths, validates Python syntax and returns one
assembled executable. The digest above checks transfer. A builder can still
lie about correctness.

## Independent QA

For a public rehearsal, use `INVOICE_CANDIDATE=out/invoice.py make service-smoke`.
The controller boots another restricted VM, delivers only the application and
sends HTTP requests. Eight checks cover a missing invoice, invalid input,
integer totals, duplicate IDs, process failure, HTML escaping, reboot and
durable retrieval. See [verification](verification.md) for the private flow.

CI packages the verified candidate, public example suite, one-use controller
public key, image digest, signed statement and minimal public receipt in
`invoice-example-ARCH`. After downloading and unzipping the example,
use the pinned source checkout to verify the demonstration. Set `COMMIT`
to the full SHA shown by the Actions run. CI binds the signed example to it.

```sh
python3 -I /path/to/SuperagentOS/tools/evidence.py ./*.intoto.json \
  --public-key controller.pub --revision "$COMMIT" --receipt "$(jq -r .id public)" \
  --sha256 "$(sha256sum invoice.py | cut -d' ' -f1)" \
  --suite-sha256 "$(sha256sum suite.json | cut -d' ' -f1)" \
  --image-sha256 "$(cut -d' ' -f1 image.sha256)"
```

The public key travels with the demo. This checks internal consistency only.
Use a separately pinned controller key, suite hash and image digest in a
production release gate. This example omits authentication, tax compliance,
currency conversion and deployment. Use synthetic inputs only.

## AXBench

Run `python3 bench/axbench.py --repeat 3` inside the guest. The same Python
command changes a file and generates a long log with one diagnostic. Each
mode must find that diagnostic and restore the original bytes. Plain mode
retains the full log. Filtered mode selects only the relevant line. The OS
mode returns a bounded receipt and queries the saved output. Each records
payload bytes and elapsed time. CI publishes a single sample of each mode in
`*.axbench.json`. A direct filter can win this small comparison. Execution and
tracking overhead matter as well as bytes.

For an external comparison run `--mode plain` and `--mode filtered` on stock
Debian with matching resources. Run `--mode saos` on SuperagentOS. Add
`--driver /absolute/path` to supply a trusted model harness. Its input is a
JSON object with `task` and `context`. Its JSON response contains `answer`,
`model`, `input_tokens` and `output_tokens`. Keep harness and model versions
identical. Include failed attempts when computing total tokens divided by
solved examples. No tokens are estimated from byte counts. The default probe
does not measure model accuracy, provider usage or comparative platform speed.
