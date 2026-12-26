# SPDX-License-Identifier: Apache-2.0
"""Install reviewed Linux payloads as the operator. No registry scripts or shell."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit

import state

AGENTS = {"codex": "OpenAI Codex", "claude": "Claude Code", "agy": "Antigravity CLI",
          "grok": "Grok Build", "superqode": "SuperQode"}
RUNTIMES = ("monty", "uv")
LOCK = Path(__file__).with_name("packages.json")
DEBIAN_WHEELS = Path("/usr/share/python-wheels")
ARCH = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
SYSTEM = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PIP_CONFIG_FILE": os.devnull}


def catalog():
    return json.loads(LOCK.read_bytes())


def repository():
    return Path.home() / ".local/share/superagentos/tools"


def entry(tool):
    # Do not expose an unrestricted 'monty' as the restricted saos command.
    if tool == "monty":
        return repository() / "active-monty"
    return Path.home() / ".local/bin" / tool


def executable(tool):
    if tool == "gh":
        return shutil.which("gh", path="/usr/bin")
    local = entry(tool)
    if local.is_file() and os.access(local, os.X_OK):
        return str(local)
    if tool != "monty":
        return shutil.which(tool, path="/usr/local/bin:/usr/bin:/bin")


def tree_digest(target, *, sync=False):
    """Cover every payload path, mode, link target and file, including vendor helpers."""
    digest = hashlib.sha256()

    def walk(directory):
        for path in sorted(directory.iterdir()):
            if path == target / "installed.json":
                continue
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                value = os.readlink(path)
            elif stat.S_ISDIR(mode):
                walk(path)
                value = None
            elif stat.S_ISREG(mode):
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as f:
                    value = hashlib.file_digest(f, "sha256").hexdigest()
                    if sync:
                        os.fsync(f.fileno())
            else:
                raise ValueError("unexpected special file in installed package")
            entry = [str(path.relative_to(target)), mode, value]
            digest.update(json.dumps(entry).encode() + b"\n")
        if sync:
            state.flush_directory(directory)

    walk(target)
    return digest.hexdigest()


def plan(tool, book):
    spec = book[tool]
    files = spec.get(ARCH)
    if not files:
        raise ValueError("unsupported Linux architecture")
    current = executable(tool)
    action = "install"
    if current:
        action = "use-existing"
        path = Path(current).resolve()
        if path.is_relative_to(repository().resolve()):
            target = path.parent.parent
            receipt = target / "installed.json"
            if (target.parent != repository().resolve() or path != target / "bin" / tool
                    or receipt.is_symlink() or not receipt.is_file()):
                raise ValueError(f"invalid managed installation of {tool}")
            proof = json.loads(receipt.read_bytes())
            if (not isinstance(proof, dict) or proof.get("lock") != fingerprint(spec)
                    or proof.get("tree_sha256") != tree_digest(target)):
                raise ValueError(f"{tool} installation differs from the lock, review it before replacing")
            action = "installed"
        elif tool == "monty":
            raise ValueError("unmanaged Monty executable")
    elif os.path.lexists(entry(tool)):
        raise ValueError(f"existing {tool} path is not executable")
    return dict(tool=tool, action=action, verified=action == "installed", path=current or str(entry(tool)), arch=ARCH,
                pinned_version=spec["version"], source=files[0]["url"], files=len(files),
                download_bytes=sum(f["size"] for f in files) if not current else 0,
                lock=fingerprint(spec))


def fingerprint(spec):
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


def fetch(record, directory, offline):
    url = record["url"]
    name = urlsplit(url).path.split("/")[-1]
    dest = directory / name
    if not name or name in (".", "..") or not url.startswith("https://"):
        raise ValueError("invalid package lock")
    if offline:
        source = offline / name
        if not stat.S_ISREG(source.lstat().st_mode) or source.stat().st_size != record["size"]:
            raise ValueError(f"invalid offline package {name}")
        shutil.copyfile(source, dest)
    else:
        subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                        "--connect-timeout", "15", "--max-time", "240", "--retry", "1",
                        "--max-filesize", str(record["size"]), "-o", dest, url],
                       env=SYSTEM, stdin=subprocess.DEVNULL, check=True, timeout=500)
    algorithm = "sha512" if "sha512" in record else "sha256"
    with dest.open("rb") as f:
        if dest.stat().st_size != record["size"] or hashlib.file_digest(f, algorithm).hexdigest() != record[algorithm]:
            raise ValueError(f"integrity mismatch for {name}")
    return dest


def native(tool, archive, target):
    """Copy specific regular members only. Never extract links or use npm postinstall."""
    binary = target / "bin" / tool
    prefix = f"package/vendor/{platform.machine()}-unknown-linux-musl/"
    main = {"agy": "antigravity", "grok": "package/bin/grok.br",
            "claude": "package/claude", "codex": prefix + "bin/codex"}[tool]
    with tarfile.open(archive, "r|gz") as bundle:
        for item in bundle:
            if not item.isfile():
                continue
            if item.name == main:
                path = binary
            elif tool == "codex" and item.name.startswith(prefix):
                relative = Path(item.name.removeprefix(prefix))
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("invalid archive path")
                path = target / relative
            elif item.name in ("package/LICENSE.md", "package/THIRD_PARTY_NOTICES.md"):
                path = target / Path(item.name).name
            else:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(item) as source, path.open("xb") as output:
                if tool == "grok" and path == binary:
                    import brotli
                    try:
                        decoder = brotli.Decompressor()
                        while chunk := source.read(65536):
                            output.write(decoder.process(chunk))
                        if not decoder.is_finished():
                            raise ValueError("incomplete Grok binary")
                    except brotli.error:
                        raise ValueError("invalid Grok Brotli stream") from None
                else:
                    shutil.copyfileobj(source, output)
            path.chmod(0o700 if path == binary or item.mode & 0o111 else 0o600)
    with binary.open("rb") as f:
        elf = f.read(20)
    if elf[:6] != b"\x7fELF\x02\x01" or int.from_bytes(elf[18:], "little") != {"amd64": 62, "arm64": 183}[ARCH]:
        raise ValueError("wrong Linux executable architecture")


def wheels(files, target):
    if sys.version_info[:2] != (3, 13):
        raise ValueError("the wheel lock requires Debian Python 3.13")
    available = list(DEBIAN_WHEELS.glob("pip-*.whl"))
    if len(available) != 1:
        raise ValueError("expected the Debian python3-pip-whl package")
    pip = available[0]
    # A venv's entry points embed its path, so build directly in the private
    # versioned directory and publish just one link when all checks succeed.
    subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", target],
                   stdin=subprocess.DEVNULL, env=SYSTEM, check=True, timeout=60)
    pip_cmd = [target / "bin/python", "-I", pip / "pip", "--isolated", "--disable-pip-version-check",
               "--no-input", "--no-cache-dir"]
    for args in (["install", "--no-index", "--no-deps", "--only-binary=:all:", *files], ["check"]):
        subprocess.run([*pip_cmd, *args], env=SYSTEM, cwd=target, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, check=True, timeout=240)


def install(tool, book, offline=None):
    root = repository()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / ".lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        item = plan(tool, book)
        if item["action"] != "install":
            return item
        target = Path(tempfile.mkdtemp(prefix=tool + "-", dir=root))
        link = entry(tool)
        try:
            with tempfile.TemporaryDirectory(dir=root) as scratch:
                files = [fetch(r, Path(scratch), offline) for r in book[tool][ARCH]]
                if tool in (*RUNTIMES, "superqode"):
                    wheels(files, target)
                else:
                    try:
                        native(tool, files[0], target)
                    except (tarfile.TarError, ImportError, EOFError) as exc:
                        raise ValueError(f"cannot unpack {tool}: {exc}") from None
            binary = target / "bin" / tool
            if not binary.is_file() or not os.access(binary, os.X_OK):
                raise ValueError("missing installed executable")
            proof = dict(lock=item["lock"], tree_sha256=tree_digest(target, sync=True))
            state.save(target / "installed.json", proof)
            # Persist the target and newly created parent directories before publishing.
            link.parent.mkdir(parents=True, exist_ok=True)
            for parent in (root, *root.parents):
                state.flush_directory(parent)
                if parent == Path.home():
                    break
            link.symlink_to(binary)
        finally:
            if not link.is_symlink() or link.resolve() != target / "bin" / tool:
                shutil.rmtree(target, ignore_errors=True)
        state.flush_directory(link.parent)
        return dict(item, action="installed", verified=True)
