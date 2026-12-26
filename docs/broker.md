# Optional host credential broker

Use this when a provider accepts authenticated HTTPS requests and the
operator wants to keep its credentials on a trusted host. The machine can
spend the granted allowance and transmit data through each permitted route.
Only authorize a service and account you trust with the submitted data.
Use separate credentials with narrow scopes and provider-side spending limits.

On the Linux host, create a new VM with restricted QEMU networking. The
network choice persists for that instance. A normal instance uses user-mode
networking and cannot start this broker.

```sh
./saos-vm up constrained --network restricted
cat > routes.json <<'POLICY'
{"inference":{"url":"https://provider.example/v1/responses","credential":"PROVIDER_TOKEN","requests":20,
  "per_minute":5,"fields":["input"],
  "pin":{"model":"replace-with-approved-model","max_output_tokens":512},
  "token_budget":10240,"units_per_request":2,"budget_units":40}}
POLICY
vm_dir=${SAOS_VM_HOME:-$HOME/.local/state/superagentos/vms}/constrained
python3 -I broker.py --instance "$vm_dir" --policy routes.json --audit broker.jsonl
```

Replace the reserved example URL with the exact approved endpoint. Supply
`PROVIDER_TOKEN` through the broker process's environment only, using your
host secret manager. The controller reads the host policy once at startup.
It prints a random socket path inside the guest. Leave it running. In a second
host shell, replace the example path with that value.

```sh
printf '%s' '{"input":"sum 2 and 3"}' | \
  ./saos-vm ssh constrained saos request inference --socket /home/agent/saos-EXAMPLE.sock
```

The default transport is an SSH-forwarded Unix socket. The server forbids
remote TCP listeners. Stop the foreground broker to revoke that session.
Old socket names can be removed after
disconnect. Keep the audit file on private, trusted storage. Each record
contains a session, approved route, timestamp and outcome. Neither the
token nor the payload is recorded.

The audit path selects a persistent SQLite ledger alongside it (for example,
`broker.jsonl.sqlite3`). Keep the ledger intact across restarts and audit log
rotation. Replacing it, changing the audit path or renaming a route starts
a new allowance. Processes sharing this path and route share the same limits.

* `requests` caps total forwarded calls. `per_minute` caps calls in a rolling
  60-second window and defaults to 60. The broker reserves each call in a
  transaction before contacting the provider, including calls that later fail.
* `fields` allows only the named top-level client fields. Omitting it permits
  arbitrary unpinned fields. `pin` injects operator-supplied fields. Clients
  cannot set them. The broker rejects duplicate keys and non-finite numbers,
  then serializes a sorted JSON object up to 1 MiB. Validate nested values
  at the provider and use a narrow field list for sensitive operations.
* `token_budget` requires scoped fields and one pinned output limit
  (`max_tokens`, `max_completion_tokens` or `max_output_tokens`). Each call
  reserves that entire amount. `units_per_request` and `budget_units` apply a
  fixed operator-defined cost per call. Neither measures provider billing or
  input tokens. Enforce actual financial limits with the provider.
* The operator fixes the upstream `method` (POST by default, PUT or GET)
  and `auth` (`bearer` by default or `x-api-key`). For GET, submit `{}` in
  the normal guest request. The broker sends no body upstream.

The broker verifies TLS, refuses redirects and withholds oversized,
unsuccessful and literal token-echo responses. Responses are buffered up to
4 MiB. Subscription credential extraction is unsupported.
A malicious upstream could encode and return a secret.

The CI test uses a private test CA and synthetic TLS provider, verifies that
direct guest access to it fails, and checks header injection from the host.
QEMU restricted networking is a useful default for this mode. Enforce any
mandatory security policy at a separately controlled host or network boundary.
There is no claim of complete isolation from a hostile administrator.

An experimental Linux VSOCK transport requires a working host
`/dev/vhost-vsock`, a unique, trusted guest CID set with
`saos-vm up NAME --network restricted --vsock-cid CID` and a dedicated
host. Add `--vsock-port PORT` to the broker and use it in place of
`--socket PATH` on the guest. The broker checks the peer CID. Stop it
before recycling that CID. This hardware-dependent mode is outside the
hosted runner coverage. The Unix socket path is the tested default.


## Stream server-sent events

Enable `"stream":true` on an approved POST route. Keep `stream` out of
`fields` and `pin`. The guest chooses streaming with a flag. The broker sets
the upstream JSON flag and Accept header and reserves the full allowance
before connecting. For providers requiring a version header, use
`"auth":"x-api-key","anthropic_version":"2023-06-01"`. A provider still needs
a compatible JSON request and response format.

```sh
printf '%s' '{"input":"sum 2 and 3"}' | saos request inference --stream --socket "$SOCKET"
```

The CLI flushes UTF-8 SSE frames as they arrive. Each event must finish
with a blank line (LF or CRLF), with up to 64 KiB per event and 4 MiB total.
The single broker serves one request at a time with a 40-second request deadline.
For approved streams the provider phase gets a separate `stream_timeout`
in seconds (1 to 900, default 300). A long stream can delay other requests.
The broker checks literal credentials across concatenated SSE data lines.
It cannot recall earlier fragments or detect arbitrary encoding.
A rejected or interrupted stream exits nonzero and may already have emitted
partial output. Discard it on error. Check for the provider's final event
before accepting a result. The broker only checks transport framing.
