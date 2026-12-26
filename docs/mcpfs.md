# External MCP tools as commands

The optional MCP filesystem maps remote tools and resources into `/mcp`. This
Python implementation draws on
[OpenAI mcpfs](https://github.com/openai/mcpfs). It shares the per-server
directory convention. It uses a read-only tmpfs snapshot and live broker
calls. It has no dependency on Rust, FUSE or a shared-memory QEMU backend.
`saos mcp serve` goes the other direction and exposes local machine operations
to trusted clients.

## Try it in a restricted VM

Use a Linux host and the matching launcher, broker, mcp_proxy.py and guest
image. For this example use the source checkout. The public fixture provides
a deterministic tool, a resource and a skill without a model or real token.
From the checkout, with the matching image in out, run

```sh
tools/saos-vm up demo --network restricted
umask 077
mkdir -p out/demo
python3 - <<'PY' > out/demo/policy.json
import json, sys
from pathlib import Path
print(json.dumps({"billing":{
    "command":[sys.executable, str(Path("tests/mcp-fixture.py").resolve())],
    "env":["FIXTURE_SECRET"], "tools":{"double":"read","remove":"write"},
    "resources":{"docs/example":"docs://example"},
    "skills":{"billing/SKILL.md":"skill://billing/SKILL.md"},
    "requests":100,"per_minute":30,"timeout":20}}))
PY
vm_dir=${SAOS_VM_HOME:-$HOME/.local/state/superagentos/vms}/demo
FIXTURE_SECRET=example-only python3 -I tools/broker.py --mcp \
  --instance "$vm_dir" --policy out/demo/policy.json --audit out/demo/audit.jsonl
```

Keep the broker running. Copy the printed socket path. In a second host
terminal run `tools/saos-vm ssh demo`. Inside the guest substitute the path below.

```sh
sudo -n saos mcpfs mount billing --socket /home/agent/saos-EXAMPLE.sock
ls /mcp/billing/tools
/mcp/billing/tools/double --help
/mcp/billing/tools/double --n 21 --label 001
printf '%s' '{"n":7,"label":"example"}' | /mcp/billing/tools/double
cat /mcp/billing/resources/docs/example
cat /mcp/billing/skills/billing/SKILL.md
saos mcpfs read billing resources docs/example
sudo -n saos mcpfs unmount
```

The first invocation returns `{"answer":42,"label":"001"}` with equivalent
JSON key ordering. Use a JSON object for nested or ambiguous inputs.
`--help` reads a cached schema. Tool errors return nonzero. Plain text
is written verbatim. Use `--pretty` for indented structured results.

## Host policy

Each top-level name selects one trusted MCP server. Use an absolute stdio
command array. Use `env` only for secret credential names. The proxy snapshots
their values at startup and blocks replies containing those values, including
JSON-escaped forms. Restart the proxy after rotating credentials. Omit ordinary
settings like `HOME` and `TZ` from `env`. Alternatively
replace `command` and `env` with `"url":"https://provider.example/mcp"` and
optionally `"credential":"MCP_TOKEN"` for host-provided bearer authentication.
Only approved names and resource URI mappings are usable. Write tools also
require `"write":true` on the server. The operator classifies tools and must
trust their actual effects. There is no argument-level policy or OAuth flow.

Each catalog, file fetch or tool call starts a fresh MCP session, reserves one
request against the server in the persistent [broker ledger](broker.md), and
uses the configured timeout (1 to 300 seconds, default 30). The service serializes
operations. No automatic retries occur. A timeout may follow a remote side
effect. Audits record server, operation and outcome without arguments or
results. Use trusted servers and narrow credentials. Literal secret checks
cannot prevent malicious encoding or sensitive output. Every privileged
guest process can use every grant on its broker. Separate trust domains
need separate machines and policies.

Pass several server names to mount them together. Each server exposes
`tools`, `resources` and `skills`. Map each file to one concrete MCP
resource URI. Supply skill files explicitly. The snapshot limit is 16 MiB,
with at most 4 MiB per encoded reply and 1 MiB per request. Use `--lazy`
to omit file copies and fetch individual authorized files with `mcpfs read`.
There is no automatic refresh, merged catalog, arbitrary URI access or
transparent large-file streaming. Remount to refresh schemas and contents.
Stopping the proxy ends live access. Unmount to remove cached files. Data
already copied cannot be recalled.

The default transport is SSH Unix socket forwarding. Experimental VSOCK
works with the same CID restrictions as the inference broker. For a separate
bare-metal machine, use `--listen /private/dir/mcp.sock` instead of
`--instance` on a trusted host (directory mode 0700) and explicitly forward
that socket using authenticated SSH. Never expose this unauthenticated
socket to untrusted clients. VSOCK and bare-metal forwarding are untested.
