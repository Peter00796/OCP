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
        # The sender reads this right after sending; it should end its turn, not poll.
        self.assertIn("arrive in your session automatically", self.stdout.getvalue())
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
        with patch("ocp_guests._claude_sessions", return_value=[]), \
                self.assertRaisesRegex(ValueError, "offline"):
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

    def test_normal_session_that_starts_or_messages_teammates_joins_itself(self):
        self.inbox("a.sock")
        env = {**claude_env("uuid-a", self.base / "a.sock"), "XDG_STATE_HOME": str(self.base / "state")}
        with patch.dict(os.environ, env):
            ocp.ensure_joined()
            self.assertEqual(guests.me()["name"], "claude-g1")
            ocp.ensure_joined()  # already joined: nothing changes
            self.assertEqual([g["name"] for g in guests._records()], ["claude-g1"])
            self.assertEqual(ocp.joined_project(), self.base)
        with patch.dict(os.environ, {**claude_env("uuid-m", self.base / "a.sock"), "OCP_MEMBER": "claude-1"}):
            ocp.ensure_joined()  # members started by OCP are reached through hcom
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "uuid-x"}), \
                patch("sys.stderr", new_callable=io.StringIO) as stderr:
            ocp.ensure_joined()  # no inbox: warn, don't block the command
            self.assertIn("replies", stderr.getvalue())
        self.assertEqual([g["name"] for g in guests._records()], ["claude-g1"])

    def test_guest_names_are_valid_send_targets_but_not_attach_targets(self):
        self.assertEqual(ocp.parser().parse_args(["send", "claude-g1", "hi"]).member, "claude-g1")
        with self.assertRaises(ValueError):
            ocp.open_member(SimpleNamespace(member="claude-g1"))


