"""Tkinter widgets and dialogs."""

import tkinter as tk
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk

from .graph import GRAPH_PALETTE, build_graph_layout
from .model import BranchInfo, Change, ChangeKind, CommitSummary, RefKind, RepositoryState, WorktreeInfo


_BACKGROUND = "#edf1f6"
_SURFACE = "#ffffff"
_INK = "#142238"
_MUTED = "#4c5d73"
_BORDER = "#d5dde8"
_ACCENT = "#2154ae"
_SELECT_BG = "#dbe8fe"
_FONT = ("TkDefaultFont", 10)

_GROUP_LABELS = {
    ChangeKind.STAGED: "ステージ済み",
    ChangeKind.UNSTAGED: "未ステージ",
    ChangeKind.UNTRACKED: "未追跡",
    ChangeKind.CONFLICT: "競合",
}
_CHANGE_LABELS = {"A": "追加", "M": "変更", "D": "削除", "R": "名前変更", "C": "コピー", "T": "種類変更"}

_REF_STYLES = {
    RefKind.HEAD: ("#2154ae", "#ffffff", "#19438f"),
    RefKind.LOCAL_BRANCH: ("#e2f6e8", "#146336", "#9ad7b0"),
    RefKind.REMOTE_BRANCH: ("#e8eef8", "#2b4c7e", "#b8cae6"),
    RefKind.TAG: ("#fef3c7", "#92400e", "#f5c96a"),
}


@dataclass(frozen=True)
class ViewActions:
    open_repository: Callable[[], None]
    clone: Callable[[], None]
    refresh: Callable[[], None]
    switch_branch: Callable[[BranchInfo], None]
    create_branch: Callable[[], None]
    switch_worktree: Callable[[Path], None]
    manage_worktrees: Callable[[], None]
    stage_selected: Callable[[], None]
    stage_all: Callable[[], None]
    unstage_selected: Callable[[], None]
    unstage_all: Callable[[], None]
    commit: Callable[[], None]
    push: Callable[[], None]
    pull: Callable[[], None]
    select_change: Callable[[], None]
    select_commit: Callable[[], None]
    toggle_graph_scope: Callable[[], None]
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
        elif not in_hunk and line.startswith((
            "+++ ", "--- ", "index ", "Binary files ", "rename ",
            "commit ", "Author:", "Date:", "Merge:",
        )):
            tag = "header"
        yield tag, line


