# SPDX-License-Identifier: Apache-2.0
"""Named projects with portable snapshots and opt-in Linux OverlayFS branches."""

import contextlib
import ctypes
import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import uuid
from pathlib import Path

from state import digest, flush_directory, name, save, state_dir


def root():
    return Path(os.getenv("SAOS_WORK_ROOT", "/work")).resolve(strict=True)


def index():
    path = root() / ".saos"
    if path.is_symlink():
        raise ValueError("unsafe workspace metadata")
    path.mkdir(mode=0o700, exist_ok=True)
    return path


@contextlib.contextmanager
def lock():
    with (index() / "lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def slot(project):
    path = root() / name(project)
    if path.is_symlink():
        raise ValueError("a workspace must be a real directory")
    return path


def workspace(project):
    path = slot(project)
    if not path.is_dir():
        raise ValueError("unknown workspace")
    if branch(project).exists() and not path.is_mount():
        raise ValueError("overlay is offline, run saos workspace mount " + project)
    return path


def branch(project):
    return index() / ("branch-" + name(project))


def point(project, label):
    return index() / "snapshots" / name(project) / name(label)


def scan(directory, *, limit=50000):
    """Compare regular files, links and modes without following symlinks."""
    files = {}
    skip = state_dir().resolve()

    def visit(here):
        for path in sorted(here.iterdir()):
            if path == skip or path.name in (".git", ".saos"):
                continue
            if len(files) >= limit:
                raise ValueError("too many entries to track")
            s = path.lstat()
            if stat.S_ISLNK(s.st_mode):
                content = os.readlink(path)
            elif stat.S_ISREG(s.st_mode):
                content = digest(path)
            else:
                content = None
            files[str(path.relative_to(directory))] = (s.st_mode, content)
            if stat.S_ISDIR(s.st_mode):
                if s.st_dev != directory.stat().st_dev:
                    raise ValueError("tracking does not cross mounts")
                visit(path)
    visit(directory)
    return files


def changes(before, after):
    return {"added": sorted(after.keys() - before.keys()),
            "removed": sorted(before.keys() - after.keys()),
            "modified": sorted(k for k in before.keys() & after.keys() if before[k] != after[k])}


def flush_parents(path):
    top = root()
    if not path.is_relative_to(top):
        raise ValueError("workspace outside work root")
    while True:
        flush_directory(path)
        if path == top:
            return
        path = path.parent


def flush_tree(tree):
    # Flush private copies before publishing their names. Symlink entries
    # are persisted by fsync on the containing directory, never followed.
    def fail(error):
        raise error

    for parent, _, files in os.walk(tree, topdown=False, onerror=fail):
        for filename in files:
            path = Path(parent, filename)
            if stat.S_ISREG(path.lstat().st_mode):
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        flush_directory(parent)


def copy_tree(source, target):
    if target.exists() or target.is_symlink():
        raise ValueError("destination already exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        tree = Path(tmp) / "tree"
        subprocess.run(["cp", "-a", "--reflink=auto", "--", source, tree], check=True)
        flush_tree(tree)
        tree.rename(target)
        flush_directory(Path(tmp))
        flush_parents(target.parent)


def checkpoint(project, label):
    with lock():
        target = point(project, label)
        copy_tree(workspace(project), target)
        return target


def mount(project):
    path = slot(project)
    info = branch(project)
    meta = json.loads((info / "source.json").read_bytes())
    lower = point(meta["project"], meta["label"])
    if path.is_mount():
        return
    if not lower.is_dir() or any(path.iterdir()):
        raise ValueError("missing lower tree or nonempty mountpoint")
    if not re.fullmatch(r"[A-Za-z0-9/_.-]+", str(root())):
        raise ValueError("overlay requires a simple absolute workspace root")
    opts = f"lowerdir={lower},upperdir={info}/upper,workdir={info}/work,nodev,nosuid"
    subprocess.run(["sudo", "-n", "mount", "-t", "overlay", "-o", opts, "overlay", path],
                   check=True)


def fork(project, label, target, overlay=False):
    with lock():
        src = point(project, label)
        if not src.is_dir():
            raise ValueError("missing checkpoint")
        path = slot(target)
        info = branch(target)
        if info.exists() or path.exists():
            raise ValueError("destination exists")
        if not overlay:
            copy_tree(src, path)
        else:
            info.mkdir()
            try:
                path.mkdir()
                (info / "upper").mkdir()
                (info / "work").mkdir()
                save(info / "source.json", dict(project=project, label=label))
                # A reboot loses the mount, so publish its durable inputs
                # before the task supervisor can commit child records.
                flush_directory(info / "upper")
                flush_directory(info / "work")
                flush_directory(path)
                flush_parents(info)
                mount(target)
            except Exception:
                if not path.is_mount():
                    if path.is_dir() and not any(path.iterdir()):
                        path.rmdir()
                    # The kernel may leave an empty mode-000 work/work owned
                    # by root. Remove its entry via our writable parent.
                    with contextlib.suppress(FileNotFoundError):
                        (info / "work" / "work").rmdir()
                    shutil.rmtree(info)
                raise
        return path


def restore(project, label):
    with lock():
        target = workspace(project)
        if target.is_mount() or branch(project).exists():
            raise ValueError("restore into a normal workspace, or fork a new branch")
        saved = "before-" + uuid.uuid4().hex
        backup = point(project, saved)
        copy_tree(point(project, label), backup)
        # Swap whole trees on the same filesystem. Leave the old tree as a backup.
        try:
            rename = ctypes.CDLL(None, use_errno=True).renameat2
            rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                               ctypes.c_char_p, ctypes.c_uint)
            rename.restype = ctypes.c_int
            if rename(-100, os.fsencode(backup), -100, os.fsencode(target), 2):
                raise OSError(ctypes.get_errno(), "could not exchange directories")
        except (AttributeError, OSError):
            shutil.rmtree(backup)
            raise
        flush_parents(backup.parent)
        flush_directory(target.parent)
        return saved


def handle(args):
    project = args.project
    path = slot(project)
    if args.action == "create":
        with lock():
            path.mkdir(mode=0o700)
    elif args.action == "mount":
        with lock():
            mount(project)
    elif args.action == "unmount":
        with lock():
            if not branch(project).is_dir() or not path.is_mount():
                raise ValueError("expected a mounted branch")
            subprocess.run(["sudo", "-n", "umount", "--", path], check=True)
    elif args.action == "save":
        path = checkpoint(project, args.label)
    elif args.action == "fork":
        path = fork(project, args.label, args.target, args.overlay)
    elif args.action == "diff":
        with lock():
            return changes(scan(point(project, args.label)), scan(workspace(project))), 0
    elif args.action == "restore":
        if not args.replace:
            raise ValueError("restore requires --replace")
        return {"workspace": project, "backup": restore(project, args.label)}, 0
    elif args.action == "list":
        with lock():
            snapshots = index() / "snapshots" / name(project)
            return sorted(p.name for p in snapshots.glob("*") if not p.name.startswith(".")), 0
    return {"path": str(path)}, 0


def configure(commands):
    groups = {"workspace": ["create", "mount", "unmount"],
              "checkpoint": ["save", "list", "diff", "restore", "fork"]}
    for group, names in groups.items():
        actions = commands.add_parser(group).add_subparsers(dest="action", required=True)
        for action in names:
            cmd = actions.add_parser(action)
            cmd.add_argument("project")
            if group == "checkpoint" and action != "list":
                cmd.add_argument("label")
            if action == "restore":
                cmd.add_argument("--replace", action="store_true")
            if action == "fork":
                cmd.add_argument("target")
                cmd.add_argument("--overlay", action="store_true")