class ManagerAttachTests(GuestTests.__base__):
    """The OCP terminal attaches sessions that were started normally, without typing into them."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="ocpm", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)
        env = patch.dict(os.environ, {"PATH": os.environ["PATH"], "OCP_PROJECT": str(self.base),
                                      "HCOM_DIR": str(self.base / "hcom"),
                                      "XDG_STATE_HOME": str(self.base / "state")}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.inboxes = {}
        self.claude = [
            {"kind": "interactive", "pid": 101, "sessionId": "aaaa1111-0000", "name": "Rleap",
             "status": "idle", "cwd": "/work/rleap"},
            {"kind": "interactive", "pid": 102, "sessionId": "aaaa2222-0000", "name": "lab",
             "status": "busy", "cwd": "/work/lab"},
            {"kind": "background", "sessionId": "bbbb0000-0000", "name": "finished"},
        ]
        self.opencode = [{"id": "ses_alpha111", "title": "Review", "parentID": None,
                          "location": {"directory": "/work/rleap"}, "time": {"updated": 1}},
                         {"id": "ses_child", "title": "subagent", "parentID": "ses_alpha111",
                          "location": {"directory": "/work/rleap"}, "time": {"updated": 1}}]
        self.calls = []
        # Both modules share subprocess.run, so one fake answers hcom, claude, lsof and opencode.
        runner = patch("subprocess.run", side_effect=self.native)
        runner.start()
        self.addCleanup(runner.stop)
        quiet = patch("sys.stdout", new_callable=io.StringIO)
        self.stdout = quiet.start()
        self.addCleanup(quiet.stop)

    def native(self, argv, **kwargs):
        self.calls.append(argv)
        if argv[0] == "hcom":
            return subprocess.CompletedProcess(argv, 0, "[]", "")
        if argv[:3] == ["claude", "agents", "--json"]:
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.claude), "")
        if argv[0] == "lsof":
            pid = int(argv[argv.index("-p") + 1])
            path = self.inboxes.get(pid)
            return subprocess.CompletedProcess(argv, 0, f"p{pid}\nf9\nn{path}\n" if path else "", "")
        if "session.list" in argv:
            return subprocess.CompletedProcess(argv, 0, json.dumps({"data": self.opencode}), "")
        if "session.get" in argv:
            sid = argv[argv.index("--param") + 1].partition("=")[2]
            found = [row for row in self.opencode if row["id"] == sid]
            return subprocess.CompletedProcess(argv, 0 if found else 1,
                                               json.dumps({"data": found[0]}) if found else "", "")
        return subprocess.CompletedProcess(argv, 0, json.dumps({"data": {"id": "msg_1"}}), "")

    def claude_inbox(self, pid, name):
        # Claude Code binds its inbox under a cc-socks directory.
        path = self.base / "cc-socks" / name
        path.parent.mkdir(exist_ok=True)
        inbox = Inbox(path)
        self.addCleanup(inbox.close)
        self.inboxes[pid] = str(path)
        return inbox

    def test_running_claude_session_is_attached_by_name_and_woken(self):
        inbox = self.claude_inbox(101, "a.sock")
        self.assertEqual(guests.attach("Rleap"), "claude-g1")
        self.assertEqual(guests.attach("aaaa1111"), "claude-g1")  # id prefix, same session
        messages.send(SimpleNamespace(member="claude-g1", text="please review"))
        notice, request = (line["message"]["content"] for line in inbox.wait(2))
        # One notice on first attach; Claude only acts for teammates once its user agrees.
        self.assertIn("claude-g1", notice)
        self.assertIn("ask your user", notice)
        self.assertIn("please review", request)
        self.assertEqual(len(inbox.lines), 2)

    def test_opencode_session_is_attached_by_id_prefix(self):
        self.assertEqual(guests.attach("ses_alpha"), "opencode-g1")
        notice = json.loads(self.calls[-1][self.calls[-1].index("--data") + 1])
        self.assertFalse(notice["resume"])  # learns its name without starting a turn
        self.assertIn("opencode-g1", notice["text"])
        messages.send(SimpleNamespace(member="opencode-g1", text="run the tests"))
        self.assertIn("sessionID=ses_alpha111", self.calls[-1])
        self.assertTrue(json.loads(self.calls[-1][self.calls[-1].index("--data") + 1])["resume"])

    def test_unknown_ambiguous_and_finished_sessions_are_refused(self):
        for ident, error in (("nothing", "No running"), ("aaaa", "matches 2"),
                             ("finished", "No running"), ("ses_child", "No running")):
            with self.subTest(ident=ident), self.assertRaisesRegex(ValueError, error):
                guests.attach(ident)

    def test_restarted_claude_session_is_found_again(self):
        self.claude_inbox(101, "a.sock")
        guests.attach("Rleap")
        self.inboxes.pop(101)
        (self.base / "cc-socks" / "a.sock").unlink()
        self.claude[0]["pid"] = 303  # resumed under a new process
        inbox = self.claude_inbox(303, "b.sock")
        messages.send(SimpleNamespace(member="claude-g1", text="still there?"))
        self.assertIn("still there?", inbox.wait(1)[-1]["message"]["content"])
        self.assertEqual(guests.find("claude-g1")["socket"], str(self.base / "cc-socks" / "b.sock"))

    def test_attached_session_uses_the_team_from_its_own_shell(self):
        self.claude_inbox(101, "a.sock")
        ocp.attach_session(SimpleNamespace(target="Rleap"))
        with patch.dict(os.environ, CLAUDE_CODE_SESSION_ID="aaaa1111-0000", OCP_PROJECT=""):
            self.assertEqual(ocp.joined_project(), self.base)
            self.assertEqual(guests.me()["name"], "claude-g1")

    def test_listing_shows_attachable_sessions_and_marks_attached_ones(self):
        self.claude_inbox(101, "a.sock")
        guests.attach("Rleap")
        listing = guests.listing(members=set())
        self.assertIn("Rleap", listing)
        self.assertIn("claude-g1", listing)
        self.assertIn("ses_alpha111", listing)
        self.assertNotIn("ses_child", listing)
        self.assertNotIn("finished", listing)
        self.assertNotIn("lab", guests.listing(members={"aaaa2222-0000"}))

    def test_open_window_command_and_old_attach_spelling(self):
        args = ocp.parser().parse_args(["open", "claude-1"])
        self.assertEqual(args.member, "claude-1")
        self.assertIs(ocp.parser().parse_args(["attach", "claude-1"]).handler, ocp.attach)


if __name__ == "__main__":
    unittest.main()
