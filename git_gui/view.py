"""Tkinter widgets and dialogs."""

import tkinter as tk
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import groupby
from tkinter import filedialog, messagebox, ttk

from .model import Change, ChangeKind, RepositoryState


_BACKGROUND = "#edf1f6"
_SURFACE = "#ffffff"
_INK = "#142238"
_MUTED = "#4c5d73"
_BORDER = "#d5dde8"
_ACCENT = "#2154ae"
_FONT = ("TkDefaultFont", 10)

_GROUP_LABELS = {
    ChangeKind.STAGED: "ステージ済み",
    ChangeKind.UNSTAGED: "未ステージ",
    ChangeKind.UNTRACKED: "未追跡",
    ChangeKind.CONFLICT: "競合",
}
_CHANGE_LABELS = {"A": "追加", "M": "変更", "D": "削除", "R": "名前変更", "C": "コピー", "T": "種類変更"}


@dataclass(frozen=True)
class ViewActions:
    open_repository: Callable[[], None]
    clone: Callable[[], None]
    refresh: Callable[[], None]
    stage_all: Callable[[], None]
    commit: Callable[[], None]
    push: Callable[[], None]
    pull: Callable[[], None]
    select_change: Callable[[], None]
    close: Callable[[], None]


def _display_path(path: str) -> str:
    return path.encode("utf-8", errors="replace").decode().translate({9: r"\t", 10: r"\n", 13: r"\r"})


def _diff_lines(content: str) -> Iterator[tuple[str, str]]:
    in_hunk = False
    parents = 1
    for line in content.splitlines(keepends=True):
        tag = "plain"
        if line.startswith("diff --"):
            in_hunk = False
            tag = "header"
        elif line.startswith("@@"):
            in_hunk = True
            parents = len(line.split(" ", 1)[0]) - 1
            tag = "hunk"
        elif in_hunk and "+" in line[:parents]:
            tag = "addition"
        elif in_hunk and "-" in line[:parents]:
            tag = "deletion"
        elif not in_hunk and line.startswith(("+++ ", "--- ", "index ", "Binary files ", "rename ")):
            tag = "header"
        yield tag, line


def _scrollable_text(parent: ttk.Frame, **options) -> tk.Text:
    text = tk.Text(
        parent, relief="flat", padx=10, pady=8, background=_SURFACE,
        foreground=_INK, insertbackground=_INK, selectbackground="#dbe8fe",
        selectforeground=_INK, highlightthickness=0, **options,
    )
    vertical = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=text.yview)
    text.configure(yscrollcommand=vertical.set)
    text.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    if options.get("wrap") == tk.NONE:
        horizontal = ttk.Scrollbar(parent, orient=tk.HORIZONTAL, command=text.xview)
        text.configure(xscrollcommand=horizontal.set)
        horizontal.grid(row=1, column=0, sticky="ew")
    parent.columnconfigure(0, weight=1)
    parent.rowconfigure(0, weight=1)
    return text


class CloneDialog(tk.Toplevel):
    def __init__(self, parent: tk.Tk, submit: Callable[[str, str, str], None]):
        super().__init__(parent, padx=16, pady=14, background=_SURFACE)
        self.title("リポジトリをクローン")
        self.transient(parent)
        self.resizable(True, False)
        self.columnconfigure(1, weight=1)
        self._source = tk.StringVar(self)
        self._parent_path = tk.StringVar(self)
        self._folder_name = tk.StringVar(self)

        for row, (label, value) in enumerate((
            ("URL またはローカルパス", self._source),
            ("保存先の親フォルダー", self._parent_path),
            ("フォルダー名（省略可）", self._folder_name),
        )):
            ttk.Label(self, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=6)
            entry = ttk.Entry(self, textvariable=value, width=44)
            entry.grid(row=row, column=1, sticky="ew", pady=6)
            if row == 0:
                entry.focus_set()
        ttk.Button(self, text="参照…", command=self._browse).grid(row=1, column=2, padx=(8, 0))

        buttons = ttk.Frame(self, style="Surface.TFrame")
        buttons.grid(row=3, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="キャンセル", command=self.destroy).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(
            buttons, text="クローン", style="Accent.TButton", command=lambda: self._submit(submit),
        ).pack(side=tk.LEFT)
        self.bind("<Return>", lambda _event: self._submit(submit))
        self.bind("<Escape>", lambda _event: self.destroy())
        self.grab_set()

    def _browse(self) -> None:
        path = filedialog.askdirectory(parent=self, title="保存先の親フォルダーを選択", mustexist=True)
        if path:
            self._parent_path.set(path)

    def _submit(self, submit: Callable[[str, str, str], None]) -> None:
        source, parent, name = (
            var.get().strip() for var in (self._source, self._parent_path, self._folder_name)
        )
        if not source or not parent:
            messagebox.showwarning("入力が必要です", "クローン元と保存先の親フォルダーを入力してください。", parent=self)
            return
        self.destroy()
        submit(source, parent, name)


