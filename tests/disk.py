# SPDX-License-Identifier: Apache-2.0
"""Inspect the ext4 tree in a regular QCOW2 file without booting or mounting."""

import json
import re
import subprocess
import sys
from pathlib import Path


def run(*cmd, data=None):
    return subprocess.run(cmd, input=data, stdout=subprocess.PIPE, check=True).stdout


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def tree(root):
    # debugfs prints one slash-delimited record per directory entry. Batch by
    # depth so every directory (including hidden homes) is inspected.
    found = {}
    pending = {2: ""}
    seen = set()
    while pending:
        batch, pending = pending, {}
        commands = "".join(f"ls -p <{i}>\n" for i in batch)
        lines = run("debugfs", "-f", "-", root, data=commands.encode()).decode().splitlines()
        current = None
        for line in lines:
            if line.startswith("debugfs: ls -p <"):
                current = int(line.split("<")[1].split(">")[0])
                continue
            if not line:
                continue
            check(current in batch and line.startswith("/"), "bad debugfs response")
            _, inode, mode, uid, gid, name, *_ = line.split("/")
            if name == ".":
                check(int(inode) == current, "unexpected directory inode")
                seen.add(current)
            if inode == "0" or name in (".", ".."):
                continue
            path = batch[current] + "/" + name
            check(not re.fullmatch(r"authorized_keys2?|ssh_host_.*_key(?:\.pub)?|random-seed|machine-id",
                                   name), f"pre-enrolled identity in QCOW2 at {path}")
            found[path] = (mode, uid, gid)
            if mode.startswith("04"):
                check(int(inode) not in seen, "duplicate directory")
                pending[int(inode)] = path
        check(batch.keys() <= seen, "incomplete directory scan")
    return found


def verify(image, scratch):
    check(image.is_file(), "expected regular file")
    meta = json.loads(run("qemu-img", "info", "-f", "qcow2", "--output=json", image))
    check(meta["virtual-size"] == 8 * 1024**3 and "backing-filename" not in meta,
          "expected standalone 8 GiB template")
    run("qemu-img", "check", "-f", "qcow2", image)
    # Inspect the actual GPT and extract only the ext4 partition into a sparse file.
    raw = scratch / "disk.raw"
    run("qemu-img", "convert", "-f", "qcow2", "-O", "raw", image, raw)
    table = json.loads(run("sfdisk", "--json", raw))["partitiontable"]
    check(table["label"] == "gpt" and table["sectorsize"] == 512, "invalid disk layout")
    esp, system = table["partitions"]
    check((esp["start"], esp["size"], system["start"], system["size"]) ==
          (2048, 262144, 264192, 16510976), "unexpected GPT partitions")
    # mtools reads the FAT partition directly from the regular image.
    loader = scratch / "disk.efi"
    arch = image.stem.rsplit("-", 1)[-1]
    filename, machine = {"amd64": ("BOOTX64.EFI", 0x8664),
                         "arm64": ("BOOTAA64.EFI", 0xaa64)}[arch]
    run("mcopy", "-i", f"{raw}@@1048576", f"::/EFI/BOOT/{filename}", loader)
    code = loader.read_bytes()
    pe = int.from_bytes(code[60:64], "little")
    check(code[:2] == b"MZ" and code[pe:pe+4] == b"PE\0\0" and
          int.from_bytes(code[pe+4:pe+6], "little") == machine and
          int.from_bytes(code[pe+92:pe+94], "little") == 10,
          "missing or wrong UEFI application")
    root = scratch / "root.img"
    run("dd", "if=" + str(raw), "of=" + str(root), "bs=1M", "skip=129", "count=8062",
        "conv=sparse", "status=none")
    run("e2fsck", "-fn", root)
    files = tree(root)
    check(files.get("/etc/superagentos/first-boot") == ("100600", "0", "0"),
          "missing or insecure first-boot marker")
    version = "/etc/superagentos/version"
    check(files.get(version) == ("100644", "0", "0") and
          run("debugfs", "-R", "cat " + version, root) == Path("VERSION").read_bytes(),
          "invalid QCOW2 version file")
    for program in ("bin/saos", "bin/saos-probe", "sbin/sa-install", "lib/superagentos/enroll"):
        check(files.get("/usr/local/" + program) == ("100755", "0", "0"), f"unsafe {program}")
    for source in Path("build/overlay.list").read_text().splitlines():
        program = source.removeprefix("rootfs/")
        if program.startswith("etc/"):
            mode = "100440" if program.startswith("etc/sudoers.d/") else "100644"
            check(files.get("/" + program) == (mode, "0", "0"), f"unsafe {program}")
        check(run("debugfs", "-R", "cat /" + program, root) == Path("rootfs", program).read_bytes(),
              f"unexpected {program}")
    icon = "/usr/share/icons/hicolor/scalable/apps/superagentos.svg"
    check(run("debugfs", "-R", f"cat {icon}", root) == Path("docs/brand/superagentos.svg").read_bytes(),
          "unexpected QCOW2 system icon")
    check(f'BUILD_ID="{image.stem}"'.encode() in run("debugfs", "-R", "cat /etc/os-release", root),
          "wrong QCOW2 build identity")
    print(f"PASS {image.name} standalone GPT, ext4, first-boot marker, {len(files)} clean entries")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
