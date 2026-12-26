# SPDX-License-Identifier: Apache-2.0
"""No credentials, package servers or model services required."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from primitives import Case, CLI

LIB = Path("rootfs/usr/local/lib/superagentos").resolve()
sys.path.insert(0, str(LIB))
import access
import installers
import onboarding
import monty_runner
import setup_progress
import state

operator = unittest.skipIf(os.geteuid() == 0, "setup explicitly requires an unprivileged operator")


class Onboarding(Case):
    def setUp(self):
        super().setUp()
        self.work = self.path / "work"
        self.work.mkdir()
        self.env.update(HOME=str(self.path), SAOS_WORK_ROOT=str(self.work), NO_COLOR="1")
        self.bin = self.path / ".local/bin"

    def script(self, name, body):
        self.bin.mkdir(parents=True, exist_ok=True)
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o700)
        return path

    def terminal(self, answers):
        return subprocess.run(["script", "-qec", shlex.quote(str(CLI)) + " setup", "/dev/null"],
                              env=self.env, input=answers, cwd=self.path, timeout=5, check=True,
                              text=True, capture_output=True).stdout

    def test_preview_and_discovery(self):
        self.invoke("setup", code=2)
        plan = self.invoke("provision", "--agent", "grok", "--agent", "grok", "--runtime", "monty",
                           "--space", "project", "--dry-run", "--json")
        self.assertFalse(plan["applied"])
        self.assertEqual([p["tool"] for p in plan["packages"]], ["grok", "monty"])
        self.assertEqual(len(self.invoke("agent", "list")), 5)
        self.assertTrue(self.invoke("runtime", "list"))
        found = self.invoke("agent", "search", "")
        self.assertTrue(found["discovery_only"])
        self.assertGreater(found["matches"], 5)
        self.assertEqual(len(found["results"]), 5)
        self.assertTrue(all(set(row) == {"name", "id"} for row in json.loads((LIB / "acp.json").read_bytes())))
        invalid = subprocess.run([CLI, "agent", "install", "codex-acp", "--apply"], env=self.env,
                                 input=b"", capture_output=True, timeout=5)
        self.assertEqual(invalid.returncode, 2)
        self.assertFalse(self.state.exists() or self.bin.exists() or list(self.work.iterdir()))

    @operator
    def test_interactive_skip_and_back(self):
        self.assertIn("Setup skipped", self.terminal("\n"))
        retry = self.terminal("none\n\n\n../typo\n\nskip\n")
        self.assertIn("Check your selection", retry)
        self.assertIn("Setup skipped", retry)
        output = self.terminal("? codex\n1,3\n\n\nfirst\n\n\nback\n\n\n\n\n\n\ncancel\n")
        self.assertIn("codex-acp", output)
        self.assertIn("[x] OpenAI Codex", output)
        self.assertIn("[x] Antigravity CLI", output)
        self.assertIn("Setup cancelled", output)
        self.assertNotIn("Applying setup", output)
        self.assertFalse(self.state.exists() or self.bin.exists() or list(self.work.iterdir()))

    @operator
    def test_review_typo_and_eof(self):
        review = "none\n\n\ndemo\n\n"
        output = self.terminal(review + "cancle\ncancel\n")
        self.assertEqual(output.count("Press Enter to apply"), 2)
        self.assertIn("Setup cancelled", output)
        self.assertNotIn("Applying setup", output)
        output = self.terminal(review + "\x04")
        self.assertIn("Press Enter to apply", output)
        self.assertNotIn("Applying setup", output)
        self.assertFalse(self.state.exists() or self.bin.exists() or list(self.work.iterdir()))

    @operator
    def test_provision_and_readiness(self):
        self.assertTrue(self.invoke("ready", "--json")["ready"])
        self.assertIn("Ready", self.call("doctor"))
        self.assertFalse(self.invoke("doctor", "--space", "new", "--json", code=1)["ready"])
        args = ("provision", "--space", "new", "--apply")
        self.assertEqual(self.invoke(*args)["space"]["action"], "create")
        one = self.invoke("space", "status", "new")
        self.assertEqual(self.invoke(*args)["space"]["action"], "use")
        self.assertEqual(self.invoke("workspace", "status", "new"), one)
        self.assertTrue(self.invoke("ready", "--space", "new")["ready"])
        self.assertEqual(self.invoke("space", "list"), self.invoke("workspace", "list"))
        output = self.terminal("none\n\n\nsecond\n\n\n")
        self.assertTrue((self.work / "second").is_dir())
        for message in ("Applying setup", "Creating Agent Space", "Agent Space ready",
                        "Setup complete in", "saos space status second"):
            self.assertIn(message, output)
        self.assertNotIn("Applying setup", self.call(*args))
        (self.work / "new").rename(self.work / "removed")
        self.invoke(*args)
        self.assertNotEqual(self.invoke("space", "status", "new")["id"], one["id"])
        (self.work / ".saos/branch-new").mkdir()
        self.assertIn("mount", self.invoke("provision", "--space", "new", code=2)["error"])
        (self.work / ".saos/branch-new").rmdir()
        (self.work / "new").chmod(0o300)
        checks = self.invoke("ready", "--space", "new", code=1)["checks"]
        self.assertIn("unwritable", [c["status"] for c in checks])

    @operator
    def test_credentials(self):
        self.env.update(AMBIENT="unrelated", GH_TOKEN="unused")
        self.script("codex", """test "$OPENAI_API_KEY" = 'fake-$(touch sentinel)' &&
