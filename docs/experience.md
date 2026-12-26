# Memory and recursive tasks

The installed guest exposes both features through `saos`. They use Python 3.11+
and its standard library. There is no daemon, bundled model, subscription or
agent client. SSH runs commands as the enrolled operator. All workers on one
guest belong to the same trust domain.

## Try a recursive task

Copy [the example worker](../examples/sum-worker.py) to `/work/sum-worker.py`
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

Supply one trusted executable path. A wrapper can use the request to select
different roles, tools or model providers. The OS starts that executable
directly for each invocation and passes a single JSON object on stdin.

```json
{"run":"…","task":"0","goal":"review the change","phase":"work","depth":0,"max_depth":3}
```

Return a single JSON object on stdout, either a final string result or an
ordered list of child goals. Send logs to stderr. The worker controls the
decomposition. The supervisor only launches the executable selected by the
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

A join must return a final result, for example
`{"result":"Check the rollback procedure before release."}`. Each invocation
starts a fresh process. Use files for large artifacts. Keep goals, results and
stderr free of credentials. Treat goals and child results as untrusted data in
the wrapper. Never interpolate them into a shell command.

| Limit | Default | Allowed |
| --- | ---: | --- |
| Depth, root at zero | 3 | 0–12 |
| Tasks including root | 16 | 1–128 |
| Concurrent invocations | 2 | 1–16 |
| Whole run deadline in seconds | 300 | 1–86400 |
| Goal length | | 1–4096 characters |
| Worker response | | Up to 64 KiB |

A failed child, invalid reply, timeout or budget violation fails the whole run.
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

Values are up to 64 KiB of UTF-8, read from stdin. Keys are 1–96 ASCII letters,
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
Forgetting a note leaves task records intact. Export a trace with
`saos task show RUN_ID > trace.json`. Remove a finished task's JSON file to
delete its local trace. The trace retains the tree, status, goals, limits,
results and timestamps. It does not record shell sessions or model reasoning.
Hard shutdown can leave an unfinished record marked running. This alpha retains
snapshots across reboot and does not automatically resume interrupted work.
