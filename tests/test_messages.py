import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import ocp_messages as messages


def agent(tag, base, **fields):
    return {"tag": tag, "name": f"{tag}-{base}", "base_name": base,
            "tool": tag.partition("-")[0], "parent_name": None, "status": "active",
            "session_id": f"session_{base}", "launch_context": {"process_id": f"process_{base}"},
            **fields}


class MessageTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = patch.dict(os.environ, {"HCOM_DIR": home.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.roster = [agent("claude-1", "pine", status="blocked"),
                       agent("claude-1", "child", parent_name="pine"),
                       agent("opencode-1", "elm", status="listening"),
                       agent("claude-10", "oak"), agent("opencode-2", "dead", status="inactive"),
                       agent("claude-1", "mirror:BOXE"), agent("claude-1", "fake", tool="adhoc"),
                       agent("other", "visitor", tool="claude")]
        runner = patch("ocp_messages.subprocess.run", side_effect=self.hcom)
        self.run = runner.start()
        self.addCleanup(runner.stop)
        self.sent = []

    def hcom(self, argv, **kwargs):
        if argv == ["hcom", "list", "--json"]:
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.roster))
        self.assertEqual(argv[:2], ["hcom", "send"])
        self.sent.append(argv[2:])
        return subprocess.CompletedProcess(argv, 0)

    def send(self, member="claude-1"):
        return messages.send(SimpleNamespace(member=member, text="literal @all $(whoami)"))

    def test_operator_and_recipients(self):
        self.assertEqual(self.send(), 0)
        self.assertEqual(self.sent, [["@pine", "-b", "--intent", "request", "--", "literal @all $(whoami)"]])
        self.roster.append(agent("claude-1", "birch"))
        for member, count in (("claude-1", 2), ("opencode-2", 0)):
            with self.subTest(member=member), self.assertRaisesRegex(ValueError, f"found {count}"):
                self.send(member)
        self.assertEqual(len(self.sent), 1)

    def test_senders_verified_by_own_native_id_or_process(self):
        for member, sender, recipient, evidence in (
            ("opencode-1", "elm", "claude-1", {"OPENCODE_SESSION_ID": "session_elm"}),
            ("claude-1", "pine", "opencode-1", {"CLAUDE_CODE_SESSION_ID": "session_pine"}),
            ("claude-1", "pine", "opencode-1", {"HCOM_PROCESS_ID": "process_pine"}),
        ):
            with self.subTest(evidence=evidence), patch.dict(os.environ, OCP_MEMBER=member, **evidence):
                self.assertEqual(self.send(recipient), 0)
                self.assertEqual(self.sent[-1][1:3], ["--name", sender])

    def test_native_session_without_member_env(self):
        with patch.dict(os.environ, OPENCODE_SESSION_ID="session_elm"):
            self.send()
            self.assertEqual(self.sent[-1][1:3], ["--name", "elm"])
        with patch.dict(os.environ, OPENCODE_SESSION_ID="ses_nonparticipant"):
            self.send()
            self.assertEqual(self.sent[-1][1], "-b")

    def test_conflicting_or_absent_evidence_never_sends(self):
        for evidence in ({}, {"HCOM_NAME": "elm"}, {"OPENCODE_SESSION_ID": "session_pine"},
                         {"HCOM_PROCESS_ID": "process_elm", "OPENCODE_SESSION_ID": "ses_unrelated"},
                         {"HCOM_PROCESS_ID": "process_pine", "OPENCODE_SESSION_ID": "session_elm"},
                         {"HCOM_PROCESS_ID": "process_elm", "CLAUDE_CODE_SESSION_ID": "session_pine"}):
            with self.subTest(evidence=evidence), patch.dict(os.environ, OCP_MEMBER="opencode-1", **evidence):
                with self.assertRaises(ValueError):
                    self.send()
        with patch.dict(os.environ, OCP_MEMBER="claude-1", HCOM_PROCESS_ID="process_pine",
                        HCOM_CLAUDE_ACTOR="child capability"), self.assertRaises(ValueError):
            self.send("opencode-1")
        self.assertFalse(self.sent)

    def test_notification_uses_explicit_live_recipients_and_excludes_sender(self):
        with patch.dict(os.environ, OCP_MEMBER="opencode-1", OPENCODE_SESSION_ID="session_elm"):
            messages.notify_board()
        self.assertEqual(self.sent[-1], ["@oak", "@pine", "--name", "elm", "--intent", "inform",
                                         "--quiet", "--", messages.BOARD_MESSAGE])
        messages.notify_board()
        self.assertEqual(self.sent[-1][:4], ["@elm", "@oak", "@pine", "-b"])

    def test_empty_notification_never_broadcasts(self):
        self.roster = [agent("opencode-1", "elm")]
        with patch.dict(os.environ, OCP_MEMBER="opencode-1", OPENCODE_SESSION_ID="session_elm"):
            messages.notify_board()
        self.roster = []
        messages.notify_board()
        self.assertFalse(self.sent)

    def test_notification_failures_do_not_escape(self):
        invalid = subprocess.CompletedProcess([], 0, "invalid json")
        for error in (FileNotFoundError("missing hcom"), subprocess.TimeoutExpired("hcom", 5),
                      subprocess.CalledProcessError(1, "hcom"), invalid):
            with self.subTest(error=error), patch("sys.stderr", new_callable=io.StringIO) as stderr:
                self.run.side_effect = [error]
                messages.notify_board()
                self.assertIn("Task saved", stderr.getvalue())
        self.assertFalse(self.sent)