test -z "$AMBIENT$GH_TOKEN" && echo scoped""")
        secret = self.path / "keys.env"
        secret.write_text("# local\nOPENAI_API_KEY='fake-$(touch sentinel)'\nGH_TOKEN=other\n")
        args = ("provision", "--agent", "codex", "--env-file", secret, "--bind", "codex=OPENAI_API_KEY")
        secret.chmod(0o644)
        self.assertIn("private", self.invoke(*args, code=2)["error"])
        secret.chmod(0o700)
        self.assertIn("private", self.invoke(*args, code=2)["error"])
        secret.chmod(0o600)
        self.assertIn("--bind", self.invoke("provision", "--env-file", secret, code=2)["error"])
        parent = self.path / "alias"
        parent.symlink_to(self.path)
        self.assertEqual(access.updates(["codex"], ["codex=OPENAI_API_KEY"], parent / secret.name)
                         ["codex"]["file"], str(secret))
        link = self.path / "link"
        link.symlink_to(secret)
        self.invoke(*args, "--env-file", link, code=2)
        self.assertFalse(self.invoke(*args)["packages"][0]["verified"])
        checks = self.invoke("ready", "--agent", "codex")["checks"]
        self.assertFalse(next(c for c in checks if c["name"] == "codex")["verified"])
        self.assertNotIn("fake", self.call(*args))
        self.assertFalse(self.state.exists())
        self.assertNotIn("fake", self.call(*args, "--apply"))
        self.assertNotIn("fake", (self.state / "access.json").read_text())
        self.assertEqual(self.call("agent", "run", "codex", "--", "exec").strip(), "scoped")
        self.assertFalse((self.path / "sentinel").exists())
        result = self.invoke("ready", "--agent", "codex", "--check-auth", code=1)
        self.assertEqual(result["checks"][-1]["status"], "unsupported")
        secret.write_text("OPENAI_API_KEY=fake\nOPENAI_API_KEY=fake2\n")
        self.assertNotIn("fake", self.call(*args, code=2))
        secret.unlink()
        result = self.invoke("ready", "--agent", "codex", code=1)
        self.assertEqual(result["checks"][-1]["name"], "codex.credentials")
        self.invoke("provision", "--agent", "codex", "--bind", "codex=login", "--apply")
        self.assertEqual(json.loads((self.state / "access.json").read_text()), {})
        self.script("codex", 'echo vendor-diagnostic >&2; exit 1')
        result = self.invoke("ready", "--agent", "codex", "--check-auth", code=1)
        self.assertEqual(result["checks"][-1]["status"], "unconfirmed")

    def test_repo(self):
        flags = ("--repo", "owner/repo", "--space", "app")
        self.assertEqual(self.invoke("provision", *flags)["space"]["action"], "clone")
        self.invoke("provision", "--repo", "https://github.com/x/y", "--space", "app", code=2)
        self.invoke("provision", "--repo", "owner/repo", code=2)
        self.invoke("provision", *flags, "--repo", "owner/repo.git", code=2)
        self.invoke("provision", *flags, "--offline-dir", self.path, code=2)
        args = argparse.Namespace(command="ready", github=True, repo="owner/repo", space=None,
                                  agent=[], runtime=[], check_auth=False)
        with patch.dict(os.environ, self.env), patch.object(installers, "executable", return_value="/usr/bin/gh"), \
                patch.object(access, "github", side_effect=[True, False]):
            result, code = onboarding.readiness(args)
        self.assertEqual(code, 1)
        self.assertEqual(result["checks"][-1]["status"], "inaccessible")
        dest = self.work / "app"
        subprocess.run(["git", "init", "-q", dest], env=self.env, check=True)
        subprocess.run(["git", "-C", dest, "remote", "add", "origin", "https://github.com/owner/repo.git"],
                       env=self.env, check=True)
        self.assertEqual(self.invoke("provision", *flags)["space"]["action"], "use")
        self.invoke("provision", *flags, "--repo", "different/repo", code=2)

    def test_space_restore(self):
        self.invoke("workspace", "create", "demo")
        source = self.work / "demo/source"
        source.write_text("original")
        self.invoke("checkpoint", "save", "demo", "before")
        source.write_text("modified")
        flags = ("--space", "demo")
        self.invoke("memory", "put", "lesson", data="global")
        self.invoke("memory", "put", "lesson", *flags, data="retry")
        self.invoke("memory", "put", "bound", *flags, "--source", source, data="changed")
        worker = self.script("worker", """echo saved > output
