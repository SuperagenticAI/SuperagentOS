# SPDX-License-Identifier: Apache-2.0
"""Per-client credential references. Never execute a dotenv file or write its values."""
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess

import installers
import state

KEYS = {"codex": ("CODEX_API_KEY", "OPENAI_API_KEY"), "claude": ("ANTHROPIC_API_KEY",),
        "superqode": ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY"),
        "gh": ("GH_TOKEN",)}
CLIENTS = (*installers.AGENTS, "gh")
DEFAULT_FILE = Path.home() / ".config/saos/credentials.env"


def read_env(path):
    if Path(path).resolve().is_relative_to(Path(os.getenv("SAOS_WORK_ROOT", "/work")).resolve()):
        raise ValueError("keep local credentials outside Agent Space")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o177 or info.st_nlink != 1):
            raise ValueError("expected a private, operator-owned regular file (chmod 600)")
        data = f.read(65537)
    if len(data) > 65536 or b"\x00" in data:
        raise ValueError("invalid credentials file or over 64 KiB")
    try:
        lines = data.decode("utf-8").splitlines()
    except UnicodeError:
        raise ValueError("expected UTF-8 credentials") from None
    values = {}
    for i, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", key) or key in values:
            raise ValueError(f"invalid or duplicate variable on line {i}")
        if value.startswith(("'", '"')):
            if len(value) < 2 or value[0] != value[-1]:
                raise ValueError(f"unterminated quote on line {i}")
            value = value[1:-1]
        values[key] = value
    return values


def references():
    path = state.storage() / "access.json"
    return json.loads(path.read_bytes()) if path.exists() else {}


def updates(selections, bindings, path):
    changes = {}
    for binding in bindings:
        tool, _, key = binding.partition("=")
        if tool not in CLIENTS or tool not in selections or tool in changes or key not in (*KEYS.get(tool, ()), "login"):
            raise ValueError("expected a selected client and one supported variable name or login")
        if key == "login":
            changes[tool] = None
        else:
            supplied = path.expanduser()
            # Resolve parent aliases once. Keep O_NOFOLLOW effective on the final component.
            file = supplied.parent.resolve(strict=True) / supplied.name
            if not read_env(file).get(key):
                raise ValueError(f"missing or empty {key}")
            changes[tool] = dict(file=str(file), key=key)
    return changes


def merged(changes):
    refs = references()
    for tool, ref in changes.items():
        if ref:
            refs[tool] = ref
        else:
            refs.pop(tool, None)
    return refs


def persist(changes):
    if changes:
        with (state.state_dir() / "access.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state.save(state.storage() / "access.json", merged(changes))


def environment(tool, refs):
    # Preserve vendor logins in HOME but do not forward unrelated API keys.
    keep = ("HOME", "USER", "LOGNAME", "SHELL", "LANG", "TERM", "COLORTERM",
            "NO_COLOR", "SSH_TTY", "XDG_RUNTIME_DIR", "LC_ALL", "TZ")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update(PATH=f"{Path.home()}/.local/bin:/usr/local/bin:/usr/bin:/bin",
               GIT_TERMINAL_PROMPT="0", GH_NO_UPDATE_NOTIFIER="1")
    if tool in refs:
        ref = refs[tool]
        key = ref["key"]
        if key not in KEYS.get(tool, ()):
            raise ValueError("unsupported credential reference")
        value = read_env(ref["file"]).get(key)
        if not value:
            raise ValueError(f"missing or empty {key}")
        env[key] = value
    return env


def run(tool, argv):
    exe = installers.executable(tool)
    if not exe:
        raise ValueError(f"{tool} is not installed")
    if tool != "gh":
        installers.plan(tool, installers.catalog())
    env = environment(tool, references())
    if argv[:1] == ["--"]:
        argv = argv[1:]
    os.umask(state.caller_umask)
    os.execve(exe, [exe, *argv], env)


def github(args, refs, timeout=20):
    env = environment("gh", refs)
    env.update(PATH="/usr/bin:/bin", GH_PROMPT_DISABLED="1", GH_HOST="github.com")
    # Keep GitHub authentication local to this operation, even with no global Git config.
    if args[:2] == ["repo", "clone"]:
        env.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="credential.https://github.com.helper",
                   GIT_CONFIG_VALUE_0="", GIT_CONFIG_KEY_1="credential.https://github.com.helper",
                   GIT_CONFIG_VALUE_1="!/usr/bin/gh auth git-credential",
                   GIT_SSH_COMMAND="/usr/bin/ssh -o BatchMode=yes")
    return subprocess.run(["/usr/bin/gh", *args], env=env, cwd="/", timeout=timeout,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          check=False).returncode == 0
