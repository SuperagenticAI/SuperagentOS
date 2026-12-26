# SPDX-License-Identifier: Apache-2.0
"""Run against a checkout or the installed saos command."""

import contextlib
import json
import os
import sqlite3
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

CLI = os.getenv("SAOS_CLI") or Path("rootfs/usr/local/bin/saos").resolve()


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.state = self.path / "state"
        self.env = dict(os.environ, SAOS_STATE_DIR=str(self.state), SAOS_WORK_ROOT=tmp.name)

    def call(self, *args, data="", code=0):
        proc = subprocess.run([CLI, *args], cwd=self.path, env=self.env, input=data,
                              text=True, capture_output=True, timeout=90)
        self.assertEqual(proc.returncode, code, (proc.stdout[:300], proc.stderr[:300]))
        return proc.stdout

    def invoke(self, *args, **kwargs):
        return json.loads(self.call(*args, **kwargs))


class Primitives(Case):
    def test_capture(self):
        cmd = self.invoke("exec", "--inline", "4", "--track", "--", "bash", "-c",
                          "printf 'first\nsecond\nthird\n'; echo es >&2; touch file; exit 7", code=7)
        self.assertEqual(cmd["stdout"], "firs")
        self.assertEqual(cmd["stderr"], "es\n")
        self.assertEqual(cmd["files_changed"]["added"], ["file"])
        self.assertGreater(cmd["peak_rss_kib"], 0)
        run = cmd["run"]
        self.assertEqual(self.invoke("output", run, "--lines", "2:3", "--grep", "thi")["data"], "third\n")
        self.assertEqual(self.invoke("output", run, "--offset", "6", "--limit", "6")["data"], "second")
        self.assertEqual(self.invoke("output", run, "--stream", "receipt")["exit_code"], 7)
        events = self.call("trace", "export", run)
        self.assertEqual([json.loads(line)["event"] for line in events.splitlines()],
                         ["exec.start", "exec.end"])
        self.assertNotIn("second", events)
        self.invoke("output", "../../foo", code=2)

    def test_line_page_resume(self):
        run = self.invoke("exec", "--", "printf", "first\nsecond\nthird\n")["run"]
        page = self.invoke("output", run, "--lines", "1:1")
        self.assertEqual(page["next_offset"], 6)
        tail = self.invoke("output", run, "--offset", str(page["next_offset"]))
        self.assertEqual(page["data"] + tail["data"], "first\nsecond\nthird\n")

    def test_output_caps(self):
        cmd = self.invoke("exec", "--log-limit", "51", "--", "python3", "-c", "print('a'*300000)")
        self.assertTrue(cmd["log_truncated"]["stdout"])
        self.assertEqual(cmd["bytes"]["stdout"], 300001)
        self.assertEqual(self.invoke("output", cmd["run"])["data"], "a"*51)
        self.assertEqual(self.invoke("output", cmd["run"], "--grep", "a", "--limit", "7")["next_offset"], 7)

    def test_deadline(self):
        cmd = self.invoke("exec", "--timeout", "1", "--", "sleep", "90", code=124)
        self.assertTrue(cmd["timed_out"])

    def test_checkpoint(self):
        path = Path(self.invoke("workspace", "create", "app")["path"])
        (path / "src").write_text("one")
        (path / "link").symlink_to("src")
        self.invoke("checkpoint", "save", "app", "start")
        self.invoke("checkpoint", "save", "app", "start", code=2)
        self.invoke("checkpoint", "fork", "app", "start", "child")
        self.invoke("exec", "--workspace", "child", "--", "bash", "-c", "echo changed > link")
        self.assertEqual((path / "src").read_text(), "one")
        (path / "src").write_text("two")
        self.assertEqual(self.invoke("checkpoint", "diff", "app", "start")["modified"], ["src"])
        self.invoke("checkpoint", "restore", "app", "start", code=2)
        result = self.invoke("checkpoint", "restore", "app", "start", "--replace")
        self.assertEqual((path / "src").read_text(), "one")
        self.assertIn(result["backup"], self.invoke("checkpoint", "list", "app"))
        self.invoke("workspace", "create", "..", code=2)
        (self.path / "link").symlink_to(path)
        self.invoke("checkpoint", "save", "link", "start", code=2)

    def test_search_and_expiry(self):
        self.invoke("memory", "put", "a", "--tag", "build", data="missed tests")
        self.assertEqual(self.invoke("memory", "search", "missed", "--tag", "build")[0]["key"], "a")
        self.invoke("memory", "put", "a", "--ttl", "1", data="missed tests")
        time.sleep(1.05)
        self.assertEqual(self.invoke("memory", "search", "missed"), [])
        self.assertNotIn("value", self.invoke("memory", "get", "a", code=3))

    def test_git(self):
        repo = self.path / "repo"
        repo.mkdir()
        def git(*args):
            subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)
        git("init")
        src = repo / "src"
        src.write_text("one")
        git("add", "src")
        git("-c", "user.name=Probe", "-c", "user.email=p@example.invalid", "commit", "-m", "init")
        self.invoke("memory", "put", "build", "--git", repo, data="ok")
        src.write_text("two")
        stale = self.invoke("memory", "get", "build", code=3)
        self.assertNotIn("value", stale)
        self.invoke("memory", "put", "build", "--git", repo, data="two")
        src.write_text("three")
        self.assertTrue(self.invoke("memory", "get", "build", code=3)["stale"])

    def test_migration(self):
        legacy = self.state / "memory"
        legacy.mkdir(parents=True)
        (legacy / "old.json").write_text(json.dumps(
            dict(key="old", value="useful", updated=1, sources={})))
        self.assertEqual(self.invoke("memory", "get", "old")["value"], "useful")
        self.invoke("memory", "forget", "old")
        self.assertEqual(self.invoke("memory", "list"), [])
        with contextlib.closing(sqlite3.connect(self.state / "memory.sqlite3")) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")


if __name__ == "__main__":
    unittest.main()
