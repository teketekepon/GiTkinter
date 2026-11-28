# `test_model.py` ユニットテスト仕様書

## 概要

- **テストファイル**: `tests/test_model.py`
- **テストクラス**: `RepositoryDiffTests` (`unittest.TestCase`)
- **主なテスト対象**: `gitkinter.model.GitRepository` および関連データモデル（`Change`, `ChangeKind`, `RefKind`, `RepositoryState`, `BranchInfo`, `WorktreeInfo`）
- **実行コマンド**:
  ```powershell
  .\.uv\uv.exe run --locked python -m unittest tests.test_model -v
  ```

## 共通セットアップ (`setUp`)

各テストケース実行前に、独立した一時ディレクトリ（`TemporaryDirectory`）で以下を初期化します。

1. 初期ブランチ `main` の空の Git リポジトリを作成（`Repo.init(..., initial_branch="main")`）。
2. テスト用の `user.name` (`GiTkinter Tests`) および `user.email` (`gitkinter@example.invalid`) を設定。
3. `GitRepository.open` で対象リポジトリを開き、テスト終了時に `addCleanup` で自動的にクローズ。

---

## テストケース一覧

| # | テストメソッド | 対象機能 | 主な検証観点 |
| --- | --- | --- | --- |
| 1 | `test_same_path_has_separate_staged_and_unstaged_diffs` | 状態取得・差分表示 | 同一ファイルにステージ済み・未ステージ変更が混在する場合の分離表示、特殊文字パス |
| 2 | `test_rename_keeps_both_paths_and_the_working_tree_diff` | 状態取得・差分表示 | リネーム時の `old_path` / `path` 保持、日本語・空白パス、リネーム後の編集差分 |
| 3 | `test_binary_diff_and_first_commit` | 初回コミット前・バイナリ差分 | `HEAD` 不在時の状態、未追跡／ステージ済みバイナリファイルの差分表示 |
| 4 | `test_stage_selected_changes_handles_modified_untracked_deleted_and_special_paths` | ファイル単位ステージ | 変更・未追跡・削除・特殊文字パスの選択ステージと未選択ファイルの維持 |
| 5 | `test_unstage_selected_changes_preserves_working_tree_and_handles_renames` | ファイル単位ステージ解除 | 選択ファイルのみの解除、作業ツリー変更の保持、リネーム解除 |
| 6 | `test_unstage_selected_and_all_before_first_commit` | 初回コミット前のステージ解除 | `HEAD` 不在時のファイル単位解除・全解除 |
| 7 | `test_unstage_all_keeps_working_tree_changes` | 全ステージ解除 | コミット済みリポジトリでの全解除と作業ツリー内容の保持 |
| 8 | `test_graph_commits_scope_refs_and_commit_diff` | コミットグラフ・コミット差分 | 全ブランチ／現在ブランチの取得範囲切替、参照（HEAD/ブランチ/タグ）解析、コミット差分 |
| 9 | `test_create_and_switch_local_and_remote_branches` | ブランチ作成・切替 | 新規ブランチ作成、衝突時のエラーと元ブランチ維持、ローカル切替、リモート追跡ブランチのチェックアウト |
| 10 | `test_worktree_add_list_branch_usage_and_remove_with_force` | Worktree 管理 | 新規/既存ブランチでの Worktree 作成、一覧取得、他 Worktree 使用中ブランチの検出、通常削除・強制削除 (`--force`) |

---

## 各テストケースの詳細

### 1. `test_same_path_has_separate_staged_and_unstaged_diffs`
- **目的**: 1 つのファイルにステージ済みと未ステージの両方の変更がある場合に、それぞれの変更と差分が独立して取得できることを確認する。また、`[1]` のようなグロブ文字を含むパスがリテラルとして安全に扱われることも検証する。
- **手順**:
  1. `notes [1].txt` を作成・コミットする。
  2. 内容を `"staged\n"` に変更してステージし、さらに `"working tree\n"` に書き換える。
- **検証内容**:
  - `snapshot().changes` が `STAGED (M)` と `UNSTAGED (M)` の 2 件を返すこと。
  - `diff(staged)` に `+staged` が含まれること。
  - `diff(unstaged)` に `-staged\n+working tree` が含まれること。