def _scrollable_text(parent: ttk.Frame, **options) -> tk.Text:
    text = tk.Text(
        parent, relief="flat", padx=10, pady=8, background=_SURFACE,
        foreground=_INK, insertbackground=_INK, selectbackground=_SELECT_BG,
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


class CommitGraphCanvas(ttk.Frame):
    _ROW_HEIGHT = 28
    _LANE_WIDTH = 16
    _LEFT_PAD = 14
    _NODE_RADIUS = 4

    def __init__(self, parent: ttk.Frame):
        super().__init__(parent, style="Surface.TFrame")
        self._commits: tuple[CommitSummary, ...] = ()
        self._selected_id: str | None = None
        self._on_select: Callable[[], None] | None = None
        self._row_rects: dict[str, int] = {}

        self._body_font = tkfont.Font(root=self, family="TkDefaultFont", size=9)
        self._badge_font = tkfont.Font(root=self, family="TkDefaultFont", size=8, weight="bold")
        self._hash_font = tkfont.Font(root=self, family="TkFixedFont", size=9)

        self._canvas = tk.Canvas(
            self, background=_SURFACE, highlightthickness=0, bd=0,
        )
        vertical = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self._canvas.yview)
        horizontal = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self._canvas.xview)
        self._canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self._canvas.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self._canvas.bind("<Button-1>", self._handle_click)
        self._canvas.bind("<MouseWheel>", self._handle_wheel)
        self._canvas.bind("<Configure>", self._handle_resize)

    def set_on_select(self, callback: Callable[[], None]) -> None:
        self._on_select = callback

    def set_commits(
        self, commits: tuple[CommitSummary, ...], preserve_selection: bool
    ) -> None:
        previous = self._selected_id if preserve_selection else None
        self._commits = commits
        ids = {commit.commit_id for commit in commits}
        self._selected_id = previous if previous in ids else None
        self._redraw()

    def selected_commit(self) -> CommitSummary | None:
        if self._selected_id is None:
            return None
        for commit in self._commits:
            if commit.commit_id == self._selected_id:
                return commit
        return None

    def clear_selection(self) -> None:
        if self._selected_id is None:
            return
        self._selected_id = None
        self._update_selection_highlight()

    def _lane_x(self, column: int) -> float:
        return self._LEFT_PAD + column * self._LANE_WIDTH

    def _handle_click(self, event: tk.Event) -> None:
        if not self._commits:
            return
        row_index = int(self._canvas.canvasy(event.y) // self._ROW_HEIGHT)
        if 0 <= row_index < len(self._commits):
            self._selected_id = self._commits[row_index].commit_id
            self._update_selection_highlight()
            if self._on_select is not None:
                self._on_select()

    def _handle_wheel(self, event: tk.Event) -> None:
        if not self._commits:
            return
        steps = -1 if event.delta > 0 else 1
        self._canvas.yview_scroll(steps * 2, "units")

    def _handle_resize(self, _event: tk.Event) -> None:
        if not self._commits:
            return
        width = max(self._canvas.winfo_width(), self._content_width)
        for rect_id in self._row_rects.values():
            x0, y0, _x1, y1 = self._canvas.coords(rect_id)
            self._canvas.coords(rect_id, x0, y0, width, y1)

    def _update_selection_highlight(self) -> None:
        for commit_id, rect_id in self._row_rects.items():
            fill = _SELECT_BG if commit_id == self._selected_id else _SURFACE
            self._canvas.itemconfigure(rect_id, fill=fill)

    def _redraw(self) -> None:
        self._canvas.delete("all")
        self._row_rects.clear()
        self._content_width = 360

        if not self._commits:
            self._canvas.create_text(
                12, 16, text="コミットはまだありません", anchor="w",
                fill=_MUTED, font=self._body_font,
            )
            self._canvas.configure(scrollregion=(0, 0, 240, 40))
            return

        layout = build_graph_layout(self._commits)
        graph_width = self._LEFT_PAD + max(layout.max_columns, 1) * self._LANE_WIDTH + 10
        row_height = self._ROW_HEIGHT
        max_x = max(self._canvas.winfo_width(), graph_width + 320)

        for row_index, row in enumerate(layout.rows):
            y_top = row_index * row_height
            y_mid = y_top + row_height / 2
            y_bot = y_top + row_height
            commit = row.commit

            bg_fill = _SELECT_BG if commit.commit_id == self._selected_id else _SURFACE
            rect_id = self._canvas.create_rectangle(
                0, y_top, max_x, y_bot, fill=bg_fill, outline="",
            )
            self._row_rects[commit.commit_id] = rect_id

            # Subtle separator line between rows.
            self._canvas.create_line(0, y_bot - 1, max_x, y_bot - 1, fill="#f2f5f9")

            # Pass-through lanes (vertical lines from top to bottom).
            for lane_col, color_idx in row.pass_through:
                x = self._lane_x(lane_col)
                self._canvas.create_line(
                    x, y_top, x, y_bot, fill=GRAPH_PALETTE[color_idx], width=2,
                )

            # Incoming edges (from top edge to this commit node).
            for edge in row.incoming:
                x0 = self._lane_x(edge.from_col)
                x1 = self._lane_x(edge.to_col)
                color = GRAPH_PALETTE[edge.color_index]
                if edge.from_col == edge.to_col:
                    self._canvas.create_line(x0, y_top, x1, y_mid, fill=color, width=2)
                else:
                    self._canvas.create_line(
                        x0, y_top, x0, y_top + row_height * 0.35, x1, y_mid,
                        fill=color, width=2, smooth=True,
                    )

            # Outgoing edges (from this commit node to bottom edge).
            for edge in row.outgoing:
                x0 = self._lane_x(edge.from_col)
                x1 = self._lane_x(edge.to_col)
                color = GRAPH_PALETTE[edge.color_index]
                if edge.from_col == edge.to_col:
                    self._canvas.create_line(x0, y_mid, x1, y_bot, fill=color, width=2)
                else:
                    self._canvas.create_line(
                        x0, y_mid, x1, y_mid + row_height * 0.35, x1, y_bot,
                        fill=color, width=2, smooth=True,
                    )

            # Commit node circle.
            node_x = self._lane_x(row.column)
            node_color = GRAPH_PALETTE[row.color_index]
            r = self._NODE_RADIUS
            if commit.is_head:
                self._canvas.create_oval(
                    node_x - r - 2, y_mid - r - 2, node_x + r + 2, y_mid + r + 2,
                    fill=_SURFACE, outline=node_color, width=2,
                )
                self._canvas.create_oval(
                    node_x - r + 1, y_mid - r + 1, node_x + r - 1, y_mid + r - 1,
                    fill=node_color, outline="",
                )
            else:
                self._canvas.create_oval(
                    node_x - r, y_mid - r, node_x + r, y_mid + r,
                    fill=node_color, outline=_SURFACE, width=1.5,
                )

            # Text and ref badges.
            cursor_x = graph_width
            hash_text = commit.short_id
            self._canvas.create_text(
                cursor_x, y_mid, text=hash_text, anchor="w",
                fill=_MUTED, font=self._hash_font,
            )
            cursor_x += self._hash_font.measure(hash_text) + 10

            for ref in commit.refs:
                bg, fg, outline = _REF_STYLES[ref.kind]
                text_w = self._badge_font.measure(ref.name)
                pad_x = 6
                badge_w = text_w + pad_x * 2
                self._canvas.create_rectangle(
                    cursor_x, y_mid - 8, cursor_x + badge_w, y_mid + 8,
                    fill=bg, outline=outline, width=1,
                )
                self._canvas.create_text(
                    cursor_x + pad_x, y_mid, text=ref.name, anchor="w",
                    fill=fg, font=self._badge_font,
                )
                cursor_x += badge_w + 6

            subject = commit.subject.replace("\n", " ")
            self._canvas.create_text(
                cursor_x, y_mid, text=subject, anchor="w",
                fill=_INK, font=self._body_font,
            )
            cursor_x += self._body_font.measure(subject) + 12

            meta = f"{commit.author}  {commit.authored_date}".strip()
            if meta:
                self._canvas.create_text(
                    cursor_x, y_mid, text=meta, anchor="w",
                    fill=_MUTED, font=self._body_font,
                )
                cursor_x += self._body_font.measure(meta) + 16

            max_x = max(max_x, int(cursor_x))

        self._content_width = max_x
        for rect_id in self._row_rects.values():
            x0, y0, _x1, y1 = self._canvas.coords(rect_id)
            self._canvas.coords(rect_id, x0, y0, max_x, y1)

        total_height = len(layout.rows) * row_height
        self._canvas.configure(scrollregion=(0, 0, max_x, total_height))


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


class CreateBranchDialog(tk.Toplevel):
    _HEAD_OPTION = "現在の HEAD"

    def __init__(
        self,
        parent: tk.Tk,
        snapshot: RepositoryState,
        submit: Callable[[str, str], None],
    ):
        super().__init__(parent, padx=16, pady=14, background=_SURFACE)
        self.title("新規ブランチを作成")
        self.transient(parent)
        self.resizable(True, False)
        self.columnconfigure(1, weight=1)

        self._branch_name = tk.StringVar(self)
        self._start = tk.StringVar(self, self._HEAD_OPTION)

        ttk.Label(self, text="新しいブランチ名").grid(row=0, column=0, sticky="w", padx=(0, 12), pady=6)
        name_entry = ttk.Entry(self, textvariable=self._branch_name, width=38)
        name_entry.grid(row=0, column=1, sticky="ew", pady=6)
        name_entry.focus_set()

        start_options = [self._HEAD_OPTION, *(branch.name for branch in snapshot.branches)]
        ttk.Label(self, text="分岐元").grid(row=1, column=0, sticky="w", padx=(0, 12), pady=6)
        ttk.Combobox(
            self, textvariable=self._start, values=start_options, state="readonly", width=36,
        ).grid(row=1, column=1, sticky="ew", pady=6)

        buttons = ttk.Frame(self, style="Surface.TFrame")
        buttons.grid(row=2, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="キャンセル", command=self.destroy).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(
            buttons, text="作成して切り替え", style="Accent.TButton",
            command=lambda: self._submit(submit),
        ).pack(side=tk.LEFT)
        self.bind("<Return>", lambda _event: self._submit(submit))
        self.bind("<Escape>", lambda _event: self.destroy())
        self.grab_set()

    def _submit(self, submit: Callable[[str, str], None]) -> None:
        name = self._branch_name.get().strip()
        if not name:
            messagebox.showwarning("入力が必要です", "ブランチ名を入力してください。", parent=self)
            return
        start = self._start.get().strip()
        start_point = "" if start == self._HEAD_OPTION else start
        self.destroy()
        submit(name, start_point)


class WorktreeDialog(tk.Toplevel):
    def __init__(
        self,
        parent: tk.Tk,
        snapshot: RepositoryState,
        on_switch: Callable[[Path], None],
        on_add: Callable[[str, str, str, bool], None],
        on_remove: Callable[[Path, bool], None],
    ):
        super().__init__(parent, padx=16, pady=14, background=_SURFACE)
        self.title("Worktree 管理")
        self.transient(parent)
        self.geometry("760x520")
        self.minsize(640, 460)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        self._on_switch = on_switch
        self._on_add = on_add
        self._on_remove = on_remove
        self._worktrees_by_row: dict[str, WorktreeInfo] = {}
        self._force_remove = tk.BooleanVar(self, False)

        ttk.Label(self, text="Worktree 一覧", style="Title.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))

        list_frame = ttk.Frame(self, style="Surface.TFrame")
        list_frame.grid(row=1, column=0, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)

        self._tree = ttk.Treeview(
            list_frame,
            columns=("name", "branch", "status", "path"),
            show="headings",
            selectmode="browse",
            height=6,
        )
        for key, heading, width, stretch in (
            ("name", "フォルダー", 130, False),
            ("branch", "ブランチ", 150, False),
            ("status", "状態", 120, False),
            ("path", "パス", 280, True),
        ):
            self._tree.heading(key, text=heading, anchor="w")
            self._tree.column(key, width=width, minwidth=80, stretch=stretch)
        self._tree.grid(row=0, column=0, sticky="nsew")
        vscroll = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=vscroll.set)
        vscroll.grid(row=0, column=1, sticky="ns")

        for wt in snapshot.worktrees:
            flags = []
            if wt.is_main:
                flags.append("メイン")
            if wt.is_current:
                flags.append("現在")
            if wt.is_locked:
                flags.append("ロック")
            if wt.is_prunable:
                flags.append("消失")
            row = self._tree.insert(
                "", tk.END,
                values=(wt.path.name or str(wt.path), wt.display_branch, " / ".join(flags) or "リンク", str(wt.path)),
            )
            self._worktrees_by_row[row] = wt

        actions = ttk.Frame(self, style="Surface.TFrame")
        actions.grid(row=2, column=0, sticky="ew", pady=(8, 12))
        self._switch_btn = ttk.Button(actions, text="この Worktree に切替", command=self._handle_switch)
        self._remove_btn = ttk.Button(actions, text="選択を削除", command=self._handle_remove)
        self._force_check = ttk.Checkbutton(
            actions, text="未コミット変更を破棄して強制削除 (--force)",
            variable=self._force_remove, style="Surface.TCheckbutton",
        )
        self._switch_btn.pack(side=tk.LEFT, padx=(0, 8))
        self._remove_btn.pack(side=tk.LEFT, padx=(0, 12))
        self._force_check.pack(side=tk.LEFT)

        ttk.Separator(self, orient=tk.HORIZONTAL).grid(row=3, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(self, text="新規 Worktree を作成", style="Title.TLabel").grid(row=4, column=0, sticky="w", pady=(0, 6))

        form = ttk.Frame(self, style="Surface.TFrame")
        form.grid(row=5, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)

        self._parent_dir = tk.StringVar(self, str(snapshot.path.parent))
        self._folder_name = tk.StringVar(self)
        self._mode = tk.StringVar(self, "new")
        self._new_branch = tk.StringVar(self)

        available_branches = [
            branch.name
            for branch in snapshot.branches
            if branch.is_remote or (not branch.is_current and branch.worktree_path is None)
        ]
        self._existing_branch = tk.StringVar(self, available_branches[0] if available_branches else "")

        ttk.Label(form, text="保存先の親フォルダー").grid(row=0, column=0, sticky="w", padx=(0, 12), pady=4)
        ttk.Entry(form, textvariable=self._parent_dir).grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Button(form, text="参照…", command=self._browse).grid(row=0, column=2, padx=(8, 0), pady=4)

        ttk.Label(form, text="フォルダー名").grid(row=1, column=0, sticky="w", padx=(0, 12), pady=4)
        ttk.Entry(form, textvariable=self._folder_name).grid(row=1, column=1, columnspan=2, sticky="ew", pady=4)

        mode_row = ttk.Frame(form, style="Surface.TFrame")
        mode_row.grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 4))
        ttk.Radiobutton(
            mode_row, text="新規ブランチを作成", value="new",
            variable=self._mode, command=self._sync_mode, style="Surface.TRadiobutton",
        ).pack(side=tk.LEFT, padx=(0, 16))
        self._existing_radio = ttk.Radiobutton(
            mode_row, text="既存ブランチを割り当て", value="existing",
            variable=self._mode, command=self._sync_mode, style="Surface.TRadiobutton",
        )
        self._existing_radio.pack(side=tk.LEFT)
        if not available_branches:
            self._existing_radio.state(("disabled",))

        ttk.Label(form, text="新規ブランチ名").grid(row=3, column=0, sticky="w", padx=(0, 12), pady=4)
        self._new_branch_entry = ttk.Entry(form, textvariable=self._new_branch)
        self._new_branch_entry.grid(row=3, column=1, columnspan=2, sticky="ew", pady=4)

        ttk.Label(form, text="既存ブランチ").grid(row=4, column=0, sticky="w", padx=(0, 12), pady=4)
        self._existing_combo = ttk.Combobox(
            form, textvariable=self._existing_branch, values=available_branches, state="readonly",
        )
        self._existing_combo.grid(row=4, column=1, columnspan=2, sticky="ew", pady=4)

        footer = ttk.Frame(self, style="Surface.TFrame")
        footer.grid(row=6, column=0, sticky="e", pady=(12, 0))
        ttk.Button(footer, text="閉じる", command=self.destroy).pack(side=tk.LEFT, padx=(0, 8))
        self._add_btn = ttk.Button(
            footer, text="作成して切り替え", style="Accent.TButton", command=self._handle_add,
        )
        self._add_btn.pack(side=tk.LEFT)
        if not snapshot.has_head:
            self._add_btn.state(("disabled",))

        self._tree.bind("<<TreeviewSelect>>", lambda _event: self._sync_selection())
        self.bind("<Escape>", lambda _event: self.destroy())
        self._sync_selection()
        self._sync_mode()
        self.grab_set()

    def _selected_worktree(self) -> WorktreeInfo | None:
        selection = self._tree.selection()
        return self._worktrees_by_row.get(selection[0]) if selection else None

    def _sync_selection(self) -> None:
        wt = self._selected_worktree()
        can_switch = bool(wt and not wt.is_current and not wt.is_bare)
        can_remove = bool(wt and wt.can_remove)
        self._switch_btn.state(("!disabled",) if can_switch else ("disabled",))
        self._remove_btn.state(("!disabled",) if can_remove else ("disabled",))

    def _sync_mode(self) -> None:
        is_new = self._mode.get() == "new"
        self._new_branch_entry.state(("!disabled",) if is_new else ("disabled",))
        self._existing_combo.configure(state="disabled" if is_new else "readonly")

    def _browse(self) -> None:
        path = filedialog.askdirectory(parent=self, title="保存先の親フォルダーを選択", mustexist=True)
        if path:
            self._parent_dir.set(path)

    def _handle_switch(self) -> None:
        wt = self._selected_worktree()
        if wt is None or wt.is_current or wt.is_bare:
            return
        self.destroy()
        self._on_switch(wt.path)

    def _handle_remove(self) -> None:
        wt = self._selected_worktree()
        if wt is None or not wt.can_remove:
            return
        force = self._force_remove.get()
        if force:
            confirmed = messagebox.askyesno(
                "Worktree の強制削除",
                f"次の Worktree を強制削除（--force）します。\n未コミットの変更や未追跡ファイルはすべて失われます。\n\n"
                f"パス: {wt.path}\nブランチ: {wt.display_branch}\n\n本当に削除しますか？",
                icon="warning",
                parent=self,
            )
        else:
            confirmed = messagebox.askyesno(
                "Worktree の削除",
                f"次の Worktree を削除しますか？\n\nパス: {wt.path}\nブランチ: {wt.display_branch}",
                parent=self,
            )
        if not confirmed:
            return
        self.destroy()
        self._on_remove(wt.path, force)

    def _handle_add(self) -> None:
        parent_dir = self._parent_dir.get().strip()
        folder = self._folder_name.get().strip()
        create_new = self._mode.get() == "new"
        branch = self._new_branch.get().strip() if create_new else self._existing_branch.get().strip()
        if not parent_dir or not folder or not branch:
            messagebox.showwarning(
                "入力が必要です",
                "親フォルダー・フォルダー名・ブランチ名を入力してください。",
                parent=self,
            )
            return
        self.destroy()
        self._on_add(parent_dir, folder, branch, create_new)