@unittest.skipUnless(shutil.which("hcom"), "integration requires hcom 0.7.31")
class HcomIntegrationTests(unittest.TestCase):
    def test_routing_and_operator_reply_in_private_roster(self):
        with tempfile.TemporaryDirectory() as home:
            directory = Path(home) / "hcom"
            env = {"HOME": home, "PATH": os.environ["PATH"], "HCOM_DIR": str(directory)}
            with patch.dict(os.environ, env, clear=True):
                self.assertEqual(self.hcom("list", "--json"), "[]")
                # Give the real hcom executable a root, a same-tag child, and an OpenCode peer.
                db = sqlite3.connect(directory / "hcom.db")
                try:
                    db.executemany("""INSERT INTO instances
                        (name, tag, parent_name, tool, session_id, created_at, status_time, last_seen)
                        VALUES (?, ?, ?, ?, ?, unixepoch(), unixepoch(), unixepoch())""", [
                            ("pine", "claude-1", None, "claude", "claude-fixture"),
                            ("child", "claude-1", "pine", "claude", None),
                            ("elm", "opencode-1", None, "opencode", "ses_fixture"),
                        ])
                    db.commit()
                finally:
                    db.close()
                request = SimpleNamespace(member="claude-1", text="peer request")
                with patch.dict(os.environ, OCP_MEMBER="opencode-1", OPENCODE_SESSION_ID="ses_fixture"):
                    self.assertEqual(messages.send(request), 0)
                    messages.notify_board()
                notified = json.loads(self.hcom("events", "--type", "message", "--intent", "inform", "--full"))
                self.assertEqual(notified["data"]["delivered_to"], ["pine"])
                peer_event = json.loads(self.hcom("events", "--type", "message", "--intent", "request", "--full"))
                self.assertEqual(peer_event["data"]["delivered_to"], ["pine"])
                self.assertEqual(peer_event["data"]["from"], "elm")
                request.text = "operator request"
                self.assertEqual(messages.send(request), 0)
                prompt = json.loads(self.hcom("events", "--type", "message", "--from", "bigboss"))
                self.assertEqual(prompt["data"]["text"], request.text)
                self.hcom("send", "@bigboss", "--name", "pine", "--intent", "inform", "--", "checked")
                reply = json.loads(self.hcom("events", "--type", "message", "--mention", "bigboss"))
                self.assertEqual(reply["data"]["text"], "checked")

    def hcom(self, *args):
        return subprocess.check_output(["hcom", *args], text=True, timeout=10).strip()


if __name__ == "__main__":
    unittest.main()