### 2. `test_rename_keeps_both_paths_and_the_working_tree_diff`
- **目的**: 空白・日本語を含むファイル名のリネーム後にさらに編集を加えた場合、ステージ済みのリネーム情報（元パス・新パス）と未ステージの編集差分が両方正しく取得できることを確認する。
- **手順**:
  1. `旧 ファイル.txt` をコミット後、`git mv` で `新 ファイル.txt` にリネームする。
  2. `新 ファイル.txt` の内容を `"after rename\n"` に編集する。
- **検証内容**:
  - `STAGED` が `Change(ChangeKind.STAGED, "R", "新 ファイル.txt", "旧 ファイル.txt")` であること。
  - `UNSTAGED` が `Change(ChangeKind.UNSTAGED, "M", "新 ファイル.txt")` であること。
  - `diff(staged)` に `similarity index 100%`、`diff(unstaged)` に `+after rename` が含まれること。

### 3. `test_binary_diff_and_first_commit`
- **目的**: 初回コミット前（`HEAD` が存在しない状態）のスナップショット取得と、バイナリファイルの差分表示（未追跡時・ステージ時）を確認する。
- **手順**:
  1. ヌルバイトを含むバイナリファイル `new binary.bin` を作成し、`snapshot()` と `diff()` を確認する。
  2. `stage_all()` 実行後、再度 `snapshot()` と `diff()` を確認する。
- **検証内容**:
  - 初期状態で `has_head` が `False`、`branch` が `"main"`、`commits` が空タプルであること。
  - 未追跡時・ステージ時ともに差分に `Binary files` が含まれること。
  - ステージ後に `can_commit` が `True` になること。

### 4. `test_stage_selected_changes_handles_modified_untracked_deleted_and_special_paths`
- **目的**: `stage_changes` により、変更・削除・未追跡の複数ファイル（特殊文字パス含む）だけを選択的にステージでき、選択外のファイルに影響しないことを確認する。
- **手順**:
  1. `file [1].txt`、`to delete.txt`、`keep unstaged.txt` を初回コミットする。
  2. `file [1].txt` を編集、`to delete.txt` を削除、`new file.txt` を新規作成、`keep unstaged.txt` を編集する。
  3. `keep unstaged.txt` を除く 3 件を `stage_changes` に渡す。
- **検証内容**:
  - ステージ済みパスが `{file [1].txt, to delete.txt, new file.txt}` と一致すること。
  - `keep unstaged.txt` は未ステージのまま残ること。

### 5. `test_unstage_selected_changes_preserves_working_tree_and_handles_renames`
- **目的**: `unstage_changes` により、選択したステージ済み変更（同一ファイルに未ステージ変更が混在するケースおよびリネームを含む）だけを解除し、作業ツリーの内容と選択外のステージ済み変更が保持されることを確認する。
- **手順**:
  1. `notes [2].txt`、`old name.txt`、`stay staged.txt` を初回コミットする。
  2. すべてに変更またはリネーム（`old name.txt` → `new name.txt`）を加えてステージし、さらに `notes [2].txt` を作業ツリー上で `"working tree\n"` に書き換える。
  3. `notes [2].txt` と `new name.txt` のステージ済み変更のみを `unstage_changes` で解除する。
- **検証内容**:
  - ステージ済みに残るファイルが `stay staged.txt` のみであること。
  - `notes [2].txt` の作業ツリー上の内容が `"working tree\n"` のまま失われていないこと。
  - 作業ツリー上に `new name.txt` が存在し、`old name.txt` が復活していないこと。

### 6. `test_unstage_selected_and_all_before_first_commit`
- **目的**: `HEAD` が存在しない初回コミット前のリポジトリでも、`unstage_changes`（ファイル単位）と `unstage_all`（全解除）がエラーなく動作することを確認する。
- **手順**:
  1. `a [1].txt` と `b.txt` を作成し `stage_all()` する。
  2. `a [1].txt` のみ `unstage_changes` で解除する。
  3. 続けて `unstage_all()` を実行する。
- **検証内容**:
  - 個別解除後、`b.txt` は `STAGED`、`a [1].txt` は `UNTRACKED` になること。
  - 全解除後、`has_staged` が `False` となり、2 ファイルとも `UNTRACKED` に戻ること。

