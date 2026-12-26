# SPDX-License-Identifier: Apache-2.0
"""Template and provisioning regressions. No need for a host block device."""

import base64
import hashlib
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path("tools").resolve()))
import vm

launcher = runpy.run_path("tools/saos-vm")
disk = runpy.run_path("tests/disk.py")


class Template(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def test_private_identity_scan(self):
        # Traverse an actual, small ext4 regular file, including a hidden home.
        tree = self.work / "tree"
        ssh = tree / "home/agent/.ssh"
        ssh.mkdir(parents=True)
        image = self.work / "root.img"
        for name in ("authorized_keys", "machine-id", "ssh_host_ed25519_key",
                     "ssh_host_ed25519_key.pub", "random-seed", "normal-file"):
            with self.subTest(name=name):
                item = ssh / name
                item.touch()
                subprocess.run(["mke2fs", "-q", "-t", "ext4", "-F", "-d", tree,
                                image, "16M"], check=True, capture_output=True)
                if name == "normal-file":
                    self.assertIn("/home/agent/.ssh/normal-file", disk["tree"](image))
                else:
                    with self.assertRaisesRegex(SystemExit, "pre-enrolled"):
                        disk["tree"](image)
                item.unlink()

    def test_backing_image_integrity(self):
        base = self.work / "disk.qcow2"
        overlay = self.work / "overlay.qcow2"
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", base, "8G"], check=True)
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", base, "-F",
                        "qcow2", overlay, "20G"], check=True)
        checked = launcher["checked_image"]
        digest = hashlib.sha256(base.read_bytes()).hexdigest()
        self.assertEqual(checked(base, digest.upper()), digest)
        with self.assertRaisesRegex(ValueError, "standalone"):
            checked(overlay, hashlib.sha256(overlay.read_bytes()).hexdigest())
        with base.open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(ValueError, "checksum"):
            checked(base, digest)

    def test_serial_host_pin_survives_restart(self):
        def console(key):
            return base64.b64encode(b"SAOS_HOST_KEY ssh-ed25519 " + key * 68 + b"\r\n")
        with patch.object(vm, "qmp", side_effect=[console(b"A"), console(b"A"), console(b"B")]):
            with patch.object(vm.time, "sleep"):
                vm.pin_host(self.work, time.monotonic() + 5)
                vm.pin_host(self.work, time.monotonic() + 5)
                with self.assertRaisesRegex(RuntimeError, "host key changed"):
                    vm.pin_host(self.work, time.monotonic() + 5)

    def test_instance_boundaries(self):
        for name in ("..", "../unsafe", "/absolute"):
            proc = subprocess.run(["tools/saos-vm", "up", name],
                                  env=dict(os.environ, SAOS_VM_HOME=str(self.work)),
                                  capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(list(self.work.iterdir()))

    def test_argv(self):
        with patch.object(vm.shutil, "copyfile"):
            cmd = vm.vm_args("amd64", self.work)
        self.assertIn("hostfwd=tcp:127.0.0.1:0-:22", cmd[cmd.index("-netdev") + 1])
        self.assertTrue(any("file=instance.qcow2" in arg for arg in cmd))
        self.assertFalse(any("seed.iso" in arg for arg in cmd))
        self.assertIn("StrictHostKeyChecking=yes", vm.ssh_args(2222))
        self.assertIn("-T", vm.ssh_args(2222))
        self.assertIn("-t", vm.ssh_args(2222, interactive=True))


if __name__ == "__main__":
    unittest.main()