class GitView:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("GiTkinter")
        self.root.geometry("1220x780")
        self.root.minsize(920, 640)
        self.root.configure(background=_BACKGROUND)
        self._snapshot: RepositoryState | None = None
        self._busy = False
        self._changes_by_row: dict[str, Change] = {}
        self._branch_choices: list[BranchInfo] = []
        self._worktree_choices: list[WorktreeInfo] = []
        self._actions: ViewActions | None = None
        self._repository_label = tk.StringVar(root, "リポジトリ未選択")
        self._branch_value = tk.StringVar(root)
        self._worktree_value = tk.StringVar(root)
        self._path_label = tk.StringVar(root, "ローカルリポジトリを開くか、クローンしてください。")
        self._change_label = tk.StringVar(root)
        self._diff_title = tk.StringVar(root, "差分")
        self._status = tk.StringVar(root, "準備完了")
        self._graph_scope = tk.StringVar(root, "all")

        self._configure_styles()
        self._build_header()
        self._build_workspace()
        self._build_footer()
        self._update_controls()
        self.show_diff(None, "変更ファイルまたはコミットを選択すると、ここに差分が表示されます。")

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
        style.configure("Surface.TRadiobutton", background=_SURFACE, foreground=_INK)
        style.configure("Surface.TCheckbutton", background=_SURFACE, foreground=_INK)
        style.configure("TButton", background="#f3f6fc", bordercolor=_BORDER, padding=(10, 6))
        style.map("TButton", background=[("active", "#e4edfc")])
        style.configure("Accent.TButton", background=_ACCENT, foreground="#ffffff", bordercolor=_ACCENT)
        style.map(
            "Accent.TButton",
            background=[("disabled", "#e5ebf3"), ("active", "#19438f")],
            foreground=[("disabled", "#677990"), ("!disabled", "#ffffff")],
        )
        style.configure("Treeview", rowheight=27, background=_SURFACE, fieldbackground=_SURFACE, borderwidth=0)
        style.map("Treeview", background=[("selected", _SELECT_BG)], foreground=[("selected", _INK)])
        style.configure("Treeview.Heading", padding=(6, 4), font=("TkDefaultFont", 9, "bold"))

    def _build_header(self) -> None:
        header = ttk.Frame(self.root, padding=(20, 12), style="Surface.TFrame")
        header.pack(fill=tk.X)
        ttk.Label(header, text="GiTkinter", style="Header.TLabel").pack(side=tk.LEFT, padx=(0, 24))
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
        top_row = ttk.Frame(info, style="Surface.TFrame")
        top_row.grid(row=0, column=0, sticky="ew")
        ttk.Label(top_row, textvariable=self._repository_label, style="Title.TLabel").pack(side=tk.LEFT, padx=(0, 16))

        ttk.Label(top_row, text="ブランチ:", style="Muted.TLabel").pack(side=tk.LEFT, padx=(0, 4))
        self._branch_combo = ttk.Combobox(
            top_row, textvariable=self._branch_value, state="disabled", width=26,
        )
        self._branch_combo.pack(side=tk.LEFT, padx=(0, 6))
        self._new_branch = ttk.Button(top_row, text="新規ブランチ…")
        self._new_branch.pack(side=tk.LEFT, padx=(0, 16))

        ttk.Label(top_row, text="Worktree:", style="Muted.TLabel").pack(side=tk.LEFT, padx=(0, 4))
        self._worktree_combo = ttk.Combobox(
            top_row, textvariable=self._worktree_value, state="disabled", width=24,
        )
        self._worktree_combo.pack(side=tk.LEFT, padx=(0, 6))
        self._manage_worktrees = ttk.Button(top_row, text="管理…")
        self._manage_worktrees.pack(side=tk.LEFT)

        info.columnconfigure(0, weight=1)
        path = ttk.Label(info, textvariable=self._path_label, style="Muted.TLabel", width=1)
        path.grid(row=1, column=0, sticky="ew", pady=(5, 0))

        panels = ttk.Panedwindow(workspace, orient=tk.HORIZONTAL)
        panels.pack(fill=tk.BOTH, expand=True)
        changes = ttk.Frame(panels, padding=12, style="Card.TFrame", width=310)
        detail = ttk.Panedwindow(panels, orient=tk.VERTICAL)
        panels.add(changes, weight=1)
        panels.add(detail, weight=3)
        self._build_changes(changes)
        self._build_diff(detail)
        self._build_commit_and_graph(detail)

    def _build_changes(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text="変更ファイル", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(parent, textvariable=self._change_label, style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(3, 8))
        self._files = ttk.Treeview(parent, show="tree", selectmode="extended", height=9)
        self._files.column("#0", width=285, minwidth=240)
        self._files.tag_configure("group", foreground=_ACCENT, font=("TkDefaultFont", 10, "bold"))
        self._files.grid(row=2, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=self._files.yview)
        self._files.configure(yscrollcommand=vertical.set)
        vertical.grid(row=2, column=1, sticky="ns")

        buttons = ttk.Frame(parent, style="Surface.TFrame")
        buttons.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        buttons.columnconfigure(0, weight=1)
        buttons.columnconfigure(1, weight=1)

        self._stage_selected = ttk.Button(buttons, text="選択をステージ")
        self._stage_all = ttk.Button(buttons, text="すべてステージ")
        self._unstage_selected = ttk.Button(buttons, text="選択を解除")
        self._unstage_all = ttk.Button(buttons, text="すべて解除")

        self._stage_selected.grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=(0, 6))
        self._stage_all.grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=(0, 6))
        self._unstage_selected.grid(row=1, column=0, sticky="ew", padx=(0, 4))
        self._unstage_all.grid(row=1, column=1, sticky="ew", padx=(4, 0))

        self._file_menu = tk.Menu(self.root, tearoff=0)
        self._file_menu.add_command(label="選択をステージ")
        self._file_menu.add_command(label="選択を解除")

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

    def _build_commit_and_graph(self, parent: ttk.Panedwindow) -> None:
        lower = ttk.Panedwindow(parent, orient=tk.HORIZONTAL)
        parent.add(lower, weight=2)
        commit = ttk.Frame(lower, padding=12, style="Card.TFrame")
        graph_card = ttk.Frame(lower, padding=12, style="Card.TFrame")
        lower.add(commit, weight=2)
        lower.add(graph_card, weight=4)

        ttk.Label(commit, text="コミットメッセージ", style="Title.TLabel").pack(anchor="w", pady=(0, 8))
        self._commit = ttk.Button(commit, text="コミット", style="Accent.TButton")
        self._commit.pack(side=tk.BOTTOM, anchor="e", pady=(8, 0))
        editor = ttk.Frame(commit, style="Card.TFrame")
        editor.pack(fill=tk.BOTH, expand=True)
        self._message = _scrollable_text(editor, font=_FONT, wrap=tk.WORD, height=3, width=25, undo=True)

        header = ttk.Frame(graph_card, style="Surface.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(header, text="コミットグラフ", style="Title.TLabel").pack(side=tk.LEFT)
        self._scope_current = ttk.Radiobutton(
            header, text="現在のブランチ", value="current",
            variable=self._graph_scope, style="Surface.TRadiobutton",
        )
        self._scope_all = ttk.Radiobutton(
            header, text="全ブランチ", value="all",
            variable=self._graph_scope, style="Surface.TRadiobutton",
        )
        self._scope_current.pack(side=tk.RIGHT)
        self._scope_all.pack(side=tk.RIGHT, padx=(0, 10))

        self._graph = CommitGraphCanvas(graph_card)
        self._graph.grid(row=1, column=0, sticky="nsew")
        graph_card.columnconfigure(0, weight=1)
        graph_card.rowconfigure(1, weight=1)

    def _build_footer(self) -> None:
        footer = ttk.Frame(self.root, padding=(19, 7))
        footer.pack(fill=tk.X)
        ttk.Label(footer, textvariable=self._status, style="Status.TLabel").pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._progress = ttk.Progressbar(footer, length=72, mode="indeterminate")

    def connect(self, actions: ViewActions) -> None:
        self._actions = actions
        self._open.configure(command=actions.open_repository)
        self._clone.configure(command=actions.clone)
        self._refresh.configure(command=actions.refresh)
        self._new_branch.configure(command=actions.create_branch)
        self._manage_worktrees.configure(command=actions.manage_worktrees)
        self._branch_combo.bind("<<ComboboxSelected>>", self._handle_branch_selected)
        self._worktree_combo.bind("<<ComboboxSelected>>", self._handle_worktree_selected)
        self._stage_selected.configure(command=actions.stage_selected)
        self._stage_all.configure(command=actions.stage_all)
        self._unstage_selected.configure(command=actions.unstage_selected)
        self._unstage_all.configure(command=actions.unstage_all)
        self._commit.configure(command=actions.commit)
        self._push.configure(command=actions.push)
        self._pull.configure(command=actions.pull)
        self._scope_all.configure(command=actions.toggle_graph_scope)
        self._scope_current.configure(command=actions.toggle_graph_scope)
        self._file_menu.entryconfigure(0, command=actions.stage_selected)
        self._file_menu.entryconfigure(1, command=actions.unstage_selected)
        self._files.bind("<<TreeviewSelect>>", lambda _event: actions.select_change())
        self._files.bind("<Double-1>", self._handle_file_double_click)
        self._files.bind("<Button-3>", self._handle_file_context_menu)
        self._graph.set_on_select(actions.select_commit)
        self.root.protocol("WM_DELETE_WINDOW", actions.close)

    def _handle_branch_selected(self, _event: tk.Event) -> None:
        if self._busy or self._actions is None:
            return
        index = self._branch_combo.current()
        if 0 <= index < len(self._branch_choices):
            self._actions.switch_branch(self._branch_choices[index])

    def _handle_worktree_selected(self, _event: tk.Event) -> None:
        if self._busy or self._actions is None:
            return
        index = self._worktree_combo.current()
        if 0 <= index < len(self._worktree_choices):
            self._actions.switch_worktree(self._worktree_choices[index].path)

    def _handle_file_double_click(self, event: tk.Event) -> None:
        if self._busy or self._actions is None:
            return
        row = self._files.identify_row(event.y)
        change = self._changes_by_row.get(row)
        if change is None:
            return
        self._files.selection_set(row)
        if change.kind is ChangeKind.STAGED:
            self._actions.unstage_selected()
        else:
            self._actions.stage_selected()

    def _handle_file_context_menu(self, event: tk.Event) -> None:
        if self._busy or self._actions is None:
            return
        row = self._files.identify_row(event.y)
        if row in self._changes_by_row and row not in self._files.selection():
            self._files.selection_set(row)
        changes = self.selected_changes()
        if not changes:
            return
        can_stage = any(change.kind is not ChangeKind.STAGED for change in changes)
        can_unstage = any(change.kind is ChangeKind.STAGED for change in changes)
        self._file_menu.entryconfigure(0, state=tk.NORMAL if can_stage else tk.DISABLED)
        self._file_menu.entryconfigure(1, state=tk.NORMAL if can_unstage else tk.DISABLED)
        try:
            self._file_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._file_menu.grab_release()

    def ask_repository(self) -> str:
        return filedialog.askdirectory(parent=self.root, title="Gitリポジトリを選択", mustexist=True)

    def ask_clone(self, submit: Callable[[str, str, str], None]) -> None:
        CloneDialog(self.root, submit)

    def ask_create_branch(
        self, snapshot: RepositoryState, submit: Callable[[str, str], None]
    ) -> None:
        CreateBranchDialog(self.root, snapshot, submit)

    def ask_manage_worktrees(
        self,
        snapshot: RepositoryState,
        on_switch: Callable[[Path], None],
        on_add: Callable[[str, str, str, bool], None],
        on_remove: Callable[[Path, bool], None],
    ) -> None:
        WorktreeDialog(self.root, snapshot, on_switch, on_add, on_remove)

    def ask_confirm(self, title: str, message: str, *, warning: bool = False) -> bool:
        return messagebox.askyesno(
            title, message, icon="warning" if warning else "question", parent=self.root
        )

    def graph_all_branches(self) -> bool:
        return self._graph_scope.get() == "all"

    def sync_selectors(self) -> None:
        snapshot = self._snapshot
        if snapshot is None:
            self._branch_choices = []
            self._worktree_choices = []
            self._branch_combo.configure(values=())
            self._worktree_combo.configure(values=())
            self._branch_value.set("")
            self._worktree_value.set("")
            return

        self._branch_choices = list(snapshot.branches)
        branch_labels: list[str] = []
        current_branch_label = snapshot.branch if snapshot.has_head else f"{snapshot.branch}（コミット前）"
        for branch in self._branch_choices:
            if branch.is_remote:
                label = f"{branch.name}（リモート）"
            elif branch.worktree_path is not None:
                wt_name = branch.worktree_path.name or str(branch.worktree_path)
                label = f"{branch.name}（別 worktree: {wt_name}）"
            else:
                label = branch.name
            branch_labels.append(label)
            if branch.is_current:
                current_branch_label = label
        self._branch_combo.configure(values=branch_labels)
        self._branch_value.set(current_branch_label)

        self._worktree_choices = [wt for wt in snapshot.worktrees if not wt.is_bare]
        wt_labels: list[str] = []
        current_wt_label = snapshot.path.name or str(snapshot.path)
        for wt in self._worktree_choices:
            suffix = " [メイン]" if wt.is_main else ""
            label = f"{wt.path.name or str(wt.path)} ({wt.display_branch}){suffix}"
            wt_labels.append(label)
            if wt.is_current:
                current_wt_label = label
        self._worktree_combo.configure(values=wt_labels)
        self._worktree_value.set(current_wt_label)

    def show_repository(self, snapshot: RepositoryState, preserve_selection: bool) -> None:
        selected = set(self.selected_changes()) if preserve_selection else set()
        self._snapshot = snapshot
        self._graph_scope.set("all" if snapshot.graph_all_branches else "current")
        self._repository_label.set(snapshot.path.name or str(snapshot.path))
        self._path_label.set(str(snapshot.path))
        self.sync_selectors()
        count = len({change.path for change in snapshot.changes})
        self._change_label.set(f"{count} ファイル" if count else "作業ツリーに変更はありません")
        self._files.delete(*self._files.get_children())
        self._changes_by_row.clear()
        groups: dict[ChangeKind, list[Change]] = {}
        for change in snapshot.changes:
            groups.setdefault(change.kind, []).append(change)
        restored_rows: list[str] = []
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
                    if change in selected:
                        restored_rows.append(row)
        if restored_rows:
            self._files.selection_set(restored_rows)
            self._files.see(restored_rows[0])

        self._graph.set_commits(snapshot.commits, preserve_selection)
        self._update_controls()

    def selected_changes(self) -> tuple[Change, ...]:
        return tuple(
            self._changes_by_row[row]
            for row in self._files.selection()
            if row in self._changes_by_row
        )

    def selected_commit(self) -> CommitSummary | None:
        return self._graph.selected_commit()

    def clear_file_selection(self) -> None:
        if self._files.selection():
            self._files.selection_remove(*self._files.selection())
        self._update_controls()

    def clear_commit_selection(self) -> None:
        self._graph.clear_selection()

    def update_selection_controls(self) -> None:
        self._update_controls()

    def show_diff(self, change: Change | None, content: str) -> None:
        title = f"{_GROUP_LABELS[change.kind]}  /  {_display_path(change.path)}" if change else "差分"
        self.show_text_diff(title, content)

    def show_commit_diff(self, commit: CommitSummary, content: str) -> None:
        self.show_text_diff(f"コミット  {commit.short_id}  /  {commit.subject}", content)

    def show_text_diff(self, title: str, content: str) -> None:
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
        selected = self.selected_changes()
        can_stage_selected = bool(snapshot and any(change.kind is not ChangeKind.STAGED for change in selected))
        can_unstage_selected = bool(snapshot and any(change.kind is ChangeKind.STAGED for change in selected))
        states = (
            (self._open, True),
            (self._clone, True),
            (self._refresh, bool(snapshot)),
            (self._new_branch, bool(snapshot and snapshot.has_head)),
            (self._manage_worktrees, bool(snapshot)),
            (self._stage_selected, can_stage_selected),
            (self._stage_all, bool(snapshot and snapshot.has_unstaged)),
            (self._unstage_selected, can_unstage_selected),
            (self._unstage_all, bool(snapshot and snapshot.has_staged)),
            (self._commit, bool(snapshot and snapshot.can_commit)),
            (self._pull, bool(snapshot and snapshot.has_remote)),
            (self._push, bool(snapshot and snapshot.has_remote and snapshot.has_head)),
            (self._scope_all, bool(snapshot)),
            (self._scope_current, bool(snapshot)),
        )
        for widget, enabled in states:
            widget.state(("!disabled",) if enabled and not self._busy else ("disabled",))
        branch_enabled = bool(snapshot and snapshot.has_head and self._branch_choices and not self._busy)
        wt_enabled = bool(snapshot and len(self._worktree_choices) > 1 and not self._busy)
        self._branch_combo.configure(state="readonly" if branch_enabled else "disabled")
        self._worktree_combo.configure(state="readonly" if wt_enabled else "disabled")
        self._message.configure(state=tk.NORMAL if snapshot and not self._busy else tk.DISABLED)

    def set_status(self, message: str) -> None:
        self._status.set(message)

    def show_error(self, title: str, message: str) -> None:
        messagebox.showerror(title, message, parent=self.root)

    def show_warning(self, title: str, message: str) -> None:
        messagebox.showwarning(title, message, parent=self.root)
