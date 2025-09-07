# FocusDeck

🌍 **Languages**: **日本語** | [English](README.md)

アプリケーションをスロット番号で前面化するユーティリティです。  
BetterTouchTool（BTT）や Karabiner-Elements と組み合わせ、**ホットキーに割り当てて使うことを想定**しています。  

プロファイルを切り替えるだけで、ホットキーと前面化するアプリケーションの組み合わせを一括で変更できます。
ホットキーごとにアプリケーションを割り当て直す必要がありません。

---

## ✨ 概要

- 1〜12 のスロットにアプリケーション（bundle ID）を割り当て、番号指定で前面化
- プロファイルごとにスロットへのアプリケーション割り当てと使用スロット数（最大12）を管理
- アプリケーション未起動時の挙動は全体ポリシーで指定
- 設定は TOML（`apps.toml`）で管理
- スロット番号と前面化するアプリケーションの対応一覧（チートシート）を表示
- 実行中アプリケーションの名前と bundle ID を TSV で出力

---

## 📌 動作要件

- macOS
- Python 3.9 以上  
  - 3.11+ は **標準ライブラリの `tomllib`** を使用  
  - 3.9/3.10 は同梱の `vendor/tomli` を使用（pip 不要）

---

## 🛠️ 設定

- 設定は TOML（`apps.toml`）で管理します。
- `focusdeck.py` と同じディレクトリに置きます。
- 同梱の `apps-sample.toml` を `apps.toml` にリネームし、編集してください。

### 設定ファイルの構造

- `[settings]`
  - `profile` …… 既定で使用するプロファイル名
  - `start_policy` …… 未起動アプリの扱い（`"never"`=起動しない / `"always"`=起動してから前面化）
- `[profiles.<name>.settings]`
  - `max_slots` …… 使用するスロット数（1..12）
- `[profiles.<name>.slots]`
  - 各スロット番号に alias を割り当て
- `[app_ids]`
  - alias と bundle ID の対応を列挙（全プロファイル共通）。

> [!NOTE]
> alias は英数字・`_`・`-` を推奨（例：`browser`, `code_editor`, `music-player`）。  
> bundle ID は正確に記述してください。

### 設定例

```toml
[settings]
profile = "work"        # 既定プロファイル名
start_policy = "never"  # 未起動アプリの扱い: "never"=起動しない / "always"=起動してから前面化

# work プロファイル
[profiles.work.settings]
max_slots = 6           # 使用スロット数（1..12）

[profiles.work.slots]   # スロット番号 → エイリアス
1 = "browser"
2 = "editor"
3 = "terminal"
4 = "mail"
5 = "music"
6 = "chat"

# home プロファイル
[profiles.home.settings]
max_slots = 4

[profiles.home.slots]   # スロット番号 → エイリアス
1 = "browser"
2 = "music"
3 = "chat"
4 = "preview"

# エイリアス → bundle ID（全プロファイル共通のプール）
[app_ids]
browser  = "com.apple.Safari"
editor   = "com.microsoft.VSCode"
terminal = "com.googlecode.iterm2"
mail     = "com.readdle.smartemail-Mac"
music    = "com.spotify.client"
chat     = "com.hnc.Discord"
preview  = "com.apple.Preview"
```

---

## 🚀 使い方

```text
usage: focusdeck.py
  [--start | --no-start] [--profile NAME]
  <1..12 | list [--gui] | --dump-visible | --focus-bundle BUNDLE_ID>
```

### スロット番号で前面化
```bash
python3 focusdeck.py 1
```

### プロファイルを指定して前面化
```bash
python3 focusdeck.py --profile work 2
```

### スロットとアプリケーションの一覧（チートシート）
既定プロファイルの一覧を表示します（`--profile` で切替可）。
```bash
python3 focusdeck.py list
python3 focusdeck.py list --gui
```

### 実行中アプリケーションを TSV 出力
実行中アプリケーションの「名前」「bundle ID」を `./focusdeck_visible.txt` に保存します。
```bash
python3 focusdeck.py --dump-visible
```

### アプリケーション未起動時の動作を一時的に変更
```bash
python3 focusdeck.py --start 1     # 未起動なら起動してから前面化
python3 focusdeck.py --no-start 1  # 未起動なら何もしない
```

### bundle ID を直接指定して前面化
スロットを使わず、bundle ID を直接指定して前面化。
```bash
python3 focusdeck.py --focus-bundle com.apple.Safari
```

---

## 環境変数

| 変数名 | 既定値 | 説明 |
|---|---:|---|
| `FOCUSDECK_REOPEN_DELAY` | `0.12` | `activate` 後に入れる遅延（秒）。`0` で無効化。小数可。 |
| `FOCUSDECK_OSA_TIMEOUT`  | `6.0`  | `--dump-visible` の AppleScript タイムアウト（秒）。1.0〜30.0 にクランプ。 |
| `FOCUSDECK_FOCUS_TIMEOUT` | `1.8` | 前面化（activate / reopen）用 AppleScript の基準タイムアウト（秒）。実効値は `FOCUSDECK_FOCUS_TIMEOUT + FOCUSDECK_REOPEN_DELAY`。**1.0〜30.0** にクランプ。 |
| `FOCUSDECK_DEBUG`        | —      | `1` / `true` / `yes` でデバッグログ有効。 |
| `FOCUSDECK_CFG` / `FOCUSCFG` | —   | 設定ファイル `apps.toml` のパス。`FOCUSDECK_CFG` を優先。 |

> [!NOTE]
> 既定値で問題ないことがほとんどです。前面化でタイムアウトが起きる場合のみ `FOCUSDECK_FOCUS_TIMEOUT` を上げてください。

---

## bundle ID の確認例

```bash
mdls -name kMDItemCFBundleIdentifier -raw /Applications/Safari.app
# => com.apple.Safari
```

---

## 外部ツールとの連携（BTT / Karabiner-Elements）

BTT や Karabiner-Elements のトリガーに以下を割り当てて使うことをおすすめします。

```bash
python3 /path/to/focusdeck.py <slot>   # 例: 1..12
```

**補足（必要な場合のみ）**
- プロファイルを指定して呼ぶ: `python3 /path/to/focusdeck.py --profile work <slot>`
- 設定ファイルの場所を指定する: `FOCUSDECK_CFG=/path/to/apps.toml python3 /path/to/focusdeck.py <slot>`

---

## ライセンス

このプロジェクトは [MIT License](LICENSE) で配布します。
