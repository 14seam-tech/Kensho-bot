# 懸賞BOT（収集＋スコアリング）

koubo.jp の懸賞情報を 1 日 3 回集めて、スコア順の一覧を GitHub Pages に出し、新着の上位を Discord に流す。

## セットアップ（5分）

1. GitHub で **private リポジトリ**を作って、このフォルダの中身を丸ごと push
   - Pages を使うなら public にするか、Pro 以上のプランが必要（private の Pages は有料プラン）
2. Discord でチャンネルの「連携サービス → ウェブフック」から URL をコピー
3. リポジトリの Settings → Secrets and variables → Actions → `DISCORD_WEBHOOK_URL` に貼る
4. Settings → Pages → Source: `Deploy from a branch` / Branch: `main` / Folder: `/docs`
5. Actions タブ → `crawl` → **Run workflow**（初回は手動で回す）
6. `config.yaml` の `user_agent` の連絡先を自分のメアドに変える

## 初回にやること：パースの確認

サイトの HTML は直接見られへん環境で作ったから、実ページで 1 回確認してな。

Actions → crawl → Run workflow → `probe` に詳細ページ URL（例 `https://koubo.jp/contest/405443`）を入れて実行。
ログに「ラベル」と「パース結果」が出る。`deadline` / `winners` / `methods` / `entry_url` が空やったら、ラベル名を貼ってくれたら直す。

## スコアの中身

```
score = 2.0 × log10(当選人数+1) + 2.5 × log10(賞品推定額+1)
        − 応募方法の手間（X 0.3 / LINE 0.4 / Web 0.5 / Insta 0.6 / ハガキ 2.0）
        − 会員登録必要 0.7 − クイズ/アンケート 0.2
        + 締切3日以内 0.5
```

- レシート・応募券・作品制作系は除外（`exclude_keywords`）
- 重みは全部 `config.yaml` でいじれる
- 賞品額は「◯円」表記を優先、無ければキーワードで控えめに推定

## 一覧ページ

`https://<ユーザー名>.github.io/<リポジトリ名>/`

- 応募方法でフィルタできる
- タイトルをタップすると応募先（X のポスト等）が開き、その行は「応募済み」として薄くなる（端末に保存）

## ファイル

| パス | 中身 |
|---|---|
| `run.py` | メイン（収集→スコア→保存→通知） |
| `kensho/parse.py` | ページのパース・締切/人数/額/応募方法の抽出 |
| `kensho/score.py` | スコアリング |
| `kensho/fetch.py` | robots.txt を守る取得処理（3秒間隔） |
| `state/campaigns.json` | 収集済みデータ（Actions が自動コミット） |
| `docs/` | Pages 用の一覧 |

## テスト

```
pip install -r requirements.txt pytest
python -m pytest -q
```
