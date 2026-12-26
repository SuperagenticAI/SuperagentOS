# Optional host credential broker

Use this when a provider accepts authenticated JSON POST requests and the
operator wants to keep its bearer token on a trusted host. The machine can
spend the granted allowance and transmit data through each permitted route.
Only authorize a service and account you trust with the submitted data.
Use separate credentials with narrow scopes and provider-side spending limits.

On the Linux host, create a new VM with restricted QEMU networking. The
network choice persists for that instance. A normal instance uses user-mode
networking and cannot start this broker.

```sh
./saos-vm up constrained --network restricted
cat > routes.json <<'POLICY'
{"inference":{"url":"https://provider.example/v1/responses","credential":"PROVIDER_TOKEN","requests":20}}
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
Restarting creates a new allowance. Old socket names can be removed after
disconnect. Keep the audit file on private, trusted storage. Each record
contains a session, approved route, timestamp and outcome. Neither the
token nor the payload is recorded.

The serialized broker accepts JSON objects up to 1 MiB. It fixes the method,
URL and outgoing headers, verifies TLS, refuses redirects and withholds
oversize, unsuccessful and literal token-echo responses. A request consumes
one allowance before the network call, even on upstream failure. Responses
are buffered up to 4 MiB. This interface supports neither streaming nor
subscription credential extraction. A malicious upstream could encode and
return a secret. The request cap is not a financial guarantee.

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
