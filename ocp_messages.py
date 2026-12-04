"""Route OCP requests and board notifications through the project hcom roster."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys


BOARD_MESSAGE = ("Task board changed; check `ocp task ready`. "
                 "Claim available work, otherwise stay idle. No reply needed.")
SESSION_KEYS = {"claude": "CLAUDE_CODE_SESSION_ID", "opencode": "OPENCODE_SESSION_ID"}


def _live_peers(timeout=None):
    result = subprocess.run(["hcom", "list", "--json"], stdout=subprocess.PIPE,
                            text=True, check=True, timeout=timeout)
    rows = json.loads(result.stdout)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Invalid hcom roster; expected a list of agents")

    peers = []
    for row in rows:
        tag = row.get("tag")
        if not isinstance(tag, str) or not re.fullmatch(r"(claude|opencode)-[1-9][0-9]*", tag):
            continue
        if row.get("tool") != tag.partition("-")[0] or row.get("parent_name"):
            continue
        if row.get("status") not in ("active", "listening", "blocked"):
            continue
        name = row.get("base_name")
        if not isinstance(name, str) or "parent_name" not in row:
            raise ValueError("Invalid hcom agent record")
        # Remote base names end in :DEVICE; local hcom base names have no punctuation except _.
        if re.fullmatch(r"[a-z0-9_]+", name):
            peers.append(row)
    return peers


def _one_member(peers, member):
    matches = [peer for peer in peers if peer["tag"] == member]
    if len(matches) != 1:
        raise ValueError(f"Expected one live local top-level hcom agent for {member}; found {len(matches)}")
    return matches[0]


def peer_sender(peers=None):
    """Exact base name of this peer, None for an operator, or ValueError for an unverified claim."""
    member = os.environ.get("OCP_MEMBER")
    process = os.environ.get("HCOM_PROCESS_ID")
    sessions = {tool: os.environ.get(key) for tool, key in SESSION_KEYS.items()}
    if not (member or process or any(sessions.values())):
        return None
    if peers is None:
        peers = _live_peers()
    if member:
        peer = _one_member(peers, member)
    else:
        # Native shell tools can omit OCP_MEMBER as well as HCOM_PROCESS_ID.
        matches = [row for row in peers
                   if (sessions[row["tool"]] and sessions[row["tool"]] == row.get("session_id"))
                   or (process and process == _launch_id(row))]
        if not matches:
            return None
        if len(matches) != 1:
            raise ValueError("Conflicting hcom sender identities")
        peer = matches[0]
        member = peer["tag"]
    session_key = SESSION_KEYS[peer["tool"]]
    session = sessions[peer["tool"]]
    # A nested native session can inherit both the member tag and its parent's process ID.
    # Any present native ID must agree; a process match alone cannot override a conflict.
    if session and session != peer.get("session_id"):
        raise ValueError(f"{session_key} does not match {member}'s hcom session")
    if process and process != _launch_id(peer):
        raise ValueError(f"HCOM_PROCESS_ID does not match {member}'s hcom launch")
    if not session and any(sessions.values()):
        raise ValueError(f"The native session is not a {peer['tool']} session for {member}")
    if not session and not process:
        raise ValueError(f"Cannot verify {member}; missing {session_key} or HCOM_PROCESS_ID")
    if os.environ.get("HCOM_CLAUDE_ACTOR"):
        # hcom 0.7.31 supplies this capability for an in-process Claude subagent.
        raise ValueError(f"A Claude subagent cannot send as the top-level member {member}")
    return peer["base_name"]


def _launch_id(peer):
    context = peer.get("launch_context") or {}
    if not isinstance(context, dict):
        raise ValueError("Invalid hcom launch context")
    return context.get("process_id")


def _sender_flags(sender):
    return ["--name", sender] if sender else ["-b"]


def send(args):
    peers = _live_peers()
    recipient = _one_member(peers, args.member)["base_name"]
    sender = peer_sender(peers)
    return subprocess.run(["hcom", "send", "@" + recipient, *_sender_flags(sender),
                           "--intent", "request", "--", args.text]).returncode


def notify_board():
    """Best effort: a notification failure must never turn a saved task into a failed command."""
    try:
        directory = os.environ.get("HCOM_DIR")
        if not directory or not Path(directory).is_dir():
            return
        peers = _live_peers(timeout=5)
        if not peers:
            return
        sender = peer_sender(peers)
        targets = sorted({"@" + peer["base_name"] for peer in peers if peer["base_name"] != sender})
        if targets:
            subprocess.run(["hcom", "send", *targets, *_sender_flags(sender), "--intent", "inform",
                            "--quiet", "--", BOARD_MESSAGE], check=True, timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Task saved; live team notification not delivered: {exc}", file=sys.stderr)
