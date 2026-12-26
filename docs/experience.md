# Memory and recursive tasks

The installed guest exposes both features through `saos`. They use Python 3.11+
and its standard library. There is no daemon, bundled model, subscription or
agent client. SSH runs commands as the enrolled operator. All workers on one
guest belong to the same trust domain.

## Try a recursive task

Copy [the example worker](https://github.com/SuperagenticAI/SuperagentOS/blob/2727b272603263f26f2ec12a132f70968fa30d4c/examples/sum-worker.py) to `/work/sum-worker.py`
on the guest, then run the following commands.

```sh
cd /work
chmod +x sum-worker.py
saos task run '1 100' --worker ./sum-worker.py --jobs 2 \
  --max-depth 2 --max-tasks 7 --timeout 300 > receipt.json
jq -e '.status == "completed" and .result == "5050"' receipt.json
saos task show "$(jq -r .run receipt.json)" | jq .
saos task list
```

The example splits an inclusive range in half twice, then joins the four leaf
results. Seven tasks perform ten invocations. The parent gives up its worker
slot while its children run, so the same tree also works with `--jobs 1`.
A normal run prints a single JSON receipt. Exit 1 means the worker tree failed.
A worker completing a task says nothing about independent QA.

### Connect an agent

Supply one default trusted executable and optional named roles. A wrapper can use the request to select
different roles, tools or model providers. The OS starts that executable
directly for each invocation and passes a single JSON object on stdin.

```json
{"run":"…","task":"0","goal":"review the change","phase":"work","depth":0,"max_depth":3}
```

Return a single JSON object on stdout, either a final string result or an
ordered list of child goals. Send logs to stderr. The worker controls the
decomposition. The supervisor only launches executables selected by the
operator, even when a child goal contains shell syntax.

```json
{"children":["check the API contract","review the migration"]}
```

Every child has the same choice, subject to the remaining budget. Once all
children complete, the parent is invoked again with its original request,
`phase` set to `join`, and `children` containing the results in request order.

```json
{"run":"…","task":"0","goal":"review the change","phase":"join","depth":0,"max_depth":3,
 "children":[{"task":"0.0","goal":"check the API contract","result":"compatible"},
             {"task":"0.1","goal":"review the migration","result":"manual rollback required"}]}
```

A join may return another nonempty `children` list. Each join receives all
results in order, including earlier rounds. The initial call has `round` 0,
the first join has 1. IDs stay unique and the total task budget spans rounds.
With `--retries N` (0 to 5, default 0), failed invocations including timeouts and
invalid JSON, malformed replies and failed artifact capture may repeat.
Retries use exponential backoff starting at 100 ms and reuse the working
directory, including edits left by prior attempts. Each node shares its own persisted allowance across
rounds and resumes. The `retry` field counts retries spent. Use idempotent
workers. A collected error remains part of the result history.

A join can return a final result, for example
`{"result":"Check the rollback procedure before release."}`. Each invocation
starts a fresh process. Use files for large artifacts. Keep goals, results and
stderr free of credentials. Treat goals and child results as untrusted data in
the wrapper. Never interpolate them into a shell command.

| Limit | Default | Allowed |
| --- | ---: | --- |
| Depth, root at zero | 3 | 0 to 12 |
| Tasks including root | 16 | 1 to 128 |
| Concurrent invocations | 2 | 1 to 16 |
| Whole run deadline in seconds | 300 | 1 to 86400 |
| Goal length | | 1 to 4096 characters |
| Worker response | | Up to 64 KiB |

By default a failed child, invalid reply, timeout or budget violation fails the run.
The supervisor stops outstanding process groups. These limits regulate ordinary
cooperating workers. A privileged agent could start its own processes or new
runs. Enforce hard spending and isolation limits outside the machine.

## Store a result with its dependencies

```sh
saos memory put last-sum --source sum-worker.py --source receipt.json < receipt.json
saos memory get last-sum | jq -r '.value | fromjson | .result'
saos memory list
saos memory forget last-sum
```

Values are up to 64 KiB of UTF-8, read from stdin. Keys are 1 to 96 ASCII letters,
digits, underscores, periods or hyphens, starting with a letter or digit. A put
atomically replaces the note. An unbound note remains current until replaced
or forgotten. For each `--source`, the OS records an absolute file path and
SHA-256. On read it compares the current bytes against every digest.

| Exit | Meaning of `memory get` |
| --- | --- |
| 0 | Current note, including its value |
| 2 | Missing note or invalid request |
| 3 | Dependency missing, unreadable or changed. Value withheld, changed paths listed |

Restoring the same bytes restores a match. Only explicitly selected file
contents are checked. A public [QA receipt](verification.md) can be cached in
exactly this way, using the tested executable as a source. Compare its digest
with the receipt before caching. Keep QA's authoritative evidence separate.

## Storage and trace access

SQLite notes and task records live under `~/.local/state/superagentos/` on the installed
filesystem, or under `SAOS_STATE_DIR` if set. Files are account-private and
mutable by the operator and root. Memory values and task traces are independent.
See [the CLI guide](primitives.md) for search, expiration, Git and migration.
Forgetting a note leaves task records intact. Old JSON tasks can still be shown.
New runs use SQLite WAL with separate rows per node. Use `saos task show ID`
for the tree and `saos trace export ID` for JSONL lifecycle events without
goals or result payloads. Local traces are mutable. Keep independent evidence
on the controller.

## Roles, branches and resuming

Use `--role reviewer=/absolute/path` to register another executable.
A worker may return a child such as `{"goal":"check totals","role":"reviewer"}`.
An unspecified role inherits its parent's role. The role must be in the
operator-supplied mapping. The role, task ID and current workspace path are
passed to the worker. Add `--call-timeout SECONDS` for an individual invocation
deadline. With `--failure collect`, the parent may inspect child error strings.
The receipt lists failed tasks even if the parent returns a completed result.

`--space NAME` runs the root inside a named project. Every delegation
saves the parent and forks one branch per child. Use `--overlay` for OverlayFS
branches on the installed system, or allow ordinary independent copies.
Branches stay on disk for inspection. Writes are not merged automatically.
Without a named project, invocations share the original working directory.

For large outputs return `{"result":"ready","artifacts":["build/output"]}`.
Paths must resolve to regular files in the node's directory tree. Each node
can return up to eight files of up to 64 MiB each. The supervisor keeps a
copy and supplies a path, size and digest to the parent. It flushes each
artifact and its directory entries before committing a completed node to
SQLite. If the flush fails the node cannot report success. A crash before
the database commit can leave an unreferenced copy. This guarantee covers
declared artifact copies only. Workers remain responsible for persistence
of arbitrary workspace edits and for safely retrying external operations.

Read only the relevant slice with `saos context read FILE --offset 1048576 --limit 4096`.
Add `--base64` for binary data. Workers can combine slices with ordinary
Python code and further subcalls. The machine runs no model loop.

After a failed run or reboot, explicitly invoke `saos task resume ID`.
A nonblocking lock excludes concurrent supervisors. Completed nodes are
reused and unfinished calls can run again. Worker and saved artifact hashes
are checked. The operator must preserve the paths, workspace root and state
directory. A changed external dependency, configuration file or interpreter
can still alter behavior. A retry receives a fresh deadline, optionally set
with `--timeout`. Use idempotent workers. Stop leftover processes before
resuming after a forced supervisor exit. The OS cannot roll back external
side effects or promise exactly-once calls.
