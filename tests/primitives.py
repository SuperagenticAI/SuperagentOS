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
from unittest.mock import patch
import sys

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
    def test_restore_and_unmount_exclude_live_work(self):
        self.invoke("space", "create", "busy")
        self.invoke("checkpoint", "save", "busy", "base")
        project = self.path / "busy"
        # Use a barrier so the writer holds the shared usage lock throughout both requests.
        script = "touch started; while ! test -e release; do sleep .05; done; echo saved > result"
        with subprocess.Popen([CLI, "exec", "--space", "busy", "--timeout", "30", "--", "sh", "-c", script],
                              cwd=self.path, env=self.env, stdout=subprocess.PIPE) as worker:
            try:
                deadline = time.monotonic() + 10
                while not (project / "started").exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue((project / "started").exists())
                for command in (("checkpoint", "restore", "busy", "base", "--replace"),
                                ("space", "unmount", "busy")):
                    self.assertIn("active work", self.invoke(*command, code=2)["error"])
            finally:
                (project / "release").touch()
                worker.communicate(timeout=35)
        self.assertEqual(worker.returncode, 0)
        self.assertEqual((project / "result").read_text().strip(), "saved")
        self.invoke("checkpoint", "restore", "busy", "base", "--replace")

    def test_reused_name_and_hidden_checkpoints(self):
        self.invoke("space", "create", "source")
        self.invoke("checkpoint", "save", "source", "base")
        snapshots = self.path / ".saos/snapshots/source"
        (snapshots / ".tmp-interrupted").mkdir()
        self.assertEqual(self.invoke("checkpoint", "list", "source"), ["base"])
        self.assertEqual(self.invoke("space", "status", "source")["checkpoints"], ["base"])
        self.invoke("space", "create", "lost")
        for i, command in enumerate([("space", "create", "lost"),
                                     ("checkpoint", "fork", "source", "base", "lost")]):
            self.invoke("memory", "put", "old", "--space", "lost", data="history")
            old = self.invoke("space", "status", "lost")
            (self.path / "lost").rename(self.path / ("removed-" + str(i)))
            self.invoke(*command)
            new = self.invoke("space", "status", "lost")
            self.assertNotEqual(old["id"], new["id"])
            self.assertEqual(new["memory"], [])

    def test_maintenance_protects_references(self):
        self.invoke("workspace","create","app")
        self.invoke("checkpoint","save","app","base")
        info = self.path/".saos"/"branch-test"
        info.mkdir()
        (info/"source.json").write_text(json.dumps(dict(project="app",label="base")))
        self.assertIn("overlay",self.invoke("checkpoint","delete","app","base","--confirm",code=2)["error"])
        (self.path/"linked").symlink_to(self.path/"app")
        self.invoke("workspace","delete","linked","--confirm",code=2)
        self.assertTrue((self.path/"app").exists())

    def test_linked_logs_and_future_clock(self):
        import fcntl
        self.state.mkdir()
        link = self.path/"link"
        link.symlink_to(self.state)
        self.env["SAOS_STATE_DIR"] = str(link)
        run = self.invoke("exec","--","true")["run"]
        receipt = self.state/"commands"/run/"receipt.json"
        os.utime(receipt, (time.time()+3600,)*2)
        flags = ("logs","prune","--older-than-days","0")
        with (self.state/"usage.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            self.assertEqual(self.invoke(*flags)["runs"], [run])
            self.invoke(*flags,"--confirm",code=2)
        self.invoke(*flags,"--confirm")
        self.assertFalse(receipt.exists())

    def test_maintenance(self):
        self.invoke("workspace", "create", "app")
        self.assertEqual(self.invoke("workspace","list")[0]["name"], "app")
        self.invoke("checkpoint","save","app","base")
        self.invoke("workspace","delete","app",code=2)
        self.invoke("workspace","delete","app","--confirm")
        self.invoke("checkpoint","delete","app","base","--confirm")
        self.assertEqual(self.invoke("checkpoint","list","app"), [])
        run = self.invoke("exec","--","true")["run"]
        args = ("logs","prune","--older-than-days","0")
        self.assertEqual(self.invoke(*args)["runs"],[run])
        self.invoke("output",run)
        self.invoke(*args,"--confirm")
        self.invoke("output",run,code=2)
        self.assertIn("exec.end",self.call("trace","export",run))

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

    def test_grep_continues_matching_lines(self):
        run = self.invoke("exec", "--", "printf", "match long tail 🌏\nno\nmatch again\n")["run"]
        offset, data = 0, ""
        for _ in range(20):
            part = self.invoke("output", run, "--grep", "match", "--offset", str(offset), "--limit", "4")
            data += part["data"]
            if part["next_offset"] is None:
                break
            self.assertGreater(part["next_offset"], offset)
            offset = part["next_offset"]
        self.assertEqual(data, "match long tail 🌏\nmatch again\n")

    def test_command_umask_and_private_logs(self):
        result = subprocess.run([CLI, "exec", "--", "touch", "built"], cwd=self.path, env=self.env,
                                umask=0o027, capture_output=True, check=True)
        self.assertEqual((self.path/"built").stat().st_mode & 0o777, 0o640)
        run = json.loads(result.stdout)["run"]
        self.assertEqual((self.state/"commands"/run/"stdout").stat().st_mode & 0o777, 0o600)

    def test_workspace_flush_failure_and_restore_rollback(self):
        sys.path.insert(0, str(Path("rootfs/usr/local/lib/superagentos").resolve()))
        try:
            import workspaces
        finally:
            sys.path.pop(0)
        with patch.dict(os.environ, SAOS_WORK_ROOT=str(self.path), SAOS_STATE_DIR=str(self.state)):
            project = self.path/"proj"
            project.mkdir()
            (project/"a").write_text("done")
            with patch.object(workspaces.os, "fsync", side_effect=OSError("disk error")):
                with self.assertRaisesRegex(OSError, "disk error"):
                    workspaces.checkpoint("proj", "bad")
            self.assertFalse(workspaces.point("proj", "bad").exists())
            workspaces.checkpoint("proj", "good")
            (project/"a").write_text("new")
            with patch.object(workspaces.ctypes, "CDLL") as lib:
                lib.return_value.renameat2.return_value = -1
                with self.assertRaises(OSError):
                    workspaces.restore("proj", "good")
            self.assertEqual((project/"a").read_text(), "new")
            self.assertEqual(list(workspaces.point("proj","good").parent.glob("before-*")), [])

    def test_git_subdir(self):
        top = self.path/"repo"
        sub = top/"inner"
        sub.mkdir(parents=True)
        src = top/"file"
        src.write_text("first")
        for cmd in (["init"], ["add","file"], ["-c","user.name=t","-c","user.email=t@example.invalid",
                                                   "commit","-m","init"]):
            subprocess.run(["git","-C",top,*cmd],check=True,capture_output=True)
        self.invoke("memory","put","sub","--git",sub,data="saved")
        info = self.invoke("memory","get","sub")
        self.assertEqual(info["git"]["path"], str(top))
        src.write_text("different")
        self.assertTrue(self.invoke("memory","get","sub",code=3)["stale"])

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
