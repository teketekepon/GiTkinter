import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from git import Repo

from git_gui.model import Change, ChangeKind, GitRepository


class RepositoryDiffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(TemporaryDirectory()))
        repo = Repo.init(self.path, initial_branch="main")
        self.addCleanup(repo.close)
        with repo.config_writer() as config:
            config.set_value("user", "name", "PyGit Tests")
            config.set_value("user", "email", "pygit@example.invalid")
        self.git = repo.git
        self.repository = GitRepository.open(str(self.path))
        self.addCleanup(self.repository.close)

    def test_same_path_has_separate_staged_and_unstaged_diffs(self) -> None:
        path = "notes [1].txt"
        (self.path / path).write_text("base\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Initial commit")
        (self.path / path).write_text("staged\n", encoding="utf-8")
        self.repository.stage_all()
        (self.path / path).write_text("working tree\n", encoding="utf-8")

        staged, unstaged = self.repository.snapshot().changes
        self.assertEqual(staged, Change(ChangeKind.STAGED, "M", path))
        self.assertEqual(unstaged, Change(ChangeKind.UNSTAGED, "M", path))
        self.assertIn("+staged", self.repository.diff(staged))
        self.assertIn("-staged\n+working tree", self.repository.diff(unstaged))

    def test_rename_keeps_both_paths_and_the_working_tree_diff(self) -> None:
        old_path, new_path = "旧 ファイル.txt", "新 ファイル.txt"
        (self.path / old_path).write_text("base\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Initial commit")
        self.git.mv(old_path, new_path)
        (self.path / new_path).write_text("after rename\n", encoding="utf-8")

        staged, unstaged = self.repository.snapshot().changes
        self.assertEqual(staged, Change(ChangeKind.STAGED, "R", new_path, old_path))
        self.assertEqual(unstaged, Change(ChangeKind.UNSTAGED, "M", new_path))
        self.assertIn("similarity index 100%", self.repository.diff(staged))
        self.assertIn("+after rename", self.repository.diff(unstaged))

    def test_binary_diff_and_first_commit(self) -> None:
        path = "new binary.bin"
        (self.path / path).write_bytes(b"\0binary data")

        initial = self.repository.snapshot()
        self.assertFalse(initial.has_head)
        self.assertEqual(initial.branch, "main")
        self.assertEqual(initial.commits, ())
        self.assertIn("Binary files", self.repository.diff(initial.changes[0]))

        self.repository.stage_all()
        staged = self.repository.snapshot()
        self.assertTrue(staged.can_commit)
        self.assertIn("Binary files", self.repository.diff(staged.changes[0]))
