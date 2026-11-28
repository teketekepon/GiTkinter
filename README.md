# GiTkinter

Tkinter と GitPython を使ったデスクトップ向け Git クライアントです。

## Windows 配布版

[最新リリース](https://github.com/teketekepon/GiTkinter/releases/latest) から `GiTkinter-*-windows-x64.zip` をダウンロードし、フォルダーごと展開して `GiTkinter.exe` を開きます。Python と `uv` のインストールは不要です。事前に [Git for Windows](https://git-scm.com/install/windows) をインストールし、`git --version` が実行できることを確認してください。

## ソースから起動

Git が `PATH` にあり、Python に Tkinter が含まれている環境で、プロジェクト直下から実行します。このワークスペースでは `uv` を `.uv` に配置しています。

```powershell
.\.uv\uv.exe sync --locked
.\.uv\uv.exe run --locked python -m gitkinter
```

システムに `uv` をインストール済みの場合は、`.\.uv\uv.exe` を `uv` に置き換えられます。

## Windows 配布版のビルド

Windows x64 上のプロジェクト直下で実行します。Python のインストール先にある `LICENSE.txt` と、同梱する Python パッケージのライセンスを配布物に含めます。ZIP のファイル名には `pyproject.toml` のバージョンを使用します。

```powershell
$pythonLicense = .\.uv\uv.exe run --locked python -c 'import sys; from pathlib import Path; print(Path(sys.base_prefix) / "LICENSE.txt")'
.\.uv\uv.exe run --locked --with pyinstaller==6.22.3 python -m PyInstaller --noconfirm --onedir --windowed --name GiTkinter --specpath build --add-data "${pythonLicense}:." --copy-metadata GitPython --copy-metadata gitdb --copy-metadata smmap launch_gitkinter.py
Compress-Archive -LiteralPath dist/GiTkinter -DestinationPath dist/GiTkinter-v0.1.1-windows-x64.zip -Force
```

## 操作

- **開く… / クローン…** で作業対象を選びます。クローンには URL またはローカルパスを指定できます。保存先のフォルダー名を省略すると、クローン元から補います。
- **ブランチ / Worktree** バーから、ローカル・リモート追跡ブランチの切り替え、**新規ブランチ…** の作成、Worktree 間のワンクリック切り替え、および **管理…** ダイアログでの Worktree 新規作成・削除（強制削除 `--force` 対応）を行えます。別の Worktree で使用中のブランチを選んだ場合は、その Worktree への切り替えを確認します。
- **変更ファイル**からステージ済み、未ステージ、未追跡、競合の差分を確認できます。1ファイルにステージ済みと未ステージの変更がある場合は、両方に表示します。Ctrl / Shift による複数選択に対応しており、**選択をステージ / すべてステージ / 選択を解除 / すべて解除**（およびダブルクリック・右クリックメニュー）でインデックスを操作できます。
- **コミットメッセージ**を入力して**コミット**します。右下の**コミットグラフ**ではブランチの分岐・マージやタグを色付きで表示でき、「全ブランチ／現在のブランチ」の切り替えや、コミット選択による変更内容・差分の確認ができます。
- **Push / Pull** は Git のリモート設定と認証を使います。Pull は fast-forward 可能な場合に限って作業ブランチを更新します。HTTPS や SSH の認証は、普段使っている Git の認証ヘルパーや SSH エージェントを設定してください。

## 構成

| ファイル | 役割 |
| --- | --- |
| `gitkinter/model.py` | `GitRepository` に Git 操作を集約し、変更と履歴をデータクラスで返す |
| `gitkinter/graph.py` | コミットグラフのレーン配置・分岐/合流エッジ・色割り当てを計算する |
| `gitkinter/view.py` | 画面、Canvas コミットグラフ、ダイアログ、差分の書式、およびウィジェット状態を管理する |
| `gitkinter/controller.py` | UI イベントを Git 操作に接続し、その結果を Tk のメインスレッドで反映する |
| `gitkinter/__main__.py` | Tk と各コンポーネントを組み立てて起動する |

Git 操作を増やすときは、まず `GitRepository` に操作を追加します。コントローラーの `_mutate` を経由すると、バックグラウンド実行と操作後の再読み込みを共通化できます。

差分表示の回帰テストは次のコマンドで実行できます。

```powershell
.\.uv\uv.exe run --locked python -m unittest discover -s tests -v
```
