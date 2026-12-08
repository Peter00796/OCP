import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import ocp
import ocp_guests as guests
import ocp_messages as messages


def claude_env(session, sock):
    return {"CLAUDE_CODE_SESSION_ID": session, "CLAUDE_CODE_MESSAGING_SOCKET": str(sock)}


class Inbox:
    """A stand-in for a Claude Code session's inbox socket."""

    def __init__(self, path):
        self.lines = []
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(path))
        self.server.listen()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        while True:
            try:
                connection, _ = self.server.accept()
            except OSError:
                return
            with connection:
                data = b""
                while chunk := connection.recv(65536):
                    data += chunk
                self.lines += [json.loads(line) for line in data.decode().splitlines() if line]

    def wait(self, count):
        for _ in range(200):
            if len(self.lines) >= count:
                return self.lines
            threading.Event().wait(0.01)
        raise AssertionError(f"expected {count} deliveries, got {self.lines}")

    def close(self):
        self.server.close()


class GuestTests(unittest.TestCase):
    def setUp(self):
        # Unix socket paths are short on macOS, so keep the fixture near /tmp.
        self.base = Path(tempfile.mkdtemp(prefix="ocpg", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)
        env = patch.dict(os.environ, {"PATH": os.environ["PATH"], "OCP_PROJECT": str(self.base),
                                      "HCOM_DIR": str(self.base / "hcom")}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.roster = []
        self.sent = []
        hcom = patch("ocp_messages.subprocess.run", side_effect=self.hcom)
        hcom.start()
        self.addCleanup(hcom.stop)
        quiet = patch("sys.stdout", new_callable=io.StringIO)
        self.stdout = quiet.start()
        self.addCleanup(quiet.stop)

    def hcom(self, argv, **kwargs):
        if argv == ["hcom", "list", "--json"]:
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.roster))
        self.sent.append(argv[2:])
        return subprocess.CompletedProcess(argv, 0)

    def inbox(self, name):
        inbox = Inbox(self.base / name)
        self.addCleanup(inbox.close)
        return inbox

    def join(self, **env):
        with patch.dict(os.environ, env):
            return guests.join(SimpleNamespace())

    def test_existing_claude_session_joins_and_is_woken_in_place(self):
        inbox = self.inbox("a.sock")
        self.assertEqual(self.join(**claude_env("uuid-a", self.base / "a.sock")), "claude-g1")
        # Rejoining after a restart keeps the name and picks up the new socket.
        self.inbox("b.sock")
        self.assertEqual(self.join(**claude_env("uuid-a", self.base / "b.sock")), "claude-g1")
        self.assertEqual(guests.find("claude-g1")["socket"], str(self.base / "b.sock"))
        self.assertEqual(self.join(**claude_env("uuid-b", self.base / "a.sock")), "claude-g2")
        self.assertEqual(messages.send(SimpleNamespace(member="claude-g2", text="literal $(whoami)")), 0)
        frame = inbox.wait(1)[0]
        self.assertEqual((frame["type"], frame["message"]["role"]), ("user", "user"))
        self.assertIn("literal $(whoami)", frame["message"]["content"])
        self.assertFalse(self.sent)  # guests are reached without hcom

    def test_join_is_refused_outside_a_session_and_inside_members(self):
        for env in ({}, {"OCP_MEMBER": "claude-1", **claude_env("u", self.base / "x.sock")},
                    {"OPENCODE_SESSION_ID": "ses_x", **claude_env("u", self.base / "x.sock")}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                self.join(**env)
        with self.assertRaisesRegex(ValueError, "socket"):
            self.join(CLAUDE_CODE_SESSION_ID="uuid-a")

    def test_existing_opencode_session_is_reached_through_the_shared_service(self):
        calls = []

        def opencode(argv, **kwargs):
            calls.append(argv)
            if "session.get" in argv:
                return subprocess.CompletedProcess(argv, 0, json.dumps({"data": {"id": "ses_live"}}), "")
            return subprocess.CompletedProcess(argv, 0, json.dumps({"data": {"id": "msg_1"}}), "")

        with patch("ocp_guests.subprocess.run", side_effect=opencode):
            self.assertEqual(self.join(OPENCODE_SESSION_ID="ses_live"), "opencode-g1")
            self.assertEqual(messages.send(SimpleNamespace(member="opencode-g1", text="review it")), 0)
        command = calls[-1]
        self.assertEqual(command[:5], ["opencode", "api", "session.synthetic", "--param", "sessionID=ses_live"])
        body = json.loads(command[command.index("--data") + 1])
        self.assertTrue(body["resume"])
        self.assertIn("review it", body["text"])
        missing = subprocess.CompletedProcess([], 1, "", "not found")
        with patch("ocp_guests.subprocess.run", return_value=missing), \
                self.assertRaisesRegex(ValueError, "shared OpenCode service"):
            self.join(OPENCODE_SESSION_ID="ses_private")

    def test_guest_reaches_members_through_hcom_with_a_reply_route(self):
        self.inbox("a.sock")
        self.join(**claude_env("uuid-a", self.base / "a.sock"))
        self.roster = [{"tag": "opencode-1", "name": "opencode-1-elm", "base_name": "elm",
                        "tool": "opencode", "parent_name": None, "status": "listening",
                        "session_id": "ses_elm"}]
        with patch.dict(os.environ, claude_env("uuid-a", self.base / "a.sock")):
            self.assertEqual(messages.send(SimpleNamespace(member="opencode-1", text="please review")), 0)
        target, *flags = self.sent[-1]
        self.assertEqual(target, "@elm")
        self.assertEqual(flags[:2], ["--from", "claude-g1"])
        self.assertTrue(flags[-1].startswith("please review"))
        self.assertIn("ocp send claude-g1", flags[-1])

    def test_member_reply_to_a_guest_names_the_member(self):
        inbox = self.inbox("a.sock")
        self.join(**claude_env("uuid-a", self.base / "a.sock"))
        self.roster = [{"tag": "opencode-1", "name": "opencode-1-elm", "base_name": "elm",
                        "tool": "opencode", "parent_name": None, "status": "listening",
                        "session_id": "ses_elm"}]
        with patch.dict(os.environ, OCP_MEMBER="opencode-1", OPENCODE_SESSION_ID="ses_elm"):
            messages.send(SimpleNamespace(member="claude-g1", text="done"))
        self.assertIn("ocp send opencode-1", inbox.wait(1)[0]["message"]["content"])

    def test_closed_claude_session_is_reported_offline(self):
        inbox = self.inbox("a.sock")
        self.join(**claude_env("uuid-a", self.base / "a.sock"))
        inbox.close()
        (self.base / "a.sock").unlink()
        with self.assertRaisesRegex(ValueError, "offline.*ocp join"):
            messages.send(SimpleNamespace(member="claude-g1", text="hello"))

    def test_board_changes_reach_guests_but_not_the_one_who_made_them(self):
        first, second = self.inbox("a.sock"), self.inbox("b.sock")
        self.join(**claude_env("uuid-a", self.base / "a.sock"))
        self.join(**claude_env("uuid-b", self.base / "b.sock"))
        (self.base / "hcom").mkdir()
        with patch.dict(os.environ, claude_env("uuid-a", self.base / "a.sock")):
            messages.notify_board()
        self.assertIn("ocp task ready", second.wait(1)[0]["message"]["content"])
        self.assertFalse(first.lines)

    def test_guest_leaves_and_claims_tasks_under_its_name(self):
        self.inbox("a.sock")
        self.join(**claude_env("uuid-a", self.base / "a.sock"))
        with patch.dict(os.environ, claude_env("uuid-a", self.base / "a.sock")):
            self.assertEqual(guests.me()["name"], "claude-g1")
            guests.leave(SimpleNamespace(name=None))
        self.assertIsNone(guests.find("claude-g1"))

    def test_joined_session_keeps_its_team_without_a_project_flag(self):
        self.inbox("a.sock")
        env = {**claude_env("uuid-a", self.base / "a.sock"), "XDG_STATE_HOME": str(self.base / "state")}
        with patch.dict(os.environ, env):
            self.assertIsNone(ocp.joined_project())
            ocp.join(SimpleNamespace())
            self.assertEqual(ocp.joined_project(), self.base)
            ocp.leave(SimpleNamespace(name=None))
            self.assertIsNone(ocp.joined_project())

    def test_guest_names_are_valid_send_targets_but_not_attach_targets(self):
        self.assertEqual(ocp.parser().parse_args(["send", "claude-g1", "hi"]).member, "claude-g1")
        with self.assertRaises(ValueError):
            ocp.attach(SimpleNamespace(member="claude-g1"))


if __name__ == "__main__":
    unittest.main()