echo '{"result":"ok","artifacts":["output"]}'""")
        task = self.invoke("task", "run", "build", *flags, "--worker", worker)
        command = self.invoke("exec", *flags, "--", "echo", "private-output")
        before = self.invoke("space", "status", "demo")
        self.invoke("checkpoint", "restore", "demo", "before", "--replace")
        after = self.invoke("space", "status", "demo")
        self.assertEqual(before["id"], after["id"])
        self.assertEqual(command["space_id"], after["id"])
        self.assertEqual(after["commands"], [dict(run=command["run"], exit_code=0, timed_out=False,
                                                  trace=True, output=True)])
        self.assertNotIn("private-output", json.dumps(after))
        self.invoke("logs", "prune", "--older-than-days", "0", "--confirm")
        saved = self.invoke("space", "status", "demo")["commands"][0]
        self.assertTrue(saved["trace"] and not saved["output"])
        self.assertEqual(source.read_text(), "original")
        self.assertFalse((source.parent / "output").exists())
        self.assertEqual(Path(task["artifacts"][0]["path"]).read_text(), "saved\n")
        self.assertEqual(set(after["memory"]), {"lesson", "bound"})
        self.assertEqual(after["tasks"], [dict(run=task["run"], status="completed", artifacts=1, trace=True)])
        self.assertIn("task.end", self.call("trace", "export", task["run"]))
        self.assertTrue(self.invoke("memory", "get", "bound", *flags, code=3)["stale"])
        self.assertEqual(self.invoke("memory", "get", "lesson", *flags)["value"], "retry")
        self.assertEqual(self.invoke("memory", "get", "lesson")["value"], "global")
        self.invoke("space", "delete", "demo", "--confirm")
        self.invoke("space", "create", "demo")
        fresh = self.invoke("space", "status", "demo")
        self.assertNotEqual(fresh["id"], after["id"])
        self.assertFalse(fresh["tasks"] or fresh["memory"] or fresh["commands"])
        self.env["SAOS_STATE_DIR"] = str(source.parent / ".saos-state")
        self.assertIn("outside", self.invoke("checkpoint", "save", "demo", "nested", code=2)["error"])

    def test_no_space_and_corrupt_receipt(self):
        args = argparse.Namespace(command="ready", github=False, repo=None, space=None,
                                  agent=[], runtime=[], check_auth=False)
        with patch.dict(os.environ, self.env), patch("shutil.disk_usage", return_value=argparse.Namespace(free=0)):
            result, code = onboarding.readiness(args)
        self.assertEqual(code, 1)
        self.assertIn("no-space", [c["status"] for c in result["checks"]])
        with patch.dict(os.environ, self.env):
            fake = installers.repository() / "codex-test"
            (fake / "bin").mkdir(parents=True)
            binary = fake / "bin/codex"
            binary.write_text("#!/bin/sh\nexit 0")
            binary.chmod(0o700)
            self.bin.mkdir(parents=True)
            installers.entry("codex").symlink_to(binary)
            (fake / "installed.json").write_text("[]")
            report = self.invoke("ready", "--agent", "codex", code=1)
            self.assertEqual(report["checks"][-1]["status"], "invalid-install")

    def test_catalog(self):
        book = installers.catalog()
        self.assertEqual(set(book), {*installers.AGENTS, *installers.RUNTIMES})
        for spec in book.values():
            for arch in ("amd64", "arm64"):
                self.assertTrue(spec[arch] and spec["version"])
                for record in spec[arch]:
                    url = urlsplit(record["url"])
                    self.assertEqual(url.scheme, "https")
                    self.assertIn(url.netloc, {"registry.npmjs.org", "storage.googleapis.com", "files.pythonhosted.org"})
                    self.assertGreater(record["size"], 0)
                    key = "sha512" if "sha512" in record else "sha256"
                    self.assertEqual(len(bytes.fromhex(record[key])), 64 if key == "sha512" else 32)
        manifest = Path("build/overlay.list").read_text().splitlines()
        for file in LIB.glob("*"):
            if file.suffix in (".py", ".json"):
                self.assertIn(str(file.relative_to(Path.cwd())), manifest)

    def test_progress_during_blocked_transfer(self):
        # No calls from the installer while a large file is being downloaded.
        # The display must keep updating before the subprocess exits.
        seen = threading.Event()

        class Stream(io.StringIO):
            def flush(self):
                if "50%" in self.getvalue():
                    seen.set()

        output = Stream()
        partial = self.path / "private-filename"
        partial.write_bytes(b"a" * 1024)
        with patch.dict(os.environ, TERM="xterm", COLUMNS="80"), patch("sys.stdout", output):
            with setup_progress.Progress() as progress:
                progress.stage("Downloading", 2048, 1)
                progress.downloading(partial)
                self.assertTrue(seen.wait(4), output.getvalue())
                self.assertIn("1/1", output.getvalue())
                partial.write_bytes(b"a" * 2048)
                progress.stage("Stopped")
        self.assertFalse(progress.worker.is_alive())
        self.assertIn("99%", output.getvalue())
        self.assertNotIn("100%", output.getvalue())
        self.assertNotIn(partial.name, output.getvalue())
        self.assertTrue(output.getvalue().endswith("\n"))

    def test_verification_progress_and_eta(self):
        for name in ("one", "two", "installed.json"):
            (self.path / name).write_text(name)
        (self.path / "alias").symlink_to("one")
        expected = installers.tree_digest(self.path)
        output = io.StringIO()
        with patch.dict(os.environ, TERM="dumb"), patch("sys.stdout", output), \
                patch("setup_progress.time.monotonic", return_value=0) as clock:
            progress = setup_progress.Progress()
            progress.stage("Verifying", 2000)
            progress.advance(500)
            clock.return_value = 3
            progress._render()
            self.assertIn("25%  500/2,000 files  ~0:09 left", output.getvalue())
            clock.return_value = 15
            progress._render()
            self.assertIn("unchanged 0:12", output.getvalue().splitlines()[-1])
            with progress:
                with patch("os.fsync") as fsync:
                    self.assertEqual(installers.tree_digest(self.path, progress=progress), expected)
                    fsync.assert_not_called()
        self.assertIn("100%  2/2 files", output.getvalue())
        self.assertNotIn("\r", output.getvalue())

    def test_install_integrity_and_retry(self):
        bundle = self.path / "test.tgz"
        header = b"\x7fELF\x02\x01" + bytes(12) + (62 if installers.ARCH=="amd64" else 183).to_bytes(2, "little")
        with tarfile.open(bundle, "w:gz") as tar:
            item = tarfile.TarInfo("package/claude")
            item.size = len(header)
            tar.addfile(item, io.BytesIO(header))
        record = dict(url="https://example.invalid/test.tgz", size=bundle.stat().st_size, sha256="0"*64)
        book = {"claude": {"version": "test", installers.ARCH: [record]}}
        with patch.dict(os.environ, self.env), patch("installers.shutil.which", return_value=None):
            link = installers.entry("claude")
            with self.assertRaisesRegex(ValueError, "integrity"):
                installers.install("claude", book, self.path)
            self.assertFalse(link.exists())
            record["sha256"] = state.digest(bundle)
            with patch.object(installers, "native", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                installers.install("claude", book, self.path)
            self.assertFalse(link.exists())
            with patch("os.fsync", side_effect=OSError("sync failed")), self.assertRaises(OSError):
                installers.install("claude", book, self.path)
            self.assertFalse(link.is_symlink())
            with patch("installers.sync_payload", side_effect=OSError("writeback failed")), \
                    self.assertRaisesRegex(OSError, "writeback failed"):
                installers.install("claude", book, self.path)
            self.assertFalse(link.is_symlink())
            self.assertFalse(list(installers.repository().glob("claude-*")))
            with patch("installers.sync_payload", wraps=installers.sync_payload) as sync, \
                    patch("sys.stdout", new_callable=io.StringIO) as output, setup_progress.Progress() as progress:
                self.assertTrue(installers.install("claude", book, self.path, progress=progress)["verified"])
                sync.assert_called_once()
            for stage in ("Copying", "Unpacking executable", "Verifying", "Saving to disk"):
                self.assertIn(stage, output.getvalue())
            target = link.resolve()
            installers.install("claude", book, self.path)
            self.assertEqual(link.resolve(), target)
            sibling = target.parent / "helper"
            sibling.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "differs"):
                installers.plan("claude", book)
            sibling.unlink()
            target.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "differs"):
                installers.install("claude", book, self.path)

    def test_invalid_brotli(self):
        class Broken:
            class error(Exception):
                pass

            class Decompressor:
                def process(self, data):
                    raise Broken.error("corrupt stream")

        bundle = self.path / "grok.tgz"
        with tarfile.open(bundle, "w:gz") as tar:
            item = tarfile.TarInfo("package/bin/grok.br")
            item.size = 3
            tar.addfile(item, io.BytesIO(b"bad"))
        with patch.dict(sys.modules, brotli=Broken), self.assertRaisesRegex(ValueError, "Brotli"):
            installers.native("grok", bundle, self.path)

    def monty_fixture(self, body):
        with patch.dict(os.environ, self.env):
            tool = installers.entry("monty")
            binary = tool.parent / "monty-test/bin/monty"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\n" + body)
            binary.chmod(0o700)
            proof = dict(lock=installers.fingerprint(installers.catalog()["monty"]),
                         tree_sha256=installers.tree_digest(binary.parent.parent))
            state.save(binary.parent.parent / "installed.json", proof)
            tool.symlink_to(binary)

    @operator
    def test_monty_timeout_cleans_up_children(self):
        marker = self.path / "orphan"
        self.monty_fixture(f"""echo ready