### 7. `test_unstage_all_keeps_working_tree_changes`
- **目的**: コミットが存在するリポジトリで `unstage_all()` を実行した際、すべてのステージ済み変更が解除され、作業ツリーの変更内容が保持されることを確認する。
- **手順**:
  1. `tracked.txt` をコミットし、内容を `"modified\n"` に変更して `stage_all()` する。
  2. `unstage_all()` を実行する。
- **検証内容**:
  - `has_staged` が `False` になること。
  - 変更が `Change(ChangeKind.UNSTAGED, "M", "tracked.txt")` の 1 件になり、ファイル内容が `"modified\n"` のまま保持されること。

### 8. `test_graph_commits_scope_refs_and_commit_diff`
- **目的**: コミットグラフ用の履歴取得（全ブランチ／現在ブランチの切り替え）、参照ラベル（`HEAD` / ローカルブランチ / タグ）の解析、および `commit_diff` の出力を確認する。
- **手順**:
  1. `main` に `Base commit` を作成しタグ `v1.0` を付与する。
  2. `feature` ブランチを切って `Feature commit` を作成する。
  3. `main` に戻って `Main commit` を作成する。
  4. `snapshot(all_branches=True)` と `snapshot(all_branches=False)` を比較する。
- **検証内容**:
  - 全ブランチ取得時は `Feature commit` と `Main commit` の両方が含まれること。
  - 現在ブランチ取得時は `["Main commit", "Base commit"]` のみになり、`Feature commit` が含まれないこと。
  - `Main commit` に `is_head == True` と `RefKind.HEAD`、`Base commit` に `RefKind.TAG (v1.0)`、`Feature commit` に `RefKind.LOCAL_BRANCH (feature)` が付与されること。
  - `commit_diff` にコミット件名（`Feature commit`）と変更行（`+feature work`）が含まれること。

### 9. `test_create_and_switch_local_and_remote_branches`
- **目的**: 新規ブランチ作成、ローカルブランチ切り替え、未コミット変更の衝突時の安全性、およびリモート追跡ブランチのチェックアウトを確認する。
- **手順**:
  1. `main` で初回コミット後、`create_branch("feature")` でブランチを作成・切替しコミットする。
  2. 作業ツリーに衝突する未コミット変更を入れた状態で `main` への `switch_branch` を試行する。
  3. 作業ツリーを元に戻して `main` へ切り替える。
  4. `origin` リモート設定と `refs/remotes/origin/remote-feature` を用意し、リモート追跡ブランチを `switch_branch` でチェックアウトする。
- **検証内容**:
  - `create_branch` 後に現在のブランチが `feature` になること。
  - 衝突時は `GitCommandError` が送出され、現在のブランチが `feature` のまま維持されること。
  - リモート追跡ブランチの切り替えにより、ローカルブランチ `remote-feature` が作成されて現在のブランチになること。

### 10. `test_worktree_add_list_branch_usage_and_remove_with_force`
- **目的**: Worktree の新規作成（新規ブランチ／既存ブランチ）、一覧取得、他 Worktree で使用中ブランチの紐づけ検出、通常削除、および未コミット変更がある Worktree の強制削除（`--force`）を確認する。
- **手順**:
  1. `main` で初回コミットし、`existing-branch` を作成する。
  2. 一時親ディレクトリ配下に、新規ブランチ付き Worktree (`wt-new` / `wt-branch`) と既存ブランチ割り当て Worktree (`wt-existing` / `existing-branch`) を `add_worktree` で作成する。
  3. `snapshot()` で `worktrees` と `branches` を検証する。
  4. クリーンな `wt-existing` を `remove_worktree(..., force=False)` で削除する。
  5. `wt-new` に未追跡ファイルを作成し、`force=False` での失敗と `force=True` での削除成功を確認する。
- **検証内容**:
  - `worktrees` が 3 件となり、メインは `is_current=True, can_remove=False`、リンク済み 2 件は `can_remove=True` であること。
  - `branches` の `wt-branch` に `worktree_path == wt_new.resolve()` が設定されていること。
  - クリーンな Worktree は通常削除でき、未追跡ファイルがある Worktree は通常削除で `GitCommandError` になり、`force=True` で削除されて最終的に Worktree が 1 件に戻ること。
