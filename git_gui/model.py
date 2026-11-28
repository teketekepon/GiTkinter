"""Git operations and data shared by the controller and view."""

import os
from collections.abc import Sequence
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


class RefKind(Enum):
    HEAD = "head"
    LOCAL_BRANCH = "local"
    REMOTE_BRANCH = "remote"
    TAG = "tag"


@dataclass(frozen=True)
class Change:
    kind: ChangeKind
    code: str
    path: str
    old_path: str | None = None


@dataclass(frozen=True)
class CommitRef:
    name: str
    kind: RefKind


@dataclass(frozen=True)
class CommitSummary:
    commit_id: str
    short_id: str
    parents: tuple[str, ...]
    subject: str
    author: str
    authored_date: str
    refs: tuple[CommitRef, ...] = ()
    is_head: bool = False


@dataclass(frozen=True)
class RepositoryState:
    path: Path
    branch: str
    has_head: bool
    has_remote: bool
    changes: tuple[Change, ...]
    commits: tuple[CommitSummary, ...]
    graph_all_branches: bool = True

    @property
    def can_commit(self) -> bool:
        kinds = {change.kind for change in self.changes}
        return ChangeKind.STAGED in kinds and ChangeKind.CONFLICT not in kinds

    @property
    def has_staged(self) -> bool:
        return any(change.kind is ChangeKind.STAGED for change in self.changes)

    @property
    def has_unstaged(self) -> bool:
        return any(change.kind is not ChangeKind.STAGED for change in self.changes)


_CONFLICT_CODES = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}
_DIFF_LIMIT = 96 * 1024
_DEFAULT_MAX_COMMITS = 100
_REMOTE_ENV = {"GIT_TERMINAL_PROMPT": "0"}
_PATHSPEC_ENV = {"GIT_LITERAL_PATHSPECS": "1"}
_LOG_FORMAT = "%x1e%H%x00%h%x00%P%x00%an%x00%ad%x00%s%x00%D"


def _parse_refs(decorations: str) -> tuple[tuple[CommitRef, ...], bool]:
    if not decorations.strip():
        return (), False
    refs: list[CommitRef] = []
    is_head = False
    for raw in decorations.split(","):
        token = raw.strip()
        if not token or token == "refs/stash":
            continue
        if token.startswith("HEAD -> "):
            is_head = True
            target = token.removeprefix("HEAD -> ").removeprefix("refs/heads/")
            refs.append(CommitRef(f"HEAD → {target}", RefKind.HEAD))
        elif token == "HEAD":
            is_head = True
            refs.append(CommitRef("HEAD", RefKind.HEAD))
        elif token.startswith("tag: "):
            name = token.removeprefix("tag: ").removeprefix("refs/tags/")
            refs.append(CommitRef(name, RefKind.TAG))
        elif token.startswith("refs/heads/"):
            refs.append(CommitRef(token.removeprefix("refs/heads/"), RefKind.LOCAL_BRANCH))
        elif token.startswith("refs/remotes/"):
            refs.append(CommitRef(token.removeprefix("refs/remotes/"), RefKind.REMOTE_BRANCH))
        else:
            refs.append(CommitRef(token, RefKind.LOCAL_BRANCH))
    return tuple(refs), is_head


def _parse_commits(output: bytes) -> tuple[CommitSummary, ...]:
    if not output:
        return ()
    text = output.decode("utf-8", errors="replace")
    commits: list[CommitSummary] = []
    for record in text.split("\x1e"):
        record = record.strip("\r\n")
        if not record:
            continue
        fields = record.split("\x00")
        if len(fields) < 7:
            continue
        commit_id, short_id, parent_text, author, authored_date, subject, decorations = fields[:7]
        parents = tuple(parent_text.split()) if parent_text else ()
        refs, is_head = _parse_refs(decorations)
        commits.append(
            CommitSummary(
                commit_id=commit_id,
                short_id=short_id,
                parents=parents,
                subject=subject,
                author=author,
                authored_date=authored_date,
                refs=refs,
                is_head=is_head,
            )
        )
    return tuple(commits)


def _unique_paths(changes: Sequence[Change]) -> list[str]:
    paths: list[str] = []
    seen: set[str] = set()
    for change in changes:
        for candidate in (change.old_path, change.path):
            if candidate is not None and candidate not in seen:
                seen.add(candidate)
                paths.append(candidate)
    return paths


def _format_diff_output(output: bytes) -> str:
    if not output:
        return "表示できる差分はありません。"
    preview = output[:_DIFF_LIMIT].decode("utf-8", errors="replace")
    if len(output) > _DIFF_LIMIT:
        preview += "\n\n（先頭 96 KiB を表示しています）"
    return preview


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

    def snapshot(
        self, *, all_branches: bool = True, max_commits: int = _DEFAULT_MAX_COMMITS
    ) -> RepositoryState:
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
        commits = self._read_commits(
            has_head=has_head, all_branches=all_branches, max_commits=max_commits
        )
        return RepositoryState(
            self.path, branch, has_head, bool(self._repo.remotes),
            _parse_status(status), commits, graph_all_branches=all_branches,
        )

    def _read_commits(
        self, *, has_head: bool, all_branches: bool, max_commits: int
    ) -> tuple[CommitSummary, ...]:
        if not all_branches and not has_head:
            return ()
        args = [
            "--topo-order",
            f"--max-count={max_commits}",
            "--decorate=full",
            "--date=short",
            f"--format={_LOG_FORMAT}",
        ]
        if all_branches:
            args.extend(["--branches", "--tags", "--remotes"])
            if has_head:
                args.append("HEAD")
        else:
            args.append("HEAD")

        status, output, _stderr = self._repo.git.log(
            *args, with_extended_output=True, with_exceptions=False, stdout_as_string=False
        )
        if status != 0 or not output:
            return ()
        return _parse_commits(output)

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

        return _format_diff_output(output)

    def commit_diff(self, commit_id: str) -> str:
        output = self._repo.git.show(
            "--no-color", "--no-ext-diff", "--no-textconv", "--find-renames",
            "--stat", "--patch", commit_id,
            stdout_as_string=False,
        )
        return _format_diff_output(output)

    def stage_changes(self, changes: Sequence[Change]) -> None:
        targets = [change for change in changes if change.kind is not ChangeKind.STAGED]
        paths = _unique_paths(targets)
        if paths:
            self._repo.git.add("--", *paths, env=_PATHSPEC_ENV)

    def stage_all(self) -> None:
        self._repo.git.add("--all")

    def unstage_changes(self, changes: Sequence[Change]) -> None:
        targets = [change for change in changes if change.kind is ChangeKind.STAGED]
        paths = _unique_paths(targets)
        if not paths:
            return
        if self._repo.head.is_valid():
            self._repo.git.reset("HEAD", "--", *paths, env=_PATHSPEC_ENV)
        else:
            self._repo.git.rm("--cached", "--ignore-unmatch", "--", *paths, env=_PATHSPEC_ENV)

    def unstage_all(self) -> None:
        if self._repo.head.is_valid():
            self._repo.git.reset()
        else:
            self._repo.git.read_tree("--empty")

    def commit(self, message: str) -> None:
        self._repo.git.commit("-m", message)

    def push(self) -> None:
        self._repo.git(c="push.autoSetupRemote=true").push(env=_REMOTE_ENV)

    def pull(self) -> None:
        self._repo.git.pull("--ff-only", "--no-rebase", env=_REMOTE_ENV)

    def close(self) -> None:
        self._repo.close()