(sleep 0.7; touch {shlex.quote(str(marker))}) &
wait
""")
        with patch.dict(os.environ, self.env), patch.dict(monty_runner.LIMITS, wall_seconds=0.35), \
                patch("sys.stdin", io.TextIOWrapper(io.BytesIO(b"print(42)"))):
            receipt, code = monty_runner.handle(None)
        self.assertEqual(receipt["stdout"], "ready\n")
        self.assertTrue(receipt["timed_out"])
        self.assertEqual((code, receipt["exit_code"]), (1, 124))
        time.sleep(.55)
        self.assertFalse(marker.exists())

    @operator
    def test_monty_no_fallback(self):
        program = "open('escaped', 'w').close()"
        self.invoke("monty", data=program, code=2)
        self.monty_fixture("""test -z "$HOME$GH_TOKEN" && grep -q 'NoNewPrivs:.*1' /proc/self/status || exit 8
test "$(ulimit -n)" = 64 || exit 9
case "$PWD" in /tmp/saos-monty-*) ;; *) exit 10 ;; esac
echo unsupported >&2
exit 7
""")
        self.env["GH_TOKEN"] = "unrelated"
        answer = self.invoke("monty", data=program, code=1)
        self.assertEqual(answer["exit_code"], 7)
        self.assertFalse(answer["ok"] or (self.path / "escaped").exists())
        self.assertEqual(answer["source_sha256"], hashlib.sha256(program.encode()).hexdigest())
        trace = self.call("trace", "export", answer["run"])
        self.assertIn("monty.finish", trace)
        self.assertNotIn("escaped", trace)
        self.assertNotIn("unsupported", trace)


if __name__ == "__main__":
    unittest.main()
