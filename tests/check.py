#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Pure installer preflight tests. Never inspect or open a real block device."""

from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

installer = runpy.run_path("rootfs/usr/local/sbin/sa-install")
seed = runpy.run_path("tools/seed.py")


class Overlay(unittest.TestCase):
    def test_manifest(self):
        listed = Path("build/overlay.list").read_text().splitlines()
        self.assertEqual(listed, sorted(set(listed)))
        for name in listed:
            path = Path(name)
            self.assertEqual(path.parts[0], "rootfs")
            self.assertNotIn("..", path.parts)
            self.assertTrue(path.is_file() and not path.is_symlink())


class Welcome(unittest.TestCase):
    tagline = "The Agent Operating System for Recursive Intelligence."

    def test_brand_assets(self):
        brand = Path("docs/brand")
        symbol = (brand / "superagentos.svg").read_text()
        geometry = symbol.split("</title>")[1].split("</svg>")[0].strip()
        for name in ("banner.svg", "terminal.svg", "onboarding.html"):
            with self.subTest(name=name):
                content = (brand / name).read_text()
                if name.endswith(".svg"):
                    ET.fromstring(content)
                self.assertIn(geometry, content)
                self.assertIn(self.tagline, content)
        for path in ("rootfs/etc/issue", "rootfs/usr/local/lib/superagentos/boot.cfg"):
            self.assertIn(self.tagline, Path(path).read_text(encoding="ascii"))

    def test_login(self):
        source = Path("rootfs/usr/local/lib/superagentos/welcome.bash").read_text()
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp, "welcome.bash")
            source = source.replace("/etc/superagentos/version", "VERSION")
            script.write_text(source.replace("/run/live/medium/live/SuperagentOS", '"$HOME/live"'))
            def login(term="xterm-256color", cols=80, **extra):
                command = (f"stty rows 24 cols {cols}; bash --noprofile --norc -ilc "
                           "'source \"$HOME/welcome.bash\"; printf \"%s\" \"${PS1@P}\"'")
                return subprocess.check_output(["script", "-qec", command, "/dev/null"],
                    env=dict(HOME=temp, TERM=term, LANG="C.UTF-8", SSH_TTY="/dev/pts/1", **extra),
                    text=True, timeout=5)

            banner = login()
            self.assertIn("SuperagentOS", banner)
            self.assertIn(Path("VERSION").read_text().strip(), banner)
            self.assertIn(">_", banner)
            self.assertIn("\033[38;5;", banner)
            self.assertIn(self.tagline, banner)
            self.assertIn("Open Agent Space", banner)
            self.assertIn("saos --help", banner)
            self.assertIn("saos setup", banner)
            self.assertIn("saos space list", banner)
            self.assertIn("saos ready --json", banner)
            self.assertNotIn("Live installer", banner)
            self.assertNotIn("SuperagentOS", login(TMUX="/tmp/tmux-test,1,1"))
            self.assertIn("\033[38;2;143;57;246m", login(COLORTERM="truecolor"))
            self.assertIn("saos info", login(cols=40))
            self.assertNotIn("██", login(cols=40))
            self.assertNotIn("██", login(LC_ALL="C"))
            plain = login(NO_COLOR="1")
            self.assertNotIn("\033", plain)
            self.assertIn("▀██████████▀", plain)
            self.assertTrue(all(len(line) < 80 for line in plain.splitlines()[:-1]))
            self.assertNotIn("\033", login(term="dumb"))
            Path(temp, "live").touch()
            live = login()
            self.assertIn("Live installer", live)
            self.assertIn("Live changes are temporary", live)
            self.assertIn("saos disks", live)
            self.assertNotIn("saos setup", live)
            Path(temp, ".hushlogin").touch()
            self.assertNotIn("saos info", login())

    def test_no_command_banner(self):
        command = 'source rootfs/usr/local/lib/superagentos/welcome.bash; echo "{}"'
        result = subprocess.run(["bash", "--noprofile", "--norc", "-c", command],
                                env={"SSH_TTY":"/dev/pts/1"}, capture_output=True, check=True)
        self.assertEqual((result.stdout, result.stderr), (b"{}\n", b""))


class Installer(unittest.TestCase):
    def test_refusals(self):
        disk = "/dev/vda"
        dev = dict(path=disk, type="disk", size=8 * 1024**3, ro=False, rm=False,
                   tran="virtio", fstype=None, pttype=None, mountpoints=[])
        validate = installer["validate"]
        validate(dev, disk)
        for key, bad in dict(path="/dev/vdb", type="part", size=1, ro=True, rm=True,
                             tran="usb", fstype="ext4", pttype="gpt",
                             mountpoints=["/"], children=[{"type": "part"}]).items():
            with self.subTest(key=key), self.assertRaises(SystemExit):
                validate({**dev, key: bad}, disk)

    def test_invalid_paths(self):
        for name in ("/dev/vda1", "/dev/loop0", "/dev/nvme0n1p1", "/dev/mmcblk0p1", "../vda", ""):
            proc = subprocess.run(["rootfs/usr/local/sbin/sa-install", name],
                                  stderr=subprocess.PIPE, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("whole-disk", proc.stderr)


class Seed(unittest.TestCase):
    def test_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp, "key")
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-C", "not-exported",
                            "-N", "", "-f", key], check=True)
            pub = key.with_suffix(".pub")
            data = pub.read_bytes()
            for bad in (key.read_bytes(), b"", b"ssh-ed25519 abc", b"no-pty " + data, data * 2):
                with self.assertRaises(ValueError):
                    seed["public_key"](bad)
            iso = Path(tmp, "seed.iso")
            subprocess.run(["python3", "tools/seed.py", pub, "--output", iso], check=True)
            dst = Path(tmp, "seed")
            subprocess.run(["xorriso", "-osirrox", "on", "-indev", iso,
                            "-extract", "/", dst], check=True)
            self.assertEqual(list(dst.iterdir()), [dst / "agent.pub"])
            self.assertEqual((dst / "agent.pub").read_bytes(), data.split(b" not-exported")[0]+b"\n")


if __name__ == "__main__":
    unittest.main()
