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

from state import database, digest, flush_directory, identifier, name, save, state_dir, storage


def root():
    return Path(os.getenv("SAOS_WORK_ROOT", "/work")).resolve(strict=True)


def index(*, create=True):
    path = root() / ".saos"
    if path.is_symlink():
        raise ValueError("unsafe workspace metadata")
    if create:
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
        raise ValueError("a space must be a real directory")
    if storage().resolve().is_relative_to(path):
        raise ValueError("keep SAOS_STATE_DIR outside the Agent Space")
    return path


def workspace(project):
    path = slot(project)
    if not path.is_dir():
        raise ValueError("unknown workspace")
    if branch(project).exists() and not path.is_mount():
        raise ValueError("overlay is offline, run saos space mount " + project)
    return path


def retire_identity(project):
    """Called under lock before deleting a space or publishing a new name."""
    saved = index() / "identities" / name(project)
    try:
        saved.unlink()
    except FileNotFoundError:
        return
    flush_directory(saved.parent)


def create(project):
    """Create under lock. A preexisting directory must keep its identity."""
    path = slot(project)
    if path.exists() or branch(project).exists():
        raise ValueError("destination exists")
    retire_identity(project)
    path.mkdir(mode=0o700)
    flush_directory(path.parent)


def identity(project, *, resume=False):
    """Keep the ID outside the tree exchanged during restore. Index old spaces lazily."""
    with lock():
        # On resume the scheduler remounts an offline OverlayFS root before invoking its worker.
        if not resume:
            workspace(project)
        elif not slot(project).is_dir():
            raise ValueError("original Agent Space is missing")
        directory = index() / "identities"
        directory.mkdir(exist_ok=True)
        path = directory / name(project)
        if path.exists():
            return identifier(json.loads(path.read_bytes()))
        value = uuid.uuid4().hex
        save(path, value)
        flush_parents(index())
        return value


def remember_command(sid, record):
    """Bound the per-space view without scanning or copying command logs."""
    folder = state_dir("recent")
    path = folder / (identifier(sid) + ".json")
    with path.with_suffix(".lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        previous = json.loads(path.read_bytes()) if path.exists() else []
        summary = {key: record[key] for key in ("run", "exit_code", "timed_out")}
        save(path, [summary, *previous[:19]])


def status(project):
    path = slot(project)
    if not path.is_dir():
        raise ValueError("unknown space")
    overlay = branch(project).exists()
    info = dict(name=project, path=str(path), overlay=overlay, mounted=path.is_mount(),
                checkpoints=sorted(p.name for p in (index() / "snapshots" / project).glob("*")
                                   if not p.name.startswith(".")))
    if overlay and not info["mounted"]:
        return dict(info, available=False)
    sid = identity(project)
    info.update(id=sid, available=True, writable=os.access(path, os.R_OK | os.W_OK | os.X_OK),
                memory=[], tasks=[], commands=[])
    recent = storage() / "recent" / (sid + ".json")
    if recent.exists():
        for item in json.loads(recent.read_bytes()):
            run = identifier(item["run"])
            info["commands"].append(dict(run=run, exit_code=item["exit_code"], timed_out=item["timed_out"],
                                         output=(storage() / "commands" / run / "receipt.json").is_file(),
                                         trace=(storage() / "traces" / (run + ".jsonl")).is_file()))
    # Keep goals, command arguments, note contents and artifact bytes private.
    if (storage() / "memory.sqlite3").exists():
        import memory
        with database("memory") as db:
            memory.setup(db)
            info["memory"] = [r[0].split(":", 1)[1] for r in db.execute(
                "SELECT key FROM notes WHERE key GLOB ? ORDER BY updated DESC LIMIT 20", (sid + ":*",))]
    if (storage() / "tasks.sqlite3").exists():
        import tasks
        with database("tasks") as db:
            tasks.setup(db)
            for run, meta in db.execute(
                    "SELECT id,meta FROM runs WHERE json_extract(meta,'$.space_id')=? "
                    "ORDER BY json_extract(meta,'$.started') DESC LIMIT 20", (sid,)):
                count = db.execute("SELECT sum(json_array_length(data,'$.artifacts')) FROM nodes "
                                   "WHERE run=?", (run,)).fetchone()[0]
                info["tasks"].append(dict(run=run, status=json.loads(meta)["status"], artifacts=count or 0,
                                          trace=(storage() / "traces" / (run + ".jsonl")).is_file()))
    return info


def branch(project):
    return index(create=False) / ("branch-" + name(project))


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
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".tmp-") as tmp:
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
        retire_identity(target)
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
    with usage(exclusive=True), lock():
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


