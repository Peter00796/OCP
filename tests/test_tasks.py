import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from ocp_tasks import add_parser


def task_args(*words):
    parser = argparse.ArgumentParser(prog="ocp")
    add_parser(parser.add_subparsers(required=True))
    return parser.parse_args(["task", *words])


class TaskInputTests(unittest.TestCase):
    def test_claim_requires_a_distinct_identity(self):
        with mock.patch.dict(os.environ, {"OCP_MEMBER": ""}):
            args = task_args("claim", "demo-41")
            with self.assertRaisesRegex(ValueError, "OCP_MEMBER.*--actor|--actor.*OCP_MEMBER"):
                args.handler(args)

    def test_after_expects_one_id_not_bd_dependency_syntax(self):
        for edge in ("blocks:demo-42", "demo-42,demo-43", ""):
            with self.subTest(edge=edge):
                args = task_args("add", "dependent", "--after", edge)
                with self.assertRaisesRegex(ValueError, "ID"):
                    args.handler(args)


@unittest.skipUnless(all(shutil.which(exe) for exe in ("git", "bd", "dolt")),
                     "integration requires git, bd and dolt")
class BoardIntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "demo"
        self.home = self.root / "home"
        self.repo.mkdir()
        self.home.mkdir()
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"],
                    "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                    "PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1"}
        self.call("git", "init", "-q")
        self.call("git", "config", "user.name", "board tester")
        self.call("git", "config", "user.email", "board@example.invalid")
        self.call("dolt", "config", "--global", "--add", "user.name", "board tester")
        self.call("dolt", "config", "--global", "--add", "user.email", "board@example.invalid")
        self.addCleanup(self.stop_server)

    def call(self, *argv, cwd=None, extra_env=None, ok=True):
        result = subprocess.run(argv, cwd=cwd or self.repo, env={**self.env, **(extra_env or {})},
                                text=True, capture_output=True, timeout=90)
        if ok:
            self.assertEqual(result.returncode, 0, f"{argv}: {result.stdout}\n{result.stderr}")
        return result

    def task(self, *args, **kwargs):
        return self.call(sys.executable, "-m", "ocp", "task", *args, **kwargs)

    def stop_server(self):
        if (self.repo / ".beads" / "dolt").exists():
            self.call("bd", "dolt", "stop", ok=False)

    def test_peer_workflow(self):
        self.call("git", "commit", "-qm", "fixture", "--allow-empty")
        peer = self.root / "review checkout"
        self.call("git", "worktree", "add", "--detach", str(peer))
        subdir = peer / "nested"
        subdir.mkdir()
        before = self.call("git", "rev-parse", "HEAD").stdout
        self.task("init", cwd=subdir)
        config = json.loads(self.call("bd", "dolt", "show", "--json").stdout)
        self.assertIs(config["embedded"], False)
        self.assertIs(config["shared_server"], False)
        self.assertTrue((self.repo / ".beads" / "dolt").is_dir())
        self.assertFalse((peer / ".beads").exists())
        self.assertEqual(before, self.call("git", "rev-parse", "HEAD").stdout)

        setup = self.task("add", "Build $(touch INJECTED)").stdout.strip()
        audit = self.task("add", "Review fixture", cwd=subdir).stdout.strip()
        assigned = self.call("bd", "create", "Reserved review", "--silent", "--assignee", "reviewer").stdout.strip()
        follow = self.task("add", "Ship fixture", "--after", setup, "--after", audit).stdout.strip()
        self.assertFalse((self.repo / "INJECTED").exists())
        self.assertNotEqual(self.task("add", "Orphan", "--after", "demo-unknown", ok=False).returncode, 0)
        self.assertNotIn("Orphan", self.task("list").stdout)
        # A pane can change directory; OCP_PROJECT still selects its board.
        ready = self.task("ready", cwd=self.home, extra_env={"OCP_PROJECT": str(self.repo)}).stdout
        self.assertIn(setup, ready)
        self.assertIn(audit, ready)
        self.assertNotIn(follow, ready)
        self.assertNotIn(assigned, ready)
        self.assertNotEqual(self.task("done", follow, ok=False).returncode, 0)

        def claim(actor):
            return self.task("claim", setup, cwd=subdir, extra_env={"OCP_MEMBER": actor}, ok=False)

        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(claim, ("alice", "bob")))
        winners = [name for name, result in zip(("alice", "bob"), claims) if result.returncode == 0]
        self.assertEqual(len(winners), 1, claims)
        loser = "bob" if winners[0] == "alice" else "alice"
        denied = claim(loser)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("already claimed", denied.stderr)
        self.assertEqual(claim(winners[0]).returncode, 0)  # idempotent retry by same member
        denied_close = self.task("--actor", loser, "done", setup, extra_env={"OCP_MEMBER": winners[0]}, ok=False)
        self.assertNotEqual(denied_close.returncode, 0)
        self.assertIn(f'assignee is "{winners[0]}", actor is "{loser}"', denied_close.stderr)
        issue = json.loads(self.call("bd", "show", setup, "--json").stdout)[0]
        self.assertEqual((issue["assignee"], issue["status"]), (winners[0], "in_progress"))
        self.task("--actor", winners[0], "done", setup, "--reason", "Reviewed, merged")
        self.assertNotIn(follow, self.task("ready").stdout)
        self.task("done", audit, extra_env={"OCP_MEMBER": "reviewer"}, cwd=peer)
        self.assertIn(follow, self.task("ready").stdout)
        self.assertIn(setup, self.task("list").stdout)  # includes completed tasks
        self.task("init")  # a second init keeps the board
        self.stop_server()
        issue = json.loads(self.call("bd", "show", setup, "--json").stdout)[0]
        self.assertEqual(issue["close_reason"], "Reviewed, merged")
        self.assertIn(follow, self.task("list", cwd=peer).stdout)

    def test_existing_embedded_board_is_preserved(self):
        self.call("bd", "init", "--stealth", "--non-interactive", "--remote=")
        issue = self.call("bd", "create", "Keep existing data", "--silent").stdout.strip()
        meta = self.repo / ".beads" / "metadata.json"
        before = meta.read_bytes()
        result = self.task("init", extra_env={"BEADS_DOLT_SERVER_MODE": "1"}, ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("server", result.stderr)
        self.assertEqual(meta.read_bytes(), before)
        self.assertIn(issue, self.call("bd", "list").stdout)

    def test_project_names_with_spaces_and_non_ascii_text(self):
        new_root = self.root / "Ada's 研究"
        self.repo.rename(new_root)
        self.repo = new_root
        unrelated = self.root / "unrelated board"
        self.task("init", extra_env={"BEADS_DIR": str(unrelated),
                                     "BEADS_DOLT_DATA_DIR": str(unrelated / "dolt")})
        self.assertFalse(unrelated.exists())
        task_id = self.call("bd", "create", "Review API", "--silent").stdout.strip()
        shown = self.task("show", task_id, extra_env={"BEADS_DOLT_SERVER_DATABASE": "notthisboard"})
        self.assertIn(task_id, shown.stdout)


if __name__ == "__main__":
    unittest.main()
