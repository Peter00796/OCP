"""Route OCP requests and board notifications through the project hcom roster."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys


BOARD_MESSAGE = ("Task board changed; check `ocp task ready`. "
                 "Claim available work, otherwise stay idle. No reply needed.")
NO_POLLING = ("Any reply will arrive in your session automatically and wake you, "
              "so end your turn now instead of sleeping or polling for it.")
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


def _has_identity():
    return any(os.environ.get(key) for key in ("OCP_MEMBER", "HCOM_PROCESS_ID", *SESSION_KEYS.values()))


def _member_tag(peers, base):
    return next(peer["tag"] for peer in peers if peer["base_name"] == base) if base else None


def send(args):
    import ocp_guests as guests

    caller = guests.me()
    if guests.GUEST.fullmatch(args.member):
        target = guests.find(args.member)
        if not target:
            raise ValueError(f"{args.member} has not joined this project's team")
        if caller:
            sender = caller["name"]
        elif _has_identity():
            peers = _live_peers()
            sender = _member_tag(peers, peer_sender(peers))
        else:
            sender = None
        guests.deliver(target, sender, args.text)
        print(f"Delivered to {args.member}'s session. {NO_POLLING}")
        return 0
    peers = _live_peers()
    recipient = _one_member(peers, args.member)["base_name"]
    text = args.text
    if caller:
        # hcom cannot address a guest, so tell the member how to answer.
        flags = ["--from", caller["name"]]
        text += f"\n\n(From OCP guest {caller['name']}; reply with `ocp send {caller['name']} '...'`, not hcom.)"
    else:
        flags = _sender_flags(peer_sender(peers))
    result = subprocess.run(["hcom", "send", "@" + recipient, *flags, "--intent", "request", "--", text])
    if result.returncode == 0 and (caller or _has_identity()):
        print(NO_POLLING)
    return result.returncode


def notify_board():
    """Best effort: a notification failure must never turn a saved task into a failed command."""
    import ocp_guests as guests

    label = None
    try:
        caller = guests.me()
        label = caller["name"] if caller else None
        directory = os.environ.get("HCOM_DIR")
        peers = _live_peers(timeout=5) if directory and Path(directory).is_dir() else []
        if peers:
            if caller:
                sender, flags = None, ["--from", caller["name"]]
            else:
                sender = peer_sender(peers)
                flags = _sender_flags(sender)
                label = _member_tag(peers, sender)
            targets = sorted({"@" + peer["base_name"] for peer in peers if peer["base_name"] != sender})
            if targets:
                subprocess.run(["hcom", "send", *targets, *flags, "--intent", "inform",
                                "--quiet", "--", BOARD_MESSAGE], check=True, timeout=5,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Task saved; live team notification not delivered: {exc}", file=sys.stderr)
    guests.notify(label, BOARD_MESSAGE)
