# Headless interfaces

The CLI is the primary contract. These optional entry points start only when
the operator requests them. Either transport can execute commands as the
agent, including passwordless sudo. Give access only to the trusted operator.
Never expose the socket or bridge it to a public network.

## MCP over stdio

Start `saos mcp serve` as the stdio command in an external MCP client. From
the Linux host, the command can also be `./saos-vm ssh NAME saos mcp serve`.
The server handles newline-delimited JSON-RPC initialize, ping, tools/list
and tools/call. It accepts up to 128 KiB per line and returns one text block
containing a JSON envelope with the command status and result.

| Tool | Required | Optional |
| --- | --- | --- |
| `saos_exec` | `argv` string array | `space`, `inline`, `timeout`, `track` |
| `saos_output` | `run` | `stream`, `offset`, `limit` |
| `saos_context` | `path` | `offset`, `limit` |
| `saos_search` | `query` | `tag`, `space` |

```sh
saos-probe mcp -- saos mcp serve
```

Use `space` to run in a named Agent Space or search its notes. Omitting
the selector searches unscoped notes. The legacy `workspace` spelling
also works on all three transports. Supply only one selector per call.

The external harness selects one of the tools. A shell snippet only runs if
the caller explicitly invokes a shell. No network daemon starts at boot.

## HTTP and A2A over a private Unix socket

```sh
mkdir -p -m 700 "$HOME/.saos"
saos api serve --socket "$HOME/.saos/api.sock"
```

Run these commands in a second SSH session. The socket's parent must be
private. The URL supplies the HTTP request path. No TCP listener is involved.

```sh
sock="$HOME/.saos/api.sock"
curl --unix-socket "$sock" http://localhost/v1/tools
curl --unix-socket "$sock" -H 'Content-Type: application/json' \
  -d '{"argv":["python3","-c","print(6*7)"]}' http://localhost/v1/exec
curl --unix-socket "$sock" http://localhost/.well-known/agent-card.json
curl --unix-socket "$sock" -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"message/send","params":{"message":{"kind":"message","messageId":"demo","role":"user","parts":[{"kind":"data","data":{"operation":"exec","arguments":{"argv":["uname","-m"]}}}]}}}' \
  http://localhost/a2a
```

HTTP POST accepts `/v1/exec`, `/v1/output`, `/v1/context` and `/v1/search`
using the same arguments as MCP. The synchronous A2A 0.3 subset exposes
discovery and `message/send` with one typed data part. It returns an agent
message with the result. It requires a client supporting Unix sockets.
There is no text-to-command translation, remote federation, task streaming,
push notification or full protocol conformance claim. Requests are serialized.
Use separate processes for independent clients.
