"""Git operations and data shared by the controller and view."""

import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from urllib.parse import unquote, urlsplit

from git import Repo
from git.exc import InvalidGitRepositoryError, NoSuchPathError


class ChangeKind(Enum):
    STAGED = "staged"
    UNSTAGED = "unstaged"
    UNTRACKED = "untracked"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class Change:
    kind: ChangeKind
    code: str
    path: str
    old_path: str | None = None


@dataclass(frozen=True)
class CommitSummary:
    short_id: str
    subject: str
    author: str


@dataclass(frozen=True)
class RepositoryState:
    path: Path
    branch: str
    has_head: bool
    has_remote: bool
    changes: tuple[Change, ...]
    commits: tuple[CommitSummary, ...]

    @property
    def can_commit(self) -> bool:
        kinds = {change.kind for change in self.changes}
        return ChangeKind.STAGED in kinds and ChangeKind.CONFLICT not in kinds


_CONFLICT_CODES = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}
_DIFF_LIMIT = 96 * 1024
_REMOTE_ENV = {"GIT_TERMINAL_PROMPT": "0"}
_PATHSPEC_ENV = {"GIT_LITERAL_PATHSPECS": "1"}


def _parse_status(output: bytes) -> tuple[Change, ...]:
    records = iter(os.fsdecode(output.rstrip(b"\0")).split("\0"))
    changes = []
    for record in records:
        if not record:
            continue
        code, path = record[:2], record[3:]
        if code == "??":
            changes.append(Change(ChangeKind.UNTRACKED, "?", path))
        elif code in _CONFLICT_CODES:
            changes.append(Change(ChangeKind.CONFLICT, code, path))
        else:
            # Porcelain v1 -z emits the destination first, then the original path.
            old_path = next(records) if any(letter in "RC" for letter in code) else None
            for kind, letter in zip((ChangeKind.STAGED, ChangeKind.UNSTAGED), code):
                if letter != " ":
                    original = old_path if letter in "RC" else None
                    changes.append(Change(kind, letter, path, original))
    return tuple(changes)


def _clone_name(source: str) -> str:
    path = unquote(urlsplit(source).path) if "://" in source else source
    name = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    # Support Git's host:path shorthand and local repositories named NAME.git.
    return name.rsplit(":", 1)[-1].removesuffix(".git") or "cloned_repo"


class GitRepository:
    def __init__(self, repo: Repo):
        if repo.working_tree_dir is None:
            repo.close()
            raise ValueError("作業ツリーのあるリポジトリを選択してください。")
        self._repo = repo
        self.path = Path(repo.working_tree_dir)

    @classmethod
    def open(cls, path: str) -> "GitRepository":
        try:
            return cls(Repo(path, search_parent_directories=True))
        except (InvalidGitRepositoryError, NoSuchPathError) as error:
            raise ValueError("選択したフォルダーに Git リポジトリが見つかりません。") from error

    @classmethod
    def clone(cls, source: str, parent: str, name: str = "") -> "GitRepository":
        parent_path = Path(parent).expanduser().resolve()
        if not parent_path.is_dir():
            raise ValueError("保存先の親フォルダーを選択してください。")

        name = name or _clone_name(source)
        if name in {".", ".."} or any(char in name for char in "/\\:"):
            raise ValueError("保存先にはフォルダー名を1つ入力してください。")
        if os.name == "nt" and os.path.isreserved(name):
            raise ValueError("Windows で使用できるフォルダー名を入力してください。")
        return cls(Repo.clone_from(source, parent_path / name, env=_REMOTE_ENV))

    def snapshot(self) -> RepositoryState:
        head = self._repo.head
        has_head = head.is_valid()
        if head.is_detached:
            branch = f"detached HEAD ({head.commit.hexsha[:7]})"
        else:
            branch = self._repo.active_branch.name

        status = self._repo.git.status(
            "--porcelain=v1", "-z", "--untracked-files=all", "--renames",
            stdout_as_string=False,
        )
        commits = tuple(
            CommitSummary(commit.hexsha[:7], commit.summary, str(commit.author))
            for commit in self._repo.iter_commits(max_count=15)
        ) if has_head else ()
        return RepositoryState(
            self.path, branch, has_head, bool(self._repo.remotes),
            _parse_status(status), commits,
        )

    def diff(self, change: Change) -> str:
        options = ["--no-color", "--no-ext-diff", "--no-textconv"]
        paths = [change.path]
        if change.old_path is not None:
            options.append("--find-renames" if change.code == "R" else "--find-copies")
            paths.insert(0, change.old_path)

        if change.kind is ChangeKind.UNTRACKED:
            # --no-index returns 1 when files differ, including a new file.
            status, output, stderr = self._repo.git.diff(
                "--no-index", *options, "--", "/dev/null", change.path,
                with_extended_output=True, with_exceptions=False, stdout_as_string=False,
            )
            if status not in (0, 1) or (status == 1 and not output):
                raise RuntimeError(stderr or "未追跡ファイルの差分を取得できませんでした。")
        else:
            if change.kind is ChangeKind.STAGED:
                options.append("--cached")
            elif change.kind is ChangeKind.CONFLICT:
                options.append("--cc")
            output = self._repo.git.diff(
                *options, "--", *paths, env=_PATHSPEC_ENV, stdout_as_string=False,
            )

        if not output:
            return "表示できる差分はありません。"
        preview = output[:_DIFF_LIMIT].decode("utf-8", errors="replace")
        if len(output) > _DIFF_LIMIT:
            preview += "\n\n（先頭 96 KiB を表示しています）"
        return preview

    def stage_all(self) -> None:
        self._repo.git.add("--all")

    def commit(self, message: str) -> None:
        self._repo.git.commit("-m", message)

    def push(self) -> None:
        self._repo.git(c="push.autoSetupRemote=true").push(env=_REMOTE_ENV)

    def pull(self) -> None:
        self._repo.git.pull("--ff-only", "--no-rebase", env=_REMOTE_ENV)

    def close(self) -> None:
        self._repo.close()