class GitView:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("PyGit")
        self.root.geometry("1180x760")
        self.root.minsize(900, 620)
        self.root.configure(background=_BACKGROUND)
        self._snapshot: RepositoryState | None = None
        self._busy = False
        self._changes_by_row: dict[str, Change] = {}
        self._repository_label = tk.StringVar(root, "リポジトリ未選択")
        self._branch_label = tk.StringVar(root)
        self._path_label = tk.StringVar(root, "ローカルリポジトリを開くか、クローンしてください。")
        self._change_label = tk.StringVar(root)
        self._diff_title = tk.StringVar(root, "差分")
        self._status = tk.StringVar(root, "準備完了")

        self._configure_styles()
        self._build_header()
        self._build_workspace()
        self._build_footer()
        self._update_controls()
        self.show_diff(None, "変更ファイルを選択すると、ここに差分が表示されます。")

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=_FONT, background=_BACKGROUND, foreground=_INK)
        style.configure("TLabel", background=_SURFACE)
        style.configure("Surface.TFrame", background=_SURFACE)
        style.configure("Card.TFrame", background=_SURFACE, bordercolor=_BORDER, relief="solid", borderwidth=1)
        style.configure("Header.TLabel", font=("TkDefaultFont", 17, "bold"))
        style.configure("Title.TLabel", font=("TkDefaultFont", 11, "bold"))
        style.configure("Muted.TLabel", foreground=_MUTED)
        style.configure("Branch.TLabel", foreground=_ACCENT, font=("TkDefaultFont", 10, "bold"))
        style.configure("Status.TLabel", background=_BACKGROUND, foreground=_MUTED)
        style.configure("TButton", background="#f3f6fc", bordercolor=_BORDER, padding=(11, 6))
        style.map("TButton", background=[("active", "#e4edfc")])
        style.configure("Accent.TButton", background=_ACCENT, foreground="#ffffff", bordercolor=_ACCENT)
        style.map("Accent.TButton", background=[("disabled", "#e5ebf3"), ("active", "#19438f")],
                  foreground=[("disabled", "#677990"), ("!disabled", "#ffffff")])
        style.configure("Treeview", rowheight=27, background=_SURFACE, fieldbackground=_SURFACE, borderwidth=0)
        style.map("Treeview", background=[("selected", "#dbe8fe")], foreground=[("selected", _INK)])
        style.configure("Treeview.Heading", padding=(6, 4), font=("TkDefaultFont", 9, "bold"))

    def _build_header(self) -> None:
        header = ttk.Frame(self.root, padding=(20, 12), style="Surface.TFrame")
        header.pack(fill=tk.X)
        ttk.Label(header, text="PyGit", style="Header.TLabel").pack(side=tk.LEFT, padx=(0, 24))
        self._open = ttk.Button(header, text="開く…")
        self._clone = ttk.Button(header, text="クローン…")
        self._refresh = ttk.Button(header, text="更新")
        for button in (self._open, self._clone, self._refresh):
            button.pack(side=tk.LEFT, padx=(0, 7))
        self._pull = ttk.Button(header, text="Pull")
        self._push = ttk.Button(header, text="Push")
        for button in (self._push, self._pull):
            button.pack(side=tk.RIGHT, padx=(7, 0))

    def _build_workspace(self) -> None:
        workspace = ttk.Frame(self.root, padding=(16, 12, 16, 0))
        workspace.pack(fill=tk.BOTH, expand=True)
        info = ttk.Frame(workspace, padding=(12, 8), style="Card.TFrame")
        info.pack(fill=tk.X, pady=(0, 9))
        ttk.Label(info, textvariable=self._repository_label, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(info, textvariable=self._branch_label, style="Branch.TLabel").grid(row=0, column=1, padx=12, sticky="w")
        info.columnconfigure(2, weight=1)
        path = ttk.Label(info, textvariable=self._path_label, style="Muted.TLabel", width=1)
        path.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(3, 0))

        panels = ttk.Panedwindow(workspace, orient=tk.HORIZONTAL)
        panels.pack(fill=tk.BOTH, expand=True)
        changes = ttk.Frame(panels, padding=12, style="Card.TFrame", width=295)
        detail = ttk.Panedwindow(panels, orient=tk.VERTICAL)
        panels.add(changes, weight=1)
        panels.add(detail, weight=3)
        self._build_changes(changes)
        self._build_diff(detail)
        self._build_commit_and_history(detail)

    def _build_changes(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text="変更ファイル", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(parent, textvariable=self._change_label, style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(3, 8))
        self._files = ttk.Treeview(parent, show="tree", selectmode="browse", height=9)
        self._files.column("#0", width=275, minwidth=260)
        self._files.tag_configure("group", foreground=_ACCENT, font=("TkDefaultFont", 10, "bold"))
        self._files.grid(row=2, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=self._files.yview)
        self._files.configure(yscrollcommand=vertical.set)
        vertical.grid(row=2, column=1, sticky="ns")
        self._stage = ttk.Button(parent, text="すべてステージ")
        self._stage.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(2, weight=1)

    def _build_diff(self, parent: ttk.Panedwindow) -> None:
        card = ttk.Frame(parent, padding=12, style="Card.TFrame")
        parent.add(card, weight=3)
        ttk.Label(card, textvariable=self._diff_title, style="Title.TLabel", width=1).pack(fill=tk.X, pady=(0, 8))
        content = ttk.Frame(card, style="Surface.TFrame")
        content.pack(fill=tk.BOTH, expand=True)
        self._diff = _scrollable_text(content, font="TkFixedFont", wrap=tk.NONE, height=12, width=1)
        self._diff.tag_configure("header", foreground=_ACCENT)
        self._diff.tag_configure("hunk", foreground="#5a3ba1", background="#f0ebfb")
        self._diff.tag_configure("addition", foreground="#146336", background="#e2f6e8")
        self._diff.tag_configure("deletion", foreground="#98272c", background="#fce7e8")

    def _build_commit_and_history(self, parent: ttk.Panedwindow) -> None:
        lower = ttk.Panedwindow(parent, orient=tk.HORIZONTAL)
        parent.add(lower, weight=1)
        commit = ttk.Frame(lower, padding=12, style="Card.TFrame")
        history = ttk.Frame(lower, padding=12, style="Card.TFrame")
        lower.add(commit, weight=2)
        lower.add(history, weight=3)

        ttk.Label(commit, text="コミットメッセージ", style="Title.TLabel").pack(anchor="w", pady=(0, 8))
        self._commit = ttk.Button(commit, text="コミット", style="Accent.TButton")
        self._commit.pack(side=tk.BOTTOM, anchor="e", pady=(8, 0))
        editor = ttk.Frame(commit, style="Card.TFrame")
        editor.pack(fill=tk.BOTH, expand=True)
        self._message = _scrollable_text(editor, font=_FONT, wrap=tk.WORD, height=3, width=25, undo=True)

        ttk.Label(history, text="最近のコミット", style="Title.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))
        self._history = ttk.Treeview(history, columns=("hash", "subject", "author"), show="headings", height=4)
        for key, label, width in (("hash", "ハッシュ", 75), ("subject", "メッセージ", 210), ("author", "作成者", 90)):
            self._history.heading(key, text=label, anchor="w")
            self._history.column(key, width=width, minwidth=55, stretch=key == "subject")
        self._history.grid(row=1, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(history, orient=tk.VERTICAL, command=self._history.yview)
        self._history.configure(yscrollcommand=scrollbar.set)
        scrollbar.grid(row=1, column=1, sticky="ns")
        history.columnconfigure(0, weight=1)
        history.rowconfigure(1, weight=1)

    def _build_footer(self) -> None:
        footer = ttk.Frame(self.root, padding=(19, 7))
        footer.pack(fill=tk.X)
        ttk.Label(footer, textvariable=self._status, style="Status.TLabel").pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._progress = ttk.Progressbar(footer, length=72, mode="indeterminate")

    def connect(self, actions: ViewActions) -> None:
        self._open.configure(command=actions.open_repository)
        self._clone.configure(command=actions.clone)
        self._refresh.configure(command=actions.refresh)
        self._stage.configure(command=actions.stage_all)
        self._commit.configure(command=actions.commit)
        self._push.configure(command=actions.push)
        self._pull.configure(command=actions.pull)
        self._files.bind("<<TreeviewSelect>>", lambda _event: actions.select_change())
        self.root.protocol("WM_DELETE_WINDOW", actions.close)

    def ask_repository(self) -> str:
        return filedialog.askdirectory(parent=self.root, title="Gitリポジトリを選択", mustexist=True)

    def ask_clone(self, submit: Callable[[str, str, str], None]) -> None:
        CloneDialog(self.root, submit)

    def show_repository(self, snapshot: RepositoryState, preserve_selection: bool) -> None:
        selected = self.selected_change() if preserve_selection else None
        self._snapshot = snapshot
        self._repository_label.set(snapshot.path.name or str(snapshot.path))
        self._path_label.set(str(snapshot.path))
        self._branch_label.set(snapshot.branch if snapshot.has_head else f"{snapshot.branch}（コミット前）")
        count = len({change.path for change in snapshot.changes})
        self._change_label.set(f"{count} ファイル" if count else "作業ツリーに変更はありません")
        self._files.delete(*self._files.get_children())
        self._changes_by_row.clear()
        groups = {}
        for change in snapshot.changes:
            groups.setdefault(change.kind, []).append(change)
        for kind, title in _GROUP_LABELS.items():
            changes = groups.get(kind, [])
            if changes:
                group = self._files.insert("", tk.END, text=f"{title} ({len(changes)})", open=True, tags=("group",))
                for change in changes:
                    name = _display_path(change.path)
                    if change.old_path is not None:
                        name = f"{_display_path(change.old_path)} → {name}"
                    label = _CHANGE_LABELS.get(change.code)
                    row = self._files.insert(group, tk.END, text=f"{label}  {name}" if label else name)
                    self._changes_by_row[row] = change
                    if change == selected:
                        self._files.selection_set(row)
                        self._files.see(row)

        self._history.delete(*self._history.get_children())
        if not snapshot.commits:
            self._history.insert("", tk.END, values=("", "コミットはまだありません", ""))
        for commit in snapshot.commits:
            self._history.insert("", tk.END, values=(commit.short_id, commit.subject, commit.author))
        self._update_controls()

    def selected_change(self) -> Change | None:
        selection = self._files.selection()
        return self._changes_by_row.get(selection[0]) if selection else None

    def show_diff(self, change: Change | None, content: str) -> None:
        title = f"{_GROUP_LABELS[change.kind]}  /  {_display_path(change.path)}" if change else "差分"
        self._diff_title.set(title)
        self._diff.configure(state=tk.NORMAL)
        self._diff.delete("1.0", tk.END)
        for tag, lines in groupby(_diff_lines(content), key=lambda item: item[0]):
            self._diff.insert(tk.END, "".join(line for _, line in lines), tag)
        self._diff.configure(state=tk.DISABLED)

    def commit_message(self) -> str:
        return self._message.get("1.0", "end-1c").strip()

    def clear_commit_message(self) -> None:
        self._message.configure(state=tk.NORMAL)
        self._message.delete("1.0", tk.END)
        self._message.edit_reset()
        self._update_controls()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if busy:
            self._progress.pack(side=tk.RIGHT, padx=(8, 0))
            self._progress.start(12)
        else:
            self._progress.stop()
            self._progress.pack_forget()
        self._update_controls()

    def _update_controls(self) -> None:
        snapshot = self._snapshot
        has_unstaged = snapshot and any(change.kind != ChangeKind.STAGED for change in snapshot.changes)
        states = (
            (self._open, True), (self._clone, True), (self._refresh, snapshot),
            (self._stage, has_unstaged), (self._commit, snapshot and snapshot.can_commit),
            (self._pull, snapshot and snapshot.has_remote),
            (self._push, snapshot and snapshot.has_remote and snapshot.has_head),
        )
        for button, enabled in states:
            button.state(("!disabled",) if enabled and not self._busy else ("disabled",))
        self._message.configure(state=tk.NORMAL if snapshot and not self._busy else tk.DISABLED)

    def set_status(self, message: str) -> None:
        self._status.set(message)

    def show_error(self, title: str, message: str) -> None:
        messagebox.showerror(title, message, parent=self.root)

    def show_warning(self, title: str, message: str) -> None:
        messagebox.showwarning(title, message, parent=self.root)