@contextlib.contextmanager
def usage(exclusive=False):
    """Keep destructive maintenance out of active task/command sessions."""
    with (state_dir() / "usage.lock").open("a") as handle:
        try:
            fcntl.flock(handle, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("active work or maintenance in progress") from None
        yield


def removable(path, base):
    if (not path.is_dir() or path.resolve(strict=True) != path or not path.is_relative_to(base)
            or path == base or Path.cwd().is_relative_to(path)
            or state_dir().resolve().is_relative_to(path)):
        raise ValueError("unsafe removal target")
    # is_mount() alone misses bind mounts and mounts deeper in a tree.
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        mountpoint = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4])
        if Path(mountpoint).is_relative_to(path):
            raise ValueError("unmount before deletion")


def delete(args):
    if not args.confirm:
        raise ValueError("deletion requires --confirm")
    project = args.project
    with usage(exclusive=True), lock():
        if args.command == "checkpoint":
            path = point(project, args.label)
            for info in index().glob("branch-*"):
                source = json.loads((info / "source.json").read_bytes())
                if source["project"] == project and source["label"] == args.label:
                    raise ValueError("checkpoint in use by overlay")
        else:
            path = slot(project)
        removable(path, root())
        if args.command != "checkpoint":
            info = branch(project)
            if info.exists() or info.is_symlink():
                removable(info, index())
                if any(path.iterdir()):
                    raise ValueError("nonempty offline mountpoint")
                # Detach atomically before removing any metadata. A failed
                # cleanup must never leave a branch with no source.json.
                retired = info.with_name(".retired-" + uuid.uuid4().hex)
                info.rename(retired)
                flush_directory(info.parent)
                try:
                    shutil.rmtree(retired)
                except PermissionError:
                    # The kernel creates root-only work dirs. Never follow
                    # symlinks or traverse another filesystem as root.
                    subprocess.run(["sudo", "-n", "rm", "-rf", "--one-file-system",
                                    "--", retired], check=True)
                flush_directory(info.parent)
            retire_identity(project)
        shutil.rmtree(path)
        flush_directory(path.parent)
    return {"deleted": str(path)}, 0


def handle(args):
    if args.action == "status":
        return status(args.project), 0
    if args.command != "checkpoint" and args.action == "list":
        with lock():
            return [dict(name=p.name, overlay=branch(p.name).is_dir(), mounted=p.is_mount())
                    for p in sorted(root().iterdir()) if not p.is_symlink() and p.is_dir()
                    and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", p.name)
                    and not storage().resolve().is_relative_to(p)], 0
    if args.action == "delete":
        return delete(args)
    project = args.project
    path = slot(project)
    if args.action == "create":
        with lock():
            create(project)
    elif args.action == "mount":
        with lock():
            mount(project)
    elif args.action == "unmount":
        with usage(exclusive=True), lock():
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
    groups = {"space": ["create", "list", "status", "mount", "unmount", "delete"],
              "checkpoint": ["save", "list", "diff", "restore", "fork", "delete"]}
    for group, names in groups.items():
        parser = (commands.add_parser("space", aliases=["workspace"], help="manage Agent Spaces under /work")
                  if group == "space" else commands.add_parser(group))
        actions = parser.add_subparsers(dest="action", required=True)
        for action in names:
            cmd = actions.add_parser(action)
            if group == "space" and action == "list":
                continue
            cmd.add_argument("project")
            if action == "delete":
                cmd.add_argument("--confirm", action="store_true")
            if group == "checkpoint" and action != "list":
                cmd.add_argument("label")
            if action == "restore":
                cmd.add_argument("--replace", action="store_true")
            if action == "fork":
                cmd.add_argument("target")
                cmd.add_argument("--overlay", action="store_true")
