# SPDX-License-Identifier: Apache-2.0
"""Exercise installed command semantics without an agent, network or credentials."""

import concurrent.futures
import json
import os
import subprocess
import tempfile
import unittest
import time
from pathlib import Path

CLI = Path("rootfs/usr/local/bin/saos").resolve()
SUM = Path("examples/sum-worker.py").resolve()


class Experience(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, SAOS_STATE_DIR=str(self.root / "state"))

    def cli(self, *args, value="", code=0):
        proc = subprocess.run([CLI, *args], cwd=self.root, env=self.env,
                              input=value, capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, code, (proc.stdout[:500], proc.stderr[:500]))
        return json.loads(proc.stdout)

    def worker(self, body):
        script = self.root / "worker"
        script.write_text("#!/usr/bin/env python3\nimport sys, json, time\n" + body)
        script.chmod(0o700)
        return script

    def test_invalidation(self):
        src = self.root / "build"
        src.write_text("version one")
        self.cli("memory", "put", "release", "--source", "build", value="note")
        self.assertEqual(self.cli("memory", "get", "release")["value"], "note")
        src.write_text("version two")
        stale = self.cli("memory", "get", "release", code=3)
        self.assertNotIn("value", stale)
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["changed"], [str(src)])
        src.unlink()
        self.assertTrue(self.cli("memory", "list")[0]["stale"])
        self.cli("memory", "put", "release", value="new")
        self.assertEqual(self.cli("memory", "get", "release")["value"], "new")
        self.cli("memory", "forget", "release")
        self.assertEqual(self.cli("memory", "list"), [])
        self.cli("memory", "get", "release", code=2)

    def test_memory_inputs(self):
        for key in ("../escape", "", "."):
            self.cli("memory", "put", key, code=2)
        self.cli("memory", "put", "key", value="x" * 65537, code=2)
        self.cli("memory", "put", "key", "--source", "missing", code=2)
        self.assertEqual(self.cli("memory", "list"), [])

    def test_atomic_replacement(self):
        values = [str(i) * 4000 for i in range(6)]
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda v: self.cli("memory", "put", "shared", value=v), values))
        self.assertIn(self.cli("memory", "get", "shared")["value"], values)

    def test_recursion(self):
        for jobs in ("1", "3"):
            result = self.cli("task", "run", "1 100", "--worker", SUM, "--jobs", jobs)
            self.assertEqual(result["result"], "5050")
            trace = self.cli("task", "show", result["run"])
            self.assertEqual(len(trace["tasks"]), 15)
            self.assertEqual(trace["tasks"]["0"]["children"], ["0.0", "0.1"])
            self.assertTrue(all(n["status"] == "completed" for n in trace["tasks"].values()))
        self.assertEqual(len(self.cli("task", "list")), 2)
        self.cli("task", "show", "../outside", code=2)

    def test_budget(self):
        worker = self.worker('print(json.dumps({"children": ["again", "again"]}))')
        for flags in (("--max-depth", "0"), ("--max-tasks", "2"), ("--max-tasks", "4")):
            out = self.cli("task", "run", "expand", "--worker", worker, *flags, code=1)
            self.assertIn("budget", out["error"])
            trace = self.cli("task", "show", out["run"])
            self.assertLessEqual(len(trace["tasks"]), trace["limits"]["tasks"])
            self.assertEqual(trace["status"], "failed")

    def test_worker_failure(self):
        for body in ('print("bad")', 'sys.exit(9)', 'print("a"*200000)',
                     'print(json.dumps({"children": []}))',
                     'print(json.dumps({"result": "ok", "children": ["bad"]}))',
                     'time.sleep(10)'):
            result = self.cli("task", "run", "x", "--worker", self.worker(body),
                              "--timeout", "1", code=1)
            self.assertEqual(result["status"], "failed")
            self.assertNotIn("result", result)

    def test_timeout_with_inherited_writer(self):
        worker = self.worker("""import subprocess
subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(4)'],
                 start_new_session=True, stderr=subprocess.DEVNULL)
print(json.dumps({"result":"done"}))
""")
        start = time.monotonic()
        result = self.cli("task", "run", "x", "--worker", worker, "--timeout", "1", code=1)
        self.assertEqual(result["error"], "deadline exceeded")
        self.assertLess(time.monotonic() - start, 3)

    def test_large_join_input(self):
        worker = self.worker("""r=json.load(sys.stdin)
if r["phase"] == "join":
    print(json.dumps({"result":str(sum(len(c["result"]) for c in r["children"]))}))
elif r["depth"] == 0:
    print(json.dumps({"children":["a","b"]}))
else:
    print(json.dumps({"result":"x"*40960}))
""")
        self.assertEqual(self.cli("task", "run", "x", "--worker", worker)["result"], "81920")

    def test_descendant_failure(self):
        worker = self.worker('''r = json.load(sys.stdin)
if r["depth"] == 0:
    print(json.dumps({"children": ["err", "sleep"]}))
elif r["goal"] == "err":
    time.sleep(.1)
    sys.exit(1)
else:
    time.sleep(30)
''')
        result = self.cli("task", "run", "root", "--worker", worker, code=1)
        trace = self.cli("task", "show", result["run"])
        self.assertEqual(trace["tasks"]["0"]["status"], "incomplete")


if __name__ == "__main__":
    unittest.main()
