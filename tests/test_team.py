import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import ocp


class TeamTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ocp team '")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.repo = self.base / "project"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("-c", "user.name=OCP", "-c", "user.email=test@example.org",
                 "commit", "-q", "--allow-empty", "-m", "base")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, *args], text=True)

    def test_linked_checkouts_share_team_but_keep_working_directory(self):
        linked = self.base / "linked"
        self.git("worktree", "add", "-q", "-b", "linked", str(linked))
        self.assertEqual(ocp.project_root(linked), self.repo)
        self.assertEqual(ocp.project_root(self.repo), self.repo)

    def test_opencode_keeps_adapter_loaded_and_preserves_caller_settings(self):
        settings = {"model": "provider/model", "experimental": {"other": True}}
        with patch.dict(os.environ, {"OPENCODE_CONFIG_CONTENT": json.dumps(settings)}):
            self.assertEqual(json.loads(ocp.opencode_config()),
                             {"model": "provider/model", "experimental": {
                                 "other": True, "location_idle_timeout": False}})

    def test_optional_workspace_reused_without_resetting_edits(self):
        state = self.base / "state"
        state.mkdir()
        path = ocp.member_worktree(self.repo, state, "opencode-1")
        (path / "unfinished").write_text("keep")
        self.assertEqual(ocp.member_worktree(self.repo, state, "opencode-1"), path)
        self.assertEqual((path / "unfinished").read_text(), "keep")
        self.assertEqual(ocp.project_root(path), self.repo)

    def test_refuses_unrelated_existing_checkout(self):
        state = self.base / "state"
        target = state / "worktrees" / "claude-1"
        target.mkdir(parents=True)
        (target / "unrelated").write_text("keep")
        with self.assertRaises(ValueError):
            ocp.member_worktree(self.repo, state, "claude-1")

    def test_member_branch_starts_at_invoking_checkout_commit(self):
        feature = self.base / "feature"
        self.git("worktree", "add", "-qb", "feature", str(feature))
        self.git("-C", str(feature), "-c", "user.name=OCP", "-c", "user.email=test@example.org",
                 "commit", "-qm", "on feature", "--allow-empty")
        state = self.base / "state"
        path = ocp.member_worktree(feature, state, "claude-1")
        self.assertEqual(self.git("-C", str(path), "rev-parse", "HEAD"),
                         self.git("-C", str(feature), "rev-parse", "HEAD"))
        self.assertEqual(ocp.member_worktree(feature, state, "claude-1"), path)

    def test_retry_after_exit_keeps_worktree_even_without_flags(self):
        state = self.base / "state"
        state.mkdir()
        path = ocp.launch_directory(self.repo, state, "claude-1", True)
        self.assertEqual(ocp.launch_directory(self.repo, state, "claude-1", False), path)


class ModelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)

    def start_args(self, *words):
        return ocp.parser().parse_args(["start", *words])

    def test_each_new_member_can_have_its_own_model(self):
        args = self.start_args("--opencode", "2", "--model", "opencode-1=openai/gpt-6.1-sol#high",
                               "--model", "claude-1=opus")
        self.assertEqual(ocp.requested_models(args, ["claude-1", "opencode-1", "opencode-2"]),
                         {"opencode-1": "openai/gpt-6.1-sol#high", "claude-1": "opus"})

    def test_rejects_malformed_or_unrequested_choices(self):
        for value in ("opencode-1", "opencode-1=gpt-6.1-sol", "opencode-1=a/b c", "other-1=a/b"):
            with self.subTest(value=value), self.assertRaises(SystemExit), \
                    patch("sys.stderr"):
                self.start_args("--model", value)
        with self.assertRaisesRegex(ValueError, "--opencode 2"):
            ocp.requested_models(self.start_args("--model", "opencode-2=a/b"),
                                 ["claude-1", "opencode-1"])
        with self.assertRaisesRegex(ValueError, "twice"):
            ocp.requested_models(self.start_args("--model", "claude-1=opus", "--model",
                                                 "claude-1=sonnet"), ["claude-1"])

    def test_restart_keeps_model_until_reset(self):
        self.assertEqual(ocp.launch_model(self.state, "opencode-2", "openai/gpt-6.1-sol"),
                         "openai/gpt-6.1-sol")
        self.assertEqual(ocp.launch_model(self.state, "opencode-2", None), "openai/gpt-6.1-sol")
        self.assertIsNone(ocp.launch_model(self.state, "opencode-2", "default"))
        self.assertIsNone(ocp.launch_model(self.state, "opencode-2", None))

    def test_unknown_opencode_model_is_reported_before_launch(self):
        listing = subprocess.CompletedProcess([], 0, "openai/gpt-6.1-sol\nanthropic/claude-sonnet-5-5\n", "")
        with patch("ocp.subprocess.run", return_value=listing):
            ocp.check_opencode_model(self.state, "openai/gpt-6.1-sol#high")
            with self.assertRaisesRegex(ValueError, "opencode models"):
                ocp.check_opencode_model(self.state, "openai/gpt-typo")

    def test_model_is_passed_to_the_native_client(self):
        env = {"OCP_PROJECT": str(self.state), "HCOM_DIR": str(self.state / "hcom"), "PATH": "/bin"}
        with patch.dict(os.environ, env, clear=True), patch("ocp.shutil.which", return_value="/bin/hcom"), \
                patch("ocp.subprocess.run") as run, patch("ocp.running", return_value=True), \
                patch("ocp.time.sleep"), patch("builtins.print"):
            run.return_value.returncode = 0
            ocp.launch("opencode-2", self.state, "openai/gpt-6.1-sol#high")
            command = run.call_args.args[0]
            self.assertEqual(command[-2:], ["--model", "openai/gpt-6.1-sol#high"])
            # A member started from inside a Claude Code or OpenCode session must not
            # inherit that session's identity (or Claude Code's nested-launch guard).
            hcom = command.index("/bin/hcom")
            for name in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_MESSAGING_SOCKET",
                         "OPENCODE_SESSION_ID"):
                self.assertIn(name, command[:hcom])
            self.assertEqual(command[command.index("env"):][:2], ["env", "-u"])


if __name__ == "__main__":
    unittest.main()
