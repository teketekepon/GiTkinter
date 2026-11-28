# `test_graph.py` ユニットテスト仕様書

## 概要

- **テストファイル**: `tests/test_graph.py`
- **テストクラス**: `GraphLayoutTests` (`unittest.TestCase`)
- **主なテスト対象**: `gitkinter.graph.build_graph_layout`（コミットグラフのレーン配置・分岐/合流エッジ・色割り当て計算）
- **実行コマンド**:
  ```powershell
  .\.uv\uv.exe run --locked python -m unittest tests.test_graph -v
  ```

## テスト用ヘルパー

- **`FakeCommit`**: `commit_id: str` と `parents: tuple[str, ...]` のみを持つ軽量なダミーコミット。Git リポジトリを作らずに純粋なグラフレイアウト計算を検証するために使用します。
- **`_assert_lane_continuity(commits)`**: 全隣接行（行 `i` と行 `i+1`）の間で、以下の不変条件が成り立つことを検証する共通アサーションです。
  - 行 `i` の下端に到達する `(列番号, 色インデックス)` の集合（`pass_through` と `outgoing` の終点）が、行 `i+1` の上端から入る `(列番号, 色インデックス)` の集合（`pass_through` と `incoming` の始点）と完全一致すること。
  - これにより、Canvas 上で各行を独立して描画しても線の途切れや色ズレが発生しないことを保証します。

---

## テストケース一覧

| # | テストメソッド | グラフ形状 | 主な検証観点 |
| --- | --- | --- | --- |
| 1 | `test_empty_commits` | 空履歴 | コミット 0 件時に空レイアウト・`max_columns == 0` を返すこと |
| 2 | `test_linear_history_uses_single_lane` | 直線履歴 | 全コミットが単一レーン（列 0）に配置され、始端・終端エッジと連続性が正しいこと |
| 3 | `test_branch_and_merge_layout` | 分岐＋マージ | マージコミットの 2 本分岐、分岐元コミットでの 2 本合流、レーン連続性 |
| 4 | `test_multiple_heads_and_orphan_roots` | 複数ヘッド＋独立ルート | 複数ブランチ先端からの合流と、親を持たない独立ルート（orphan）混在時のレーン連続性 |

---

## 各テストケースの詳細

### 1. `test_empty_commits`
- **目的**: コミットが存在しない（空タプル `()`）入力に対して、安全に空のレイアウトを返すことを確認する。
- **入力**: `()`
- **検証内容**:
  - `layout.rows == ()` であること。
  - `layout.max_columns == 0` であること。

### 2. `test_linear_history_uses_single_lane`
- **目的**: 分岐・マージのない直線履歴が常に単一レーン（列 0）で表現されることを確認する。
- **入力**: `c3 -> c2 -> c1`（ルート）
- **検証内容**:
  - `layout.max_columns == 1` であること。
  - 全行の `column` が `[0, 0, 0]` であること。
  - 先頭行（`c3`）は `incoming == ()` かつ `outgoing` が 1 本、末尾行（`c1`）は `outgoing == ()` であること。
  - `_assert_lane_continuity` を満たすこと。

### 3. `test_branch_and_merge_layout`
- **目的**: マージコミットからの 2 レーン分岐と、分岐元コミットでの 2 レーン合流が破綻なく計算されることを確認する。
- **入力**: `m -> (m1, f1)`、`f1 -> (b0,)`、`m1 -> (b0,)`、`b0 -> ()`
- **検証内容**:
  - `layout.max_columns >= 2` であること。
  - マージ行（`m`）の `outgoing` が 2 本であること。
  - 分岐元行（`b0`）の `incoming` が 2 本であること。
  - `_assert_lane_continuity` を満たすこと。

### 4. `test_multiple_heads_and_orphan_roots`
- **目的**: 全ブランチ表示で複数ブランチの先端（`tip_a`, `tip_b`）が共通の親（`base`）へ合流するケースや、独立したルートコミット（`orphan`）が混在するケースでも、レーン割り当てと連続性が維持されることを確認する。
- **入力**: `tip_a -> (base,)`、`tip_b -> (base,)`、`base -> ()`、`orphan -> ()`
- **検証内容**:
  - `layout.max_columns >= 2` であること。
  - `_assert_lane_continuity` を満たすこと。
