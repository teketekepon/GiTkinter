"""Run Git work off the Tk thread and apply results on the Tk thread."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from git.exc import GitCommandError

from .model import BranchInfo, Change, ChangeKind, CommitSummary, GitRepository, RepositoryState
from .view import GitView, ViewActions


_DEFAULT_DIFF_HINT = "変更ファイルまたはコミットを選択すると、ここに差分が表示されます。"


class GitController:
    def __init__(self, view: GitView):
        self._view = view
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="git")
        self._repository: GitRepository | None = None
        self._snapshot: RepositoryState | None = None
        self._diff_target: tuple[str, object] | None = None
        self._graph_all_branches = True
        self._busy = False
        view.connect(ViewActions(
            open_repository=self.open_repository,
            clone=self.ask_clone,
            refresh=self.refresh,
            switch_branch=self.switch_branch,
            create_branch=self.ask_create_branch,
            switch_worktree=self.switch_worktree,
            manage_worktrees=self.ask_manage_worktrees,
            stage_selected=self.stage_selected,
            stage_all=self.stage_all,
            unstage_selected=self.unstage_selected,
            unstage_all=self.unstage_all,
            commit=self.commit,
            push=self.push,
            pull=self.pull,
            select_change=self.select_change,
            select_commit=self.select_commit,
            toggle_graph_scope=self.toggle_graph_scope,
            close=self.close,
        ))

    def open_repository(self) -> None:
        path = self._view.ask_repository()
        if path:
            self._load("リポジトリの読み込み", lambda: GitRepository.open(path))

    def ask_clone(self) -> None:
        self._view.ask_clone(self.clone)

    def clone(self, source: str, parent: str, name: str) -> None:
        self._load("クローン", lambda: GitRepository.clone(source, parent, name))

    def _load(self, label: str, open_repository: Callable[[], GitRepository]) -> None:
        previous = self._repository
        all_branches = self._graph_all_branches

        def read_repository() -> tuple[GitRepository, RepositoryState]:
            repository = open_repository()
            try:
                snapshot = repository.snapshot(all_branches=all_branches)
            except Exception:
                repository.close()
                raise
            if previous is not None:
                previous.close()
            return repository, snapshot

        def loaded(result: tuple[GitRepository, RepositoryState]) -> None:
            repository, snapshot = result
            same_repo = self._repository is not None and self._repository.path == repository.path
            self._repository = repository
            if not same_repo:
                self._view.clear_commit_message()
            self._render(snapshot, same_repo, f"{label}が完了しました")

        self._submit(read_repository, loaded, lambda error: self._show_error(label, error), f"{label}中…")

    def refresh(self, status: str = "最新の状態に更新しました") -> None:
        repository = self._repository
        if repository is not None:
            all_branches = self._graph_all_branches
            self._submit(
                lambda: repository.snapshot(all_branches=all_branches),
                lambda snapshot: self._render(snapshot, True, status),
                lambda error: self._show_error("表示の更新", error),
                "状態を取得中…",
            )

    def _render(self, snapshot: RepositoryState, preserve_selection: bool, status: str) -> None:
        self._snapshot = snapshot
        self._view.show_repository(snapshot, preserve_selection)
        self._view.set_status(status)
        self._diff_target = None
        if self._view.selected_changes():
            self.select_change()
        elif self._view.selected_commit() is not None:
            self.select_commit()
        else:
            self._view.show_diff(None, _DEFAULT_DIFF_HINT)

    def select_change(self) -> None:
        self._view.update_selection_controls()
        repository = self._repository
        if self._busy or repository is None:
            return
        changes = self._view.selected_changes()
        if changes:
            self._view.clear_commit_selection()

        if len(changes) > 1:
            stageable = sum(1 for change in changes if change.kind is not ChangeKind.STAGED)
            unstageable = len(changes) - stageable
            target = ("multi", changes)
            if target == self._diff_target:
                return
            self._diff_target = target
            summary = (
                f"{len(changes)} 件の変更を選択中です。\n\n"
                f"・ステージ可能: {stageable} 件\n"
                f"・ステージ解除可能: {unstageable} 件\n\n"
                "1 ファイルを選択すると差分が表示されます。"
            )
            self._view.show_text_diff(f"{len(changes)} 件を選択中", summary)
            return

        change = changes[0] if changes else None
        if change is None:
            if self._view.selected_commit() is None:
                self._diff_target = None
                self._view.show_diff(None, _DEFAULT_DIFF_HINT)
            return

        target = ("change", change)
        if target == self._diff_target:
            return
        self._diff_target = target

        def show(diff: str) -> None:
            current = self._view.selected_changes()
            if len(current) == 1 and current[0] == change:
                self._view.show_diff(change, diff)
            elif current:
                self.select_change()
            elif self._view.selected_commit() is not None:
                self.select_commit()

        self._view.show_diff(change, "差分を取得中…")
        self._submit(
            lambda: repository.diff(change),
            show,
            lambda error: show(f"差分を読み込めませんでした。\n\n{_error_message(error)}"),
        )

    def select_commit(self) -> None:
        repository = self._repository
        if self._busy or repository is None:
            return
        commit = self._view.selected_commit()
        if commit is None:
            return
        self._view.clear_file_selection()
        target = ("commit", commit.commit_id)
        if target == self._diff_target:
            return
        self._diff_target = target

        def show(diff: str) -> None:
            current = self._view.selected_commit()
            if current is not None and current.commit_id == commit.commit_id:
                self._view.show_commit_diff(commit, diff)
            elif current is not None:
                self.select_commit()
            elif self._view.selected_changes():
                self.select_change()

        self._view.show_commit_diff(commit, "コミット差分を取得中…")
        self._submit(
            lambda: repository.commit_diff(commit.commit_id),
            show,
            lambda error: show(f"コミット差分を読み込めませんでした。\n\n{_error_message(error)}"),
        )

    def toggle_graph_scope(self) -> None:
        all_branches = self._view.graph_all_branches()
        if all_branches == self._graph_all_branches:
            return
        self._graph_all_branches = all_branches
        label = "全ブランチを表示しています" if all_branches else "現在のブランチを表示しています"
        self.refresh(label)

    def switch_branch(self, branch: BranchInfo) -> None:
        repository = self._repository
        if repository is None or self._busy:
            return
        if branch.is_current:
            return
        if not branch.is_remote and branch.worktree_path is not None:
            jump = self._view.ask_confirm(
                "別 Worktree で使用中",
                f"ブランチ '{branch.name}' は別の Worktree でチェックアウトされています。\n\n"
                f"{branch.worktree_path}\n\n"
                "その Worktree に切り替えますか？",
            )
            if jump:
                self.switch_worktree(branch.worktree_path)
            else:
                self._view.sync_selectors()
            return
        self._mutate(
            f"ブランチ '{branch.name}' への切り替え",
            lambda: repository.switch_branch(branch),
        )

    def ask_create_branch(self) -> None:
        if self._snapshot is not None and self._snapshot.has_head and not self._busy:
            self._view.ask_create_branch(self._snapshot, self.create_branch)

    def create_branch(self, name: str, start_point: str) -> None:
        repository = self._repository
        if repository is None or self._busy:
            return
        self._mutate(
            f"ブランチ '{name}' の作成",
            lambda: repository.create_branch(name, start_point),
        )

    def switch_worktree(self, path: Path) -> None:
        if self._repository is None or self._busy:
            return
        if self._repository.path.resolve() == path.resolve():
            return
        self._load("Worktree の切り替え", lambda: GitRepository.open(str(path)))

    def ask_manage_worktrees(self) -> None:
        if self._snapshot is not None and not self._busy:
            self._view.ask_manage_worktrees(
                self._snapshot,
                on_switch=self.switch_worktree,
                on_add=self.add_worktree,
                on_remove=self.remove_worktree,
            )

    def add_worktree(
        self, parent: str, folder_name: str, branch: str, create_branch: bool
    ) -> None:
        repository = self._repository
        if repository is None or self._busy:
            return

        def create_and_open() -> GitRepository:
            target = repository.add_worktree(
                parent, folder_name, branch=branch, create_branch=create_branch
            )
            return GitRepository.open(str(target))

        self._load("Worktree の作成", create_and_open)

    def remove_worktree(self, path: Path, force: bool = False) -> None:
        repository = self._repository
        if repository is None or self._busy:
            return

        label = "Worktree の強制削除" if force else "Worktree の削除"

        def done(_result: None) -> None:
            self.refresh(f"{label}が完了しました")

        def failed(error: Exception) -> None:
            message = _error_message(error)
            if not force and isinstance(error, GitCommandError) and (
                "--force" in message or "modified or untracked" in message
            ):
                retry = self._view.ask_confirm(
                    "未コミットの変更があります",
                    f"次の Worktree には未コミットの変更または未追跡ファイルが含まれています。\n\n"
                    f"{path}\n\n"
                    "変更を破棄して強制削除（--force）しますか？",
                    warning=True,
                )
                if retry:
                    self.remove_worktree(path, force=True)
                    return
            self._show_error(label, error)
            self.refresh(f"{label}に失敗しました")

        self._submit(
            lambda: repository.remove_worktree(path, force=force),
            done,
            failed,
            f"{label}中…",
        )

    def stage_selected(self) -> None:
        repository = self._repository
        if repository is None or self._busy:
            return
        targets = tuple(
            change for change in self._view.selected_changes()
            if change.kind is not ChangeKind.STAGED
        )
        if targets:
            self._mutate("ステージング", lambda: repository.stage_changes(targets))

    def stage_all(self) -> None:
        if self._repository is not None:
            self._mutate("すべてステージ", self._repository.stage_all)

    def unstage_selected(self) -> None:
        repository = self._repository
        if repository is None or self._busy:
            return
        targets = tuple(
            change for change in self._view.selected_changes()
            if change.kind is ChangeKind.STAGED
        )
        if targets:
            self._mutate("ステージ解除", lambda: repository.unstage_changes(targets))

    def unstage_all(self) -> None:
        if self._repository is not None:
            self._mutate("すべてステージ解除", self._repository.unstage_all)

    def commit(self) -> None:
        repository = self._repository
        if repository is None or self._busy:
            return
        message = self._view.commit_message()
        if not message:
            self._view.show_warning("入力が必要です", "コミットメッセージを入力してください。")
            return
        self._mutate("コミット", lambda: repository.commit(message), self._view.clear_commit_message)

    def push(self) -> None:
        if self._repository is not None:
            self._mutate("Push", self._repository.push)

    def pull(self) -> None:
        if self._repository is not None:
            self._mutate("Pull", self._repository.pull)

    def _mutate(self, label: str, work: Callable[[], None], after: Callable[[], None] | None = None) -> None:
        def done(_result: None) -> None:
            if after is not None:
                after()
            self.refresh(f"{label}が完了しました")

        def failed(error: Exception) -> None:
            self._show_error(label, error)
            self.refresh(f"{label}に失敗しました")

        self._submit(work, done, failed, f"{label}中…")

    def _submit[Result](
        self, work: Callable[[], Result], succeeded: Callable[[Result], None],
        failed: Callable[[Exception], None], status: str | None = None,
    ) -> None:
        if self._busy:
            return
        self._busy = True
        self._view.set_busy(True)
        if status is not None:
            self._view.set_status(status)
        future = self._executor.submit(work)

        def poll() -> None:
            if not future.done():
                self._view.root.after(35, poll)
                return
            self._busy = False
            self._view.set_busy(False)
            try:
                result = future.result()
            except Exception as error:
                failed(error)
            else:
                succeeded(result)

        self._view.root.after(35, poll)

    def _show_error(self, label: str, error: Exception) -> None:
        self._view.set_status(f"{label}に失敗しました")
        self._view.show_error(f"{label}に失敗しました", _error_message(error))

    def close(self) -> None:
        if self._busy:
            self._view.show_warning("Git 操作を実行中です", "処理が終わってからウィンドウを閉じてください。")
            return
        self._executor.shutdown(wait=False)
        if self._repository is not None:
            self._repository.close()
        self._view.root.destroy()


def _error_message(error: Exception) -> str:
    if isinstance(error, GitCommandError):
        return error.stderr.strip() or error.stdout.strip() or f"Git の終了コード {error.status}"
    return str(error)
