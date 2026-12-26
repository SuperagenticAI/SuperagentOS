# SPDX-License-Identifier: Apache-2.0
"""Durability, worker budgets and task-scoped branch checks."""

from pathlib import Path
import os
import json
import subprocess
import sys
import unittest
import time
from unittest.mock import patch

from primitives import Case, CLI


class Recursive(Case):
    def script(self, name, code):
        path = self.path / name
        path.write_text("#!/usr/bin/env python3\nimport json,sys\nfrom pathlib import Path\n"
                        "r=json.load(sys.stdin)\n" + code)
        path.chmod(0o700)
        return path

    def test_rounds_and_retry(self):
        worker = self.script("rounds", """
if r["depth"]:
    if r["goal"]=="second" and not r["retry"]: sys.exit(1)
    Path("only-once").touch(exist_ok=False)
    print(json.dumps({"result":r["goal"]}))
elif r["round"] < 2:
    print(json.dumps({"children":[["first","second"][r["round"]]]}))
else:
    print(json.dumps({"result":" ".join(c["result"] for c in r["children"])}))
""")
        self.invoke("workspace", "create", "rounds-test")
        args = ("task","run","root","--worker", worker,"--retries","1","--workspace","rounds-test")
        done = self.invoke(*args)
        self.assertEqual(done["result"], "first second")
        nodes = self.invoke("task","show",done["run"])["tasks"]
        self.assertEqual(nodes["0"]["children"], ["0.0","0.1"])
        self.assertEqual(nodes["0.1"]["retries"], 1)
        self.assertIn("budget", self.invoke(*args,"--max-tasks","2",code=1)["error"])

    def test_schema_and_artifact_retries(self):
        worker = self.script("repair", """
if r["retry"] == 0:
    print(json.dumps({"wrong":True}))
elif r["retry"] == 1:
    print(json.dumps({"result":"early","artifacts":["missing"]}))
else:
    print(json.dumps({"result":"recovered"}))
""")
        result = self.invoke("task","run","repair","--worker",worker,"--retries","2")
        self.assertEqual(result["result"], "recovered")
        self.assertEqual(self.invoke("task","show",result["run"])["tasks"]["0"]["retries"],2)

    def test_resume(self):
        worker = self.script("worker", """
if r["phase"] == "join":
    print(json.dumps({"result":"".join(c["result"] for c in r["children"])}))
elif r["depth"] == 0:
    print(json.dumps({"children":["one","two"]}))
else:
    path = Path(r["goal"])
    if path.exists() and r["goal"]=="one": sys.exit(5)
    if not path.exists():
        path.touch()
        if r["goal"]=="two": sys.exit(1)
    print(json.dumps({"result":r["goal"]}))
""")
        start = self.invoke("task", "run", "test", "--worker", worker, "--jobs", "1", code=1)
        run = start["run"]
        self.assertEqual(self.invoke("task", "resume", run)["result"], "onetwo")
        self.assertEqual(self.invoke("task", "show", run)["attempt"], 2)
        self.invoke("task", "resume", run, code=2)
        self.assertIn("task.end", self.call("trace", "export", run))

    def test_worker_change(self):
        worker = self.script("x", "sys.exit(1)")
        run = self.invoke("task", "run", "test", "--worker", worker, code=1)["run"]
        worker.write_text("invalid")
        self.assertIn("changed", self.invoke("task", "resume", run, code=2)["error"])

    def test_roles_and_artifacts(self):
        root = self.script("root", """
if r["phase"] == "join":
    assert not Path("blob").exists()
    paths=[Path(c["artifacts"][0]["path"]) for c in r["children"]]
    assert [p.read_bytes()[:1] for p in paths]==[b'a',b'b']
    print(json.dumps({"result":"ok"}))
else:
    print(json.dumps({"children":[{"role":"writer","goal":g} for g in ["a","b"]]}))
""")
        leaf = self.script("child", """
assert r["role"]=="writer" and not Path("blob").exists()
Path("blob").write_text(r["goal"]*100000)
print(json.dumps({"result":"created","artifacts":["blob"]}))
""")
        self.invoke("workspace", "create", "proj")
        result = self.invoke("task", "run", "create", "--worker", root, "--workspace", "proj",
                             "--role", f"writer={leaf}")
        self.assertEqual(result["result"], "ok")
        tree = self.invoke("task", "show", result["run"])["tasks"]
        self.assertNotEqual(tree["0.0"]["workspace"], tree["0.1"]["workspace"])
        self.assertEqual(tree["0.1"]["artifacts"][0]["size"], 100000)

    def test_collect(self):
        worker = self.script("w", """
if r["phase"]=="join":
    assert "error" in r["children"][0]
    print(json.dumps({"result":"collected"}))
elif r["depth"]: sys.exit(3)
else: print(json.dumps({"children":["bad"]}))
""")
        result = self.invoke("task", "run", "job", "--worker", worker, "--failure", "collect")
        self.assertEqual(result["result"], "collected")
        self.assertEqual(result["failed_tasks"], ["0.0"])
        self.assertEqual(self.invoke("task", "show", result["run"])["tasks"]["0.0"]["status"], "failed")

    def test_artifact_sync_failure_never_publishes_completion(self):
        sys.path.insert(0, str(Path("rootfs/usr/local/lib/superagentos").resolve()))
        try:
            import tasks
        finally:
            sys.path.pop(0)
        (self.path / "test").write_bytes(b"data")
        for barrier in ("os.fsync", "flush_directory"):
            with self.subTest(barrier=barrier), patch.object(tasks, "state_dir", return_value=self.state), \
                    patch("tasks." + barrier, side_effect=OSError("failed sync")):
                with self.assertRaisesRegex(OSError, "failed sync"):
                    tasks.collect(["test"], self.path, "run", "0")

    def test_worker_umask_and_linked_cwd(self):
        real, link = self.path / "real", self.path / "work"
        real.mkdir()
        link.symlink_to(real)
        worker = self.script("writer", """
Path("artifact").write_text("saved")
print(json.dumps({"result":"ok","artifacts":["artifact"]}))
""")
        response = subprocess.run([CLI, "task", "run", "build", "--worker", worker],
                                  cwd=link, env=self.env, umask=0o022, capture_output=True, check=True)
        self.assertEqual((real/"artifact").stat().st_mode & 0o777, 0o644)
        saved = Path(json.loads(response.stdout)["artifacts"][0]["path"])
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertEqual(saved.read_text(),"saved")

    def test_signal_interrupt_records_resumable_task(self):
        worker = self.script("terminate", """
import time
if not Path("active").exists():
    Path("active").write_text(r["run"])
    time.sleep(60)
print(json.dumps({"result":"resumed"}))
""")
        with subprocess.Popen([CLI, "task", "run", "test", "--worker", worker], cwd=self.path,
                              env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            for _ in range(100):
                if (self.path / "active").exists():
                    break
                time.sleep(.05)
            proc.terminate()
            stdout, stderr = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 1, stderr)
        self.assertEqual(json.loads(stdout)["status"], "failed")
        run = (self.path / "active").read_text()
        self.assertEqual(self.invoke("task","resume",run)["result"], "resumed")

    def test_reject_external_artifact(self):
        worker = self.script("w", """print(json.dumps({"result":"x","artifacts":["../w"]}))""")
        self.invoke("workspace", "create", "proj")
        self.invoke("task", "run", "test", "--worker", worker, "--workspace", "proj", code=1)


if __name__ == "__main__":
    unittest.main()
