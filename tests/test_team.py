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


if __name__ == "__main__":
    unittest.main()
