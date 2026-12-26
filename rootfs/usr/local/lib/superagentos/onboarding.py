# SPDX-License-Identifier: Apache-2.0
"""The interactive setup and non-interactive CLI use the same plan and installer."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

import access
import installers
from setup_progress import Progress, duration
import workspaces

REGISTRY = "https://agentclientprotocol.com/registry"
LIVE = Path("/run/live/medium/live/SuperagentOS")
LABELS = {**installers.AGENTS, "monty": "Monty", "uv": "uv", "gh": "GitHub CLI"}


def discover(query):
    data = json.loads(Path(__file__).with_name("acp.json").read_bytes())
    results = [r for r in data if query.casefold() in (r["name"] + " " + r["id"]).casefold()]
    return dict(registry=REGISTRY, discovery_only=True, verified=False,
                matches=len(results), results=results[:5])


def check_repo(repo):
    if repo.lower().endswith(".git") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}", repo):
        raise ValueError("expected a GitHub OWNER/REPO without a .git suffix")


def project(space, repo):
    if repo and not space:
        raise ValueError("--repo requires --space NAME")
    if not space:
        return None
    directory = workspaces.slot(space)
    if workspaces.branch(space).exists() and not directory.is_mount():
        raise ValueError("mount the space before provisioning")
    if directory.exists() and not directory.is_dir():
        raise ValueError("space path is not a directory")
    action = "use" if directory.is_dir() else "create"
    if repo:
        check_repo(repo)
        if directory.is_dir() and any(directory.iterdir()):
            if not (directory / ".git").exists():
                raise ValueError("space is not a Git checkout")
            origin = subprocess.run(["git", "-C", directory, "config", "--local", "--get", "remote.origin.url"],
                                    env=installers.SYSTEM, timeout=5, capture_output=True, text=True)
            if origin.returncode or origin.stdout.strip().removesuffix(".git") not in (
                    "https://github.com/" + repo, "git@github.com:" + repo):
                raise ValueError("space is not empty or its origin differs")
        else:
            action = "clone"
    return dict(name=space, path=str(directory), action=action, repository=repo)


def prepare(args, *, progress=None):
    tools = list(dict.fromkeys(args.agent + args.runtime))
    if args.github or args.repo:
        tools.append("gh")
    book = installers.catalog()
    items = [installers.plan(tool, book, progress=progress) for tool in tools if tool != "gh"]
    if args.command == "provision" and args.env_file is not None and not args.bind:
        raise ValueError("--env-file requires --bind CLIENT=VARIABLE")
    updates = access.updates(tools, args.bind, args.env_file or access.DEFAULT_FILE)
    refs = access.merged(updates) if tools else {}
    # Report variable names only. Never place values or file contents in plans.
    choices = {t: refs.get(t, {}).get("key", "login") for t in tools if t in access.CLIENTS}
    space = project(args.space, args.repo)
    if space and space["action"] == "clone" and args.offline_dir:
        raise ValueError("omit --repo to provision offline")
    plan = dict(packages=items, access=choices, space=space,
                downloads=sum(item["download_bytes"] for item in items),
                offline=bool(args.offline_dir))
    return plan, updates, book


def apply(plan, updates, book, offline, *, progress=None):
    if LIVE.is_file():
        raise ValueError("setup is available after installation, changes on live media are temporary")
    if os.geteuid() == 0:
        raise ValueError("run setup as agent, without sudo")
    results = []
    for index, item in enumerate(plan["packages"], 1):
        tool = item["tool"]
        if progress:
            progress.line(f"[{index}/{len(plan['packages'])}] {LABELS[tool]}")
        installed = installers.install(tool, book, offline, progress=progress)
        results.append(installed)
        if progress:
            status = "Installed" if item["action"] == "install" else "Reusing"
            detail = installed["pinned_version"] if installed["verified"] else "(external, unverified)"
            progress.line(f"  {status} {LABELS[tool]} {detail}")
    space = plan["space"]
    if space:
        if progress:
            progress.stage({"clone": "Cloning repository", "create": "Creating Agent Space",
                            "use": "Opening Agent Space"}[space["action"]])
        with workspaces.lock():
            target = workspaces.slot(space["name"])
            if project(space["name"], space["repository"]) != space:
                raise ValueError("space changed since preview, run setup again")
            if space["action"] == "clone":
                refs = access.merged(updates)
                with tempfile.TemporaryDirectory(dir=workspaces.index()) as tmp:
                    clone = Path(tmp) / "checkout"
                    if not access.github(["repo", "clone", space["repository"], clone], refs, timeout=180):
                        raise ValueError("GitHub clone failed, check gh auth status and repository access")
                    if not target.exists():
                        workspaces.retire_identity(space["name"])
                    clone.rename(target)
                    workspaces.flush_directory(target.parent)
            elif space["action"] == "create":
                workspaces.create(space["name"])
        workspaces.identity(space["name"])
        if progress:
            progress.line(f"Agent Space ready at {target}")
    if updates and progress:
        progress.stage("Saving credential settings")
    access.persist(updates)
    return dict(plan, packages=results, applied=True)


def yes(prompt, default=False):
    answer = input(prompt + (" [Y/n] " if default else " [y/N] ")).strip().lower()
    return answer in ("y", "yes") if answer else default


def field(prompt, previous=None):
    value = input(prompt + (f" [{previous}] (- to clear)" if previous else "") + " > ").strip()
    return None if value == "-" else value or previous


def choose_agents(previous):
    color = "NO_COLOR" not in os.environ and os.getenv("TERM", "dumb") != "dumb"
    accent, reset = ("\033[1;35m", "\033[0m") if color else ("", "")
    print(f"\n  {accent}>_  SuperagentOS{reset}    /    Agent Space")
    print("  The Agent Operating System for Recursive Intelligence.\n")
    agents = list(installers.AGENTS)
    for i, (tool, label) in enumerate(installers.AGENTS.items(), 1):
        print(f"  {i}  [{'x' if tool in (previous or []) else ' '}] {label}")
    print("  ? NAME   Search ACP entries (discovery only)")
    print("  none     Tools or a project only")
    print("  skip     Leave setup without changes\n")
    prompt = "skip" if previous is None else "keep selection"
    while True:
        line = input(f"Select numbers, e.g. 1 3 (Enter to {prompt}) > ").strip()
        if not line:
            return previous
        if line == "skip":
            return None
        if line == "none":
            return []
        if line.startswith("?"):
            result = discover(line[1:].strip())
            for row in result["results"]:
                print("  ", row["name"], "·", row["id"])
            print(f"  {result['matches']} unverified matches. Full registry {REGISTRY}")
            continue
        choices = line.replace(",", " ").split()
        if choices and all(n in ("1", "2", "3", "4", "5") for n in choices):
            return list(dict.fromkeys(agents[int(n)-1] for n in choices))
        print("Choose 1–5, none, or skip.")


def wizard(args):
    if os.geteuid() == 0:
        raise ValueError("run setup as agent, without sudo")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError("setup requires a terminal, use saos provision for automation")
    if LIVE.is_file():
        raise ValueError("complete installation before setup")
    args.agent, args.runtime, args.space = None, [], None
    args.github, args.repo = False, None
    path = None
    selected = {}
    while True:
        try:
            args.agent = choose_agents(args.agent)
            if args.agent is None:
                return {"skipped": True}
            args.runtime = [tool for tool in installers.RUNTIMES
                            if yes(f"Install optional {tool}?", tool in args.runtime)]
            args.space = field("Agent Space name (optional)", args.space)
            args.github = yes("Use GitHub CLI?", args.github)
            args.repo = field("Clone OWNER/REPO (optional)", args.repo) if args.github and args.space else None
            clients = args.agent + (["gh"] if args.github else [])
            args.bind = []
            if any(c in access.KEYS for c in clients):
                print("Keep current login settings or map a private .env file.")
                print("Root can read local secrets. Enter a path only.")
                path = field("Credentials file (optional)", path)
                if path:
                    args.env_file = Path(path).expanduser()
                    names = access.read_env(args.env_file)
                    for tool in clients:
                        for key in access.KEYS.get(tool, ()):
                            if names.get(key) and yes(f"Map {key} to {tool}?", selected.get(tool) == key):
                                args.bind.append(f"{tool}={key}")
                                break
            selected = dict(b.split("=") for b in args.bind)
            refs = access.references() if clients else {}
            for tool in clients:
                if tool not in selected and tool in refs and yes(f"Reset {tool} to vendor login?"):
                    args.bind.append(tool + "=login")
            with Progress() as progress:
                plan, updates, book = prepare(args, progress=progress)
        except (OSError, ValueError) as exc:
            print(f"  Check your selection: {exc}")
            continue
        print("\n  Review • Package plan")
        for item in plan["packages"]:
            version = "external, unverified" if item["action"] == "use-existing" else item["pinned_version"]
            action = "Install" if item["action"] == "install" else "Reuse"
            print(f"  {action} {LABELS[item['tool']]} {version} ({item['arch']})")
            if item["action"] == "install":
                source = "Offline" if plan["offline"] else urlsplit(item["source"]).hostname
                unit = "file" if item["files"] == 1 else "files"
                print(f"    {source}  {item['files']} {unit}  {item['download_bytes']/2**20:.1f} MiB")
        print(f"  Package size  {plan['downloads']/2**20:.1f} MiB")
        for tool, mode in plan["access"].items():
            print(f"  {LABELS[tool]} access  {mode}")
        if plan["space"]:
            space = plan["space"]
            print(f"  Agent Space  {space['action']} {space['path']}", space["repository"] or "")
        while True:
            answer = input("Press Enter to apply, type 'back' to edit or 'cancel' to exit > ").strip().lower()
            if answer in ("", "apply", "back", "cancel"):
                break
            print("  Unknown choice. The plan is unchanged.")
        if answer == "back":
            continue
        if answer == "cancel":
            return {"cancelled": True}
        try:
            with Progress() as progress:
                progress.line("Applying setup")
                result = apply(plan, updates, book, args.offline_dir, progress=progress)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            if isinstance(exc, subprocess.CalledProcessError):
                print(f"  Setup incomplete. Command exited with status {exc.returncode}.")
            elif isinstance(exc, subprocess.TimeoutExpired):
                print(f"  Setup incomplete. Command timed out after {exc.timeout} seconds.")
            else:
                print(f"  Setup incomplete: {exc}")
            print("  Completed packages are reused. Press Enter to keep your selection or type skip to leave.")
            continue
        print(f"\n  Setup complete in {duration(time.monotonic() - progress.started)}")
        if clients:
            print("  Authentication has not been checked.")
        print("\n  saos space list    •    saos doctor    •    saos ready --json")
        if args.space:
            print(f"  saos space status {args.space}    •    cd {plan['space']['path']}")
        hints = {"codex": "login --device-auth", "claude": "auth login", "agy": "login --no-browser",
                 "grok": "login --device-auth", "superqode": "auth --help", "gh": "auth login"}
        for name in clients:
            hint = hints[name] if plan["access"][name] == "login" else "--help"
            print(f"  saos agent run {name} -- {hint}")
        return result


def handle(args):
    if args.command == "setup":
        try:
            result = wizard(args)
            if result.get("skipped"):
                print("  Setup skipped. Run saos setup any time.")
            elif result.get("cancelled"):
                print("  Setup cancelled. Run saos setup any time.")
            return None, 0
        except EOFError:
            return None, 0
    if args.command in ("doctor", "ready"):
        return readiness(args)
    if args.command == "agent" and args.action == "run":
        access.run(args.tool, args.argv)
    if args.command == "agent" and args.action == "search":
        return discover(args.query), 0
    if args.command in ("agent", "runtime"):
        choices = installers.AGENTS if args.command == "agent" else installers.RUNTIMES
        if args.action == "list":
            book = installers.catalog()
            return [installers.plan(tool, book) for tool in choices], 0
        if args.action == "install":
            args.agent = args.tools if args.command == "agent" else []
            args.runtime = args.tools if args.command == "runtime" else []
    plan, updates, book = prepare(args)
    if not args.apply:
        return dict(plan, applied=False), 0
    return apply(plan, updates, book, args.offline_dir), 0


def selection(parser):
    parser.add_argument("--agent", action="append", choices=installers.AGENTS, default=[])
    parser.add_argument("--runtime", action="append", choices=installers.RUNTIMES, default=[])
    parser.add_argument("--space", metavar="NAME")
    parser.add_argument("--github", action="store_true")
    parser.add_argument("--repo", metavar="OWNER/REPO")


def install_options(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="install the selected items")
    group.add_argument("--dry-run", action="store_true", help="return the plan only (default)")
    parser.add_argument("--offline-dir", type=Path, help="use only matching local archives or wheels")
    parser.add_argument("--json", action="store_true", help="JSON output (default)")


def configure(commands):
    setup = commands.add_parser("setup", help="optional interactive Agent Space setup")
    setup.add_argument("--offline-dir", type=Path)
    setup.set_defaults(env_file=access.DEFAULT_FILE)
    provision = commands.add_parser("provision", help="plan or apply selections without prompting")
    selection(provision)
    install_options(provision)
    provision.add_argument("--bind", action="append", default=[], metavar="CLIENT=VARIABLE")
    provision.add_argument("--env-file", type=Path)
    for group, choices in (("agent", installers.AGENTS), ("runtime", installers.RUNTIMES)):
        actions = commands.add_parser(group, help="manage optional " + group + "s").add_subparsers(
            dest="action", required=True)
        actions.add_parser("list")
        cmd = actions.add_parser("install", help="preview first, use --apply to install")
        cmd.add_argument("tools", nargs="+", choices=choices)
        cmd.set_defaults(github=False, repo=None, space=None, bind=[], env_file=access.DEFAULT_FILE)
        install_options(cmd)
        if group == "agent":
            actions.add_parser("search", help="search offline ACP names only").add_argument("query")
            run = actions.add_parser("run", help="launch one CLI with its own access mapping")
            run.add_argument("tool", choices=access.CLIENTS)
            run.add_argument("argv", nargs=argparse.REMAINDER)
    for group, help_text in (("doctor", "explain readiness"), ("ready", "check readiness as JSON")):
        cmd = commands.add_parser(group, help=help_text)
        selection(cmd)
        cmd.add_argument("--json", action="store_true")
        cmd.add_argument("--check-auth", action="store_true", help="require confirmed vendor authentication")


def auth_status(tool, path, refs):
    """Use status-only subcommands. Never launch a sign-in, send a prompt or echo output."""
    if tool == "gh":
        return "ok" if access.github(["auth", "status", "--hostname", "github.com"], refs) else "unconfirmed"
    commands = {"agy": ["login", "--status"], "codex": ["login", "status"], "claude": ["auth", "status", "--json"]}
    if tool in refs or tool not in commands:
        # A cached vendor login cannot attest to the validity of a mapped API key.
        return "unsupported"
    result = subprocess.run([path, *commands[tool]], cwd="/", env=access.environment(tool, refs),
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            timeout=15)
    return "ok" if not result.returncode else "unconfirmed"


def readiness(args):
    checks = []

    def check(name, status, required=True, **details):
        checks.append(dict(name=name, status=status, required=required, **details))

    if args.repo:
        check_repo(args.repo)
    for tool in ("bash", "python3", "git", "tmux"):
        check(tool, "ok" if shutil.which(tool) else "missing", required=tool != "tmux")
    try:
        path = workspaces.workspace(args.space) if args.space else workspaces.root()
        free = shutil.disk_usage(path).free
        accessible = os.access(path, os.R_OK | os.W_OK | os.X_OK)
        status = "no-space" if not free else ("ok" if accessible else "unwritable")
        check("space", status, path=str(path), free_bytes=free)
    except (ValueError, OSError) as exc:
        check("space", "unavailable", detail=str(exc))
    clients = list(dict.fromkeys(args.agent))
    if args.github or args.repo:
        clients.append("gh")
    else:
        check("gh", "ok" if installers.executable("gh") else "missing", required=False)
    if args.check_auth and not clients:
        raise ValueError("--check-auth requires --agent, --github or --repo")
    refs = access.references() if clients else {}
    book = installers.catalog()
    for tool in clients + list(dict.fromkeys(args.runtime)):
        try:
            package = installers.plan(tool, book) if tool != "gh" else None
            path = installers.executable(tool)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            check(tool, "invalid-install", verified=False)
            continue
        details = {"verified": package["verified"], "source": package["action"]} if package else {}
        check(tool, "ok" if path else "missing", **details)
        if not path or tool not in clients:
            continue
        if tool in refs:
            try:
                access.environment(tool, refs)
            except (ValueError, OSError):
                check(tool + ".credentials", "unavailable")
                continue
            check(tool + ".credentials", "ok", key=refs[tool]["key"])
        requested = args.check_auth or bool(tool == "gh" and args.repo)
        status = "unchecked"
        if requested:
            try:
                status = auth_status(tool, path, refs)
            except (OSError, subprocess.SubprocessError):
                status = "probe-error"
        check(tool + ".auth", status, required=requested)
        if tool == "gh" and args.repo:
            repo_status = "blocked"
            if status == "ok":
                try:
                    visible = access.github(["repo", "view", args.repo, "--json", "nameWithOwner"], refs)
                    repo_status = "ok" if visible else "inaccessible"
                except (OSError, subprocess.SubprocessError):
                    repo_status = "probe-error"
            check("repository", repo_status, repository=args.repo)
    ready = all(not c["required"] or c["status"] == "ok" for c in checks)
    report = dict(schema=1, ready=ready, checks=checks)
    if args.command == "doctor" and not args.json:
        for c in checks:
            print(f"  {c['name']:<24} {c['status']:<17}", "" if c["required"] else "(optional)",
                  c.get("detail", c.get("path", "")))
        print("Ready for the selected requirements." if ready else "Resolve the required checks above.")
        report = None
    return report, 0 if ready else 1
