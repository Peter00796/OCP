"""Project-local task commands, backed by the Beads CLI (bd 1.3.4)."""

import json
import os
from pathlib import Path
import re
import subprocess


def add_parser(subparsers):
    task = subparsers.add_parser("task", help="manage the persistent project task board")
    task.add_argument("--actor", help="override OCP_MEMBER (ocp task --actor NAME claim ID)")
    commands = task.add_subparsers(dest="task_action", required=True)
    task.set_defaults(handler=run)
    commands.add_parser("init", help="initialize a local multi-writer Beads board")
    add = commands.add_parser("add", help="create a task and print its ID")
    add.add_argument("title", metavar="TITLE")
    add.add_argument("--after", metavar="ID", action="append", default=[],
                     help="wait for this task to finish (repeat for multiple prerequisites)")
    commands.add_parser("ready", help="list unassigned tasks with no active blockers")
    claim = commands.add_parser(
        "claim", help="atomically assign a task to this member",
        description="Claim by ID. Beads permits claiming a blocked task; use 'ocp task ready' "
                    "to choose unassigned work with no active blockers.",
    )
    claim.add_argument("id", metavar="ID")
    done = commands.add_parser("done", help="close a task")
    done.add_argument("id", metavar="ID")
    done.add_argument("--reason", help="record why the task is done")
    commands.add_parser("list", help="list all tasks, including closed ones")
    show = commands.add_parser("show", help="show task details")
    show.add_argument("id", metavar="ID")


def _task_id(value):
    # --deps is a comma-separated list supporting type:id and cross-project refs.
    # Accept task IDs (including hierarchical IDs) rather than passing bd expressions.
    if not re.fullmatch(r"[\w][\w.-]*", value):
        raise ValueError(f"expected one task ID, got {value!r}")
    return value


def _command(args):
    op = args.task_action
    if op == "add":
        cmd = ["create", "--type=task", "--silent", "--title", args.title]
        for dep in args.after:
            cmd.extend(["--deps", _task_id(dep)])
        return cmd
    if op == "ready":
        return ["ready", "--unassigned", "--limit=0"]
    if op == "list":
        return ["list", "--all", "--limit=0"]
    if op == "claim":
        return ["update", "--claim", "--", _task_id(args.id)]
    if op == "done":
        flags = [] if args.reason is None else ["--reason", args.reason]
        return ["close", *flags, "--", _task_id(args.id)]
    if op == "show":
        return ["show", "--", _task_id(args.id)]
    return ["init", "--server", "--server-host=127.0.0.1", "--stealth",
            "--non-interactive", "--init-if-missing", "--remote="]


def run(args):
    actor = args.actor if args.actor is not None else os.environ.get("OCP_MEMBER")
    if (args.actor is not None or args.task_action == "claim") and not (actor or "").strip():
        raise ValueError("set OCP_MEMBER or use ocp task --actor NAME claim ID")
    command = _command(args)
    root = Path(os.environ["OCP_PROJECT"])
    board = root / ".beads"
    env = os.environ.copy()
    # Resolve the board from the project, not a parent pane's bd overrides.
    for selector in ("BD_DB", "BEADS_DB", "BEADS_DOLT_DATA_DIR", "BEADS_DOLT_SERVER_MODE",
                     "BEADS_DOLT_SHARED_SERVER", "BEADS_DOLT_SERVER_SOCKET", "BEADS_DOLT_SERVER_HOST",
                     "BEADS_DOLT_SERVER_PORT", "BEADS_DOLT_PORT", "BEADS_DOLT_SERVER_DATABASE"):
        env.pop(selector, None)
    env["BEADS_DIR"] = str(board)
    bd = ["bd", "--actor", actor] if actor else ["bd"]
    init = args.task_action == "init"
    if not board.exists():
        if not init:
            raise ValueError(f"no task board at {board}; run ocp task init")
        # bd derives its SQL database name from the directory. Supply a valid
        # fallback before bd creates a partial workspace for an invalid name.
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,63}", root.name):
            command.extend(["--prefix", "ocp"])
        subprocess.run([*bd, *command], cwd=root, env=env, check=True)

    status = subprocess.run([*bd, "dolt", "show", "--json"], cwd=root, env=env,
                            check=True, stdout=subprocess.PIPE)
    if json.loads(status.stdout).get("embedded") is not False:
        raise ValueError(f"{board} is not a Dolt server board; OCP needs server mode for concurrent peers")
    if init:
        print(f"Task board: {board}")
        return 0
    return subprocess.run([*bd, *command], cwd=root, env=env).returncode
