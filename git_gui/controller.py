"""Run Git work off the Tk thread and apply results on the Tk thread."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from git.exc import GitCommandError

from .model import Change, GitRepository, RepositoryState
from .view import GitView, ViewActions


class GitController:
    def __init__(self, view: GitView):
        self._view = view
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="git")
        self._repository: GitRepository | None = None
        self._diff_selection: Change | None = None
        self._busy = False
        view.connect(ViewActions(
            open_repository=self.open_repository,
            clone=self.ask_clone,
            refresh=self.refresh,
            stage_all=self.stage_all,
            commit=self.commit,
            push=self.push,
            pull=self.pull,
            select_change=self.select_change,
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

        def read_repository() -> tuple[GitRepository, RepositoryState]:
            repository = open_repository()
            try:
                snapshot = repository.snapshot()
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
            self._submit(
                repository.snapshot, lambda snapshot: self._render(snapshot, True, status),
                lambda error: self._show_error("表示の更新", error), "状態を取得中…",
            )

    def _render(self, snapshot: RepositoryState, preserve_selection: bool, status: str) -> None:
        self._view.show_repository(snapshot, preserve_selection)
        self._view.show_diff(None, "変更ファイルを選択すると、ここに差分が表示されます。")
        self._view.set_status(status)
        self._diff_selection = None
        self.select_change()

    def select_change(self) -> None:
        repository = self._repository
        if self._busy or repository is None:
            return
        change = self._view.selected_change()
        if change == self._diff_selection:
            return
        self._diff_selection = change
        if change is None:
            self._view.show_diff(None, "変更ファイルを選択すると、ここに差分が表示されます。")
            return

        def show(diff: str) -> None:
            if change == self._view.selected_change():
                self._view.show_diff(change, diff)
            else:
                self.select_change()

        self._view.show_diff(change, "差分を取得中…")
        self._submit(
            lambda: repository.diff(change), show,
            lambda error: show(f"差分を読み込めませんでした。\n\n{_error_message(error)}"),
        )

    def stage_all(self) -> None:
        if self._repository is not None:
            self._mutate("ステージング", self._repository.stage_all)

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
