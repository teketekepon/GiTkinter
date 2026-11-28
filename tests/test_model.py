import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from git import Repo
from git.exc import GitCommandError

from gitkinter.model import Change, ChangeKind, GitRepository, RefKind


class RepositoryDiffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(TemporaryDirectory()))
        repo = Repo.init(self.path, initial_branch="main")
        self.addCleanup(repo.close)
        with repo.config_writer() as config:
            config.set_value("user", "name", "GiTkinter Tests")
            config.set_value("user", "email", "gitkinter@example.invalid")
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

    def test_stage_selected_changes_handles_modified_untracked_deleted_and_special_paths(self) -> None:
        modified = "file [1].txt"
        deleted = "to delete.txt"
        untracked = "new file.txt"
        untouched = "keep unstaged.txt"
        (self.path / modified).write_text("v1\n", encoding="utf-8")
        (self.path / deleted).write_text("bye\n", encoding="utf-8")
        (self.path / untouched).write_text("stay\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Initial commit")

        (self.path / modified).write_text("v2\n", encoding="utf-8")
        (self.path / deleted).unlink()
        (self.path / untracked).write_text("hello\n", encoding="utf-8")
        (self.path / untouched).write_text("edited\n", encoding="utf-8")

        before = self.repository.snapshot().changes
        targets = [c for c in before if c.path in {modified, deleted, untracked}]
        self.assertEqual(len(targets), 3)

        self.repository.stage_changes(targets)
        after = self.repository.snapshot()
        staged_paths = {c.path for c in after.changes if c.kind is ChangeKind.STAGED}
        unstaged_paths = {c.path for c in after.changes if c.kind is ChangeKind.UNSTAGED}
        self.assertEqual(staged_paths, {modified, deleted, untracked})
        self.assertEqual(unstaged_paths, {untouched})

    def test_unstage_selected_changes_preserves_working_tree_and_handles_renames(self) -> None:
        mixed = "notes [2].txt"
        old_name, new_name = "old name.txt", "new name.txt"
        keep_staged = "stay staged.txt"
        (self.path / mixed).write_text("base\n", encoding="utf-8")
        (self.path / old_name).write_text("rename me\n", encoding="utf-8")
        (self.path / keep_staged).write_text("k1\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Initial commit")

        (self.path / mixed).write_text("staged\n", encoding="utf-8")
        (self.path / keep_staged).write_text("k2\n", encoding="utf-8")
        self.git.mv(old_name, new_name)
        self.repository.stage_all()
        (self.path / mixed).write_text("working tree\n", encoding="utf-8")

        staged_changes = [
            c for c in self.repository.snapshot().changes
            if c.kind is ChangeKind.STAGED and c.path in {mixed, new_name}
        ]
        self.assertEqual(len(staged_changes), 2)

        self.repository.unstage_changes(staged_changes)
        after = self.repository.snapshot()
        staged_paths = {c.path for c in after.changes if c.kind is ChangeKind.STAGED}
        self.assertEqual(staged_paths, {keep_staged})
        self.assertEqual((self.path / mixed).read_text(encoding="utf-8"), "working tree\n")
        self.assertTrue((self.path / new_name).exists())
        self.assertFalse((self.path / old_name).exists())

    def test_unstage_selected_and_all_before_first_commit(self) -> None:
        first = "a [1].txt"
        second = "b.txt"
        (self.path / first).write_text("one\n", encoding="utf-8")
        (self.path / second).write_text("two\n", encoding="utf-8")
        self.repository.stage_all()

        staged_first = [
            c for c in self.repository.snapshot().changes
            if c.kind is ChangeKind.STAGED and c.path == first
        ]
        self.repository.unstage_changes(staged_first)
        mid = self.repository.snapshot()
        self.assertEqual({c.path for c in mid.changes if c.kind is ChangeKind.STAGED}, {second})
        self.assertEqual({c.path for c in mid.changes if c.kind is ChangeKind.UNTRACKED}, {first})

        self.repository.unstage_all()
        after = self.repository.snapshot()
        self.assertFalse(after.has_staged)
        self.assertEqual(
            {c.path for c in after.changes if c.kind is ChangeKind.UNTRACKED},
            {first, second},
        )

    def test_unstage_all_keeps_working_tree_changes(self) -> None:
        path = "tracked.txt"
        (self.path / path).write_text("base\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Initial commit")

        (self.path / path).write_text("modified\n", encoding="utf-8")
        self.repository.stage_all()
        self.assertTrue(self.repository.snapshot().has_staged)

        self.repository.unstage_all()
        after = self.repository.snapshot()
        self.assertFalse(after.has_staged)
        self.assertEqual(len(after.changes), 1)
        self.assertEqual(after.changes[0], Change(ChangeKind.UNSTAGED, "M", path))
        self.assertEqual((self.path / path).read_text(encoding="utf-8"), "modified\n")

    def test_graph_commits_scope_refs_and_commit_diff(self) -> None:
        (self.path / "base.txt").write_text("base\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Base commit")
        self.git.tag("v1.0")

        self.git.checkout("-b", "feature")
        (self.path / "feature.txt").write_text("feature work\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Feature commit")

        self.git.checkout("main")
        (self.path / "main.txt").write_text("main work\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Main commit")

        all_state = self.repository.snapshot(all_branches=True)
        current_state = self.repository.snapshot(all_branches=False)

        all_subjects = [commit.subject for commit in all_state.commits]
        current_subjects = [commit.subject for commit in current_state.commits]
        self.assertIn("Feature commit", all_subjects)
        self.assertIn("Main commit", all_subjects)
        self.assertNotIn("Feature commit", current_subjects)
        self.assertEqual(current_subjects, ["Main commit", "Base commit"])

        head_commit = next(commit for commit in all_state.commits if commit.subject == "Main commit")
        base_commit = next(commit for commit in all_state.commits if commit.subject == "Base commit")
        feature_commit = next(commit for commit in all_state.commits if commit.subject == "Feature commit")
        self.assertTrue(head_commit.is_head)
        self.assertTrue(any(ref.kind is RefKind.HEAD for ref in head_commit.refs))
        self.assertTrue(any(ref.kind is RefKind.TAG and ref.name == "v1.0" for ref in base_commit.refs))
        self.assertTrue(
            any(ref.kind is RefKind.LOCAL_BRANCH and ref.name == "feature" for ref in feature_commit.refs)
        )

        diff = self.repository.commit_diff(feature_commit.commit_id)
        self.assertIn("Feature commit", diff)
        self.assertIn("+feature work", diff)

    def test_create_and_switch_local_and_remote_branches(self) -> None:
        (self.path / "app.txt").write_text("main v1\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Initial commit")

        self.repository.create_branch("feature")
        self.assertEqual(self.repository.snapshot().branch, "feature")
        (self.path / "app.txt").write_text("feature v2\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Feature change")

        # Uncommitted conflicting change blocks switch and keeps current branch.
        (self.path / "app.txt").write_text("dirty conflict\n", encoding="utf-8")
        main_branch = next(b for b in self.repository.snapshot().branches if b.name == "main")
        with self.assertRaises(GitCommandError):
            self.repository.switch_branch(main_branch)
        self.assertEqual(self.repository.snapshot().branch, "feature")

        # Restore working tree and switch back to main.
        (self.path / "app.txt").write_text("feature v2\n", encoding="utf-8")
        self.repository.switch_branch(main_branch)
        self.assertEqual(self.repository.snapshot().branch, "main")

        # Create a remote tracking ref and verify checkout creates a local tracking branch.
        self.git.remote("add", "origin", "https://example.invalid/repo.git")
        feature_sha = self.git.rev_parse("feature").strip()
        self.git.update_ref("refs/remotes/origin/remote-feature", feature_sha)
        remote_feature = next(
            b for b in self.repository.snapshot().branches
            if b.is_remote and b.name == "origin/remote-feature"
        )
        self.repository.switch_branch(remote_feature)
        after_remote = self.repository.snapshot()
        self.assertEqual(after_remote.branch, "remote-feature")
        self.assertTrue(
            any(not b.is_remote and b.name == "remote-feature" and b.is_current for b in after_remote.branches)
        )

    def test_worktree_add_list_branch_usage_and_remove_with_force(self) -> None:
        (self.path / "file.txt").write_text("base\n", encoding="utf-8")
        self.repository.stage_all()
        self.repository.commit("Initial commit")
        self.git.branch("existing-branch")

        wt_parent = Path(self.enterContext(TemporaryDirectory()))
        wt_new = self.repository.add_worktree(
            str(wt_parent), "wt-new", branch="wt-branch", create_branch=True
        )
        wt_existing = self.repository.add_worktree(
            str(wt_parent), "wt-existing", branch="existing-branch", create_branch=False
        )

        state = self.repository.snapshot()
        self.assertEqual(len(state.worktrees), 3)
        main_wt = next(wt for wt in state.worktrees if wt.is_main)
        new_wt = next(wt for wt in state.worktrees if wt.branch == "wt-branch")
        existing_wt = next(wt for wt in state.worktrees if wt.branch == "existing-branch")
        self.assertTrue(main_wt.is_current)
        self.assertFalse(main_wt.can_remove)
        self.assertTrue(new_wt.can_remove)
        self.assertTrue(existing_wt.can_remove)

        # Branch checked out in another worktree reports its worktree_path.
        wt_branch_info = next(b for b in state.branches if b.name == "wt-branch")
        self.assertEqual(wt_branch_info.worktree_path, wt_new.resolve())

        # Clean worktree removes normally.
        self.repository.remove_worktree(wt_existing, force=False)
        self.assertFalse(wt_existing.exists())

        # Dirty worktree fails normal remove and succeeds with force=True.
        (wt_new / "dirty.txt").write_text("untracked\n", encoding="utf-8")
        with self.assertRaises(GitCommandError):
            self.repository.remove_worktree(wt_new, force=False)
        self.assertTrue(wt_new.exists())

        self.repository.remove_worktree(wt_new, force=True)
        self.assertFalse(wt_new.exists())
        self.assertEqual(len(self.repository.snapshot().worktrees), 1)
