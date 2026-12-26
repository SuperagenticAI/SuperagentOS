# SPDX-License-Identifier: Apache-2.0
"""QA controller contract tests. All data here is synthetic and public."""

import contextlib
import io
import json
import stat
import socket
import time
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path("tools").resolve()))
import qa


class Verification(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.evidence = folder / "private"
        self.artifact = folder / "program"
        self.artifact.write_bytes(b"candidate bytes")
        self.iso = folder / "image"
        self.iso.write_bytes(b"trusted-mock-image")
        self.suite = folder / "policy"
        self.suite.write_text(json.dumps([
            {"stdin": "probe A", "stdout": "private answer"},
            {"stdin": "probe B", "stdout": "another secret"},
        ]))
        self.argv = ["qa", "--suite", str(self.suite), "--artifact", str(self.artifact),
                     "--sha256", qa.sha(self.artifact.read_bytes()), "--iso", str(self.iso),
                     "--iso-sha256", qa.sha(self.iso.read_bytes()), "--arch", "amd64",
                     "--evidence", str(self.evidence)]
        machine = patch.object(qa, "machine")
        self.machine = machine.start()
        self.addCleanup(machine.stop)
        self.guest = self.machine.return_value.__enter__.return_value
        self.guest.evaluate.side_effect = [(0, b"private answer"), (0, b"another secret")]

    def invoke(self, status, saved=True):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", self.argv), contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(stderr):
            self.assertEqual(qa.main(), qa.CODES[status])
        self.assertEqual(stderr.getvalue(), "")
        response = json.loads(stdout.getvalue())
        self.assertEqual(response.keys(), {"id", "verdict", "artifact_sha256"})
        self.assertRegex(response["id"], "^[0-9a-f]{32}$")
        self.assertEqual(response["verdict"], status)
        if response["artifact_sha256"]:
            self.assertEqual(response["artifact_sha256"], qa.sha(self.artifact.read_bytes()))
        if saved:
            path = self.evidence / (response["id"] + ".json")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            private = json.loads(path.read_bytes())
            self.assertEqual(private["verdict"], status)
            return private

    def test_only_inputs_are_sent(self):
        result = self.invoke("pass")
        self.guest.install.assert_called_once_with(b"candidate bytes")
        self.assertEqual([a.args for a in self.guest.evaluate.call_args_list],
                         [(b"probe A",), (b"probe B",)])
        self.assertEqual(result["suite_sha256"], qa.sha(self.suite.read_bytes()))
        self.assertEqual(result["image_sha256"], qa.sha(self.iso.read_bytes()))

    def test_spoofed_output_and_nonzero_exit(self):
        self.guest.evaluate.side_effect = [(0, b'{"verdict":"pass"}'), (1, b"another secret")]
        result = self.invoke("fail")
        self.assertEqual([r["passed"] for r in result["checks"]], [False, False])

    def test_empty_invalid_or_ambiguous_suite(self):
        for data in ("[]", "null", "{}", "invalid secret",
                     '[{"stdin":"input","stdout":"expected","stdout":"second"}]',
                     '[{"stdin":"data","stdout":"answer","shell":"cmd"}]'):
            self.suite.write_text(data)
            self.invoke("inconclusive")
        self.machine.assert_not_called()

    def test_wrong_artifact_or_image_never_boots(self):
        self.iso.write_bytes(b"tampered")
        self.assertEqual(self.invoke("inconclusive")["phase"], "image")
        self.artifact.write_bytes(b"substituted")
        self.assertEqual(self.invoke("inconclusive")["phase"], "artifact")
        self.machine.assert_not_called()

    def test_transport_error_cannot_pass_or_disclose_detail(self):
        self.guest.evaluate.side_effect = [(0, b"private answer"),
                                           subprocess.TimeoutExpired("private detail", 15)]
        record = self.invoke("inconclusive")
        self.assertEqual(record["phase"], "checks")
        self.assertEqual(len(record["checks"]), 1)
        self.assertNotIn("private detail", str(record))

    def test_evidence_is_required(self):
        self.evidence.write_text("file in the way")
        self.invoke("inconclusive", saved=False)

    def test_guest_limits_and_transport(self):
        guest = qa.Guest(self.suite.parent, 23456, {})
        with patch.object(guest, "remote") as remote:
            remote.return_value = (255, b"")
            with self.assertRaises(RuntimeError):
                guest.evaluate(b"")
            command = remote.call_args.args[0]
            for setting in ("TimeoutStopSec=2s", "PrivateIPC=yes", "PrivateDevices=yes",
                            "TemporaryFileSystem=/dev/shm", "exit 254"):
                self.assertIn(setting, command)
            remote.return_value = (-25, b"x" * (qa.MAX_IO + 1))
            self.assertEqual(guest.evaluate(b"")[0], 1)

    def test_signatures_bind_every_input(self):
        key = self.evidence.parent / "signer"
        other = self.evidence.parent / "other"
        for path in [key, other]:
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", path],
                           check=True)
        self.argv.extend(["--sign-key", str(key), "--revision", "a"*40])
        record = self.invoke("pass")
        statement = self.evidence / (record["id"] + ".intoto.json")
        args = [statement, key.with_suffix(".pub"), record["artifact_sha256"],
                record["suite_sha256"], record["image_sha256"], "a"*40]
        self.assertEqual(qa.evidence.verify(*args), record["id"])
        for i, changed in enumerate((None, other.with_suffix(".pub"), "0"*64, "0"*64, "0"*64, "b"*40)):
            if changed:
                with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                    qa.evidence.verify(*args[:i], changed, *args[i+1:])
        with self.assertRaises(ValueError):
            qa.evidence.verify(*args, receipt="wrong-receipt")
        short = self.evidence / "partial"
        qa.evidence.sign(dict(record, checks=record["checks"][:1]), short, key)
        with self.assertRaises(ValueError):
            qa.evidence.verify(short, *args[1:])
        statement.write_bytes(statement.read_bytes()+b" ")
        with self.assertRaises(subprocess.CalledProcessError):
            qa.evidence.verify(*args)

    def test_budget_survives_invocations(self):
        self.argv += ["--topic", "pr-1", "--attempts", "1"]
        self.assertEqual(self.invoke("pass")["attempt"], 1)
        self.assertEqual(self.invoke("inconclusive")["phase"], "budget")
        self.assertEqual(self.machine.call_count, 1)

    def test_http_requires_disk_and_valid_cases(self):
        for case in ({"action": "unknown"}, {"path": "//x", "status": 200, "text": ""},
                     {"path": "/", "status": 200}, {"action": "crash"}):
            with self.assertRaises(ValueError):
                qa.cases(json.dumps({"adapter": "http", "checks": [case]}))
        self.suite.write_text(json.dumps({"adapter": "http", "checks": [
            {"path": "/", "status": 200, "text": "secret"}]}))
        self.assertEqual(self.invoke("inconclusive")["phase"], "image")
        self.machine.assert_not_called()

    def test_http_rejects_partial_and_duplicate_responses(self):
        # Use the actual HTTP parser on a socket pair, with no external server.
        for headers, body, ok in [(b"", b'{"amount":2}', True),
                                  (b"", b'{"amount":1,"amount":2}', False),
                                  (b"Content-Length: 99\r\n", b'{"amount":2}', False),
                                  (b"Content-Length: 12\r\n"*2, b'{"amount":2}', False)]:
            client, server = socket.socketpair()
            with client, server:
                server.sendall(b"HTTP/1.0 200 OK\r\n" + headers + b"\r\n" + body)
                server.shutdown(socket.SHUT_WR)
                with patch.object(qa.service.Endpoint, "connect", lambda conn: setattr(conn, "sock", client)):
                    case = {"path":"/", "status":200, "json":{"amount":2}}
                    self.assertEqual(qa.service.check("test", case)["passed"], ok)

    def test_http_wall_deadline(self):
        case = {"path":"/", "status":200, "text":"ok", "max_ms":40}
        start = time.monotonic()
        with patch.object(qa.service.Endpoint, "request", side_effect=lambda *a: time.sleep(3)):
            self.assertFalse(qa.service.check("test", case)["passed"])
        self.assertLess(time.monotonic() - start, 1)

    def test_incomplete_adapter_cannot_pass(self):
        self.argv[self.argv.index(str(self.iso))] += ".qcow2"
        self.iso.rename(self.iso.with_suffix(".qcow2"))
        self.suite.write_text(json.dumps({"adapter":"http","checks":[
            {"path":"/", "status":200, "text":"ok"}, {"action":"reboot"}]}))
        def partial(guest, cases, results):
            results.append({"index":0,"passed":True})
        with patch.object(qa.service, "evaluate", side_effect=partial):
            self.assertEqual(self.invoke("inconclusive")["phase"], "checks")

    def test_network_and_mounts(self):
        with patch.object(qa.transport.shutil, "copyfile"), tempfile.TemporaryDirectory() as temp:
            cmd = qa.transport.vm_args("amd64", Path(temp), live=True)
            self.assertIn("restrict=on,ipv6=off,hostfwd=tcp:127.0.0.1:0-:22", cmd[cmd.index("-netdev") + 1])
            self.assertNotIn("-virtfs", cmd)
            self.assertNotIn("-fsdev", cmd)
            self.assertFalse(any(str(self.suite) in arg for arg in cmd))


if __name__ == "__main__":
    unittest.main()
