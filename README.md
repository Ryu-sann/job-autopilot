# job_autopilot — 求人管理・適合判定・応募書類生成（MVP）

求人を登録すると、**重複チェック → 100点満点の適合判定 → 英語の応募書類作成 → 1日20件の応募キュー → 結果の記録と集計**までを自動で行います。
初期状態は **テストモード**（`config.json` の `"test_mode": true`）です。

> **重要：このシステムは外部サイトへ応募を自動送信しません。**
> `QUEUED` は「あなたが応募する順番待ち」です。実際の送信はあなたが行い、完了したら証拠つきで記録します。
> 理由：就労資格・スポンサー等の回答はあなた自身の責任で正確に答える必要があり、多くの求人サイトは自動応募を規約で禁じ、CAPTCHAもあるためです。

---

## 1. 初回セットアップ（Mac・5分）

1. `setup.command` をダブルクリック（開けない場合は右クリック →「開く」）。
   - Word形式（.docx）の書類を作る部品（python-docx）を入れ、テストを実行します。
   - 入れなくても `.md`（テキスト）形式の書類は作られます。
2. Python 3.9 以上が必要です（Terminal で `python3 --version` で確認）。

## 2. まず試す（求人サンプル3件）

Terminal でこのフォルダに移動して:

```
python3 jobbot.py demo
```

架空のサンプル求人3件（`input/sample_jobs.csv`）で次を確認できます。

| # | サンプル | 結果 | 理由 |
|---|---|---|---|
| 1 | Data Analyst（日本語＋英語、OPT歓迎） | READY（97点） | 全条件に適合 → 応募書類を自動作成 |
| 2 | Research Technician | NEEDS_REVIEW（70点） | 勤務開始日・就労資格の記載なし／点数が50〜74 |
| 3 | Senior Data Engineer | REJECTED | 市民権・クリアランス・修士・5年以上・即日開始 |

結果は `data/exports/jobs_tracker.csv`（Excelで開けます）、書類は `data/applications/` に出ます。見本は `examples/demo_output/` にもあります。

## 3. 毎日の流れ（人間の作業は約10〜20分の想定）

| 手順 | あなたの作業 | コマンド |
|---|---|---|
| ① 求人を集める | 求人を `input/jobs.csv` に1行ずつ貼る（Excelで編集可。列は `input/jobs_template.csv` と同じ。日本語の列名でも可） | — |
| ② 一括実行 | `run_daily.command` をダブルクリック | `python3 jobbot.py daily` |
| ③ 要確認を見る | 求人ページを開いて確認し、OKなら解除 | `python3 jobbot.py review` → `python3 jobbot.py resolve ID --clear 項目名`（まとめてOKなら `--all`） |
| ④ 応募する | `data/applications/<ID>_…/` の書類を確認し、**あなたが**応募フォームから送信。`form_answers.md` の `[HUMAN INPUT REQUIRED]` 欄は自分で答える | — |
| ⑤ 記録する | 送信完了画面／確認メールを確認したら記録 | `python3 jobbot.py mark-submitted ID --evidence "確認メール 件名・日時"` |

`daily` は ②で 取り込み → 重複確認 → 適合判定 → 書類生成 → キュー追加（1日上限まで）→ 集計 → CSV出力 を行い、取り込んだCSVは `input/archive/` に退避します（毎日同じ行が再登録されないように）。

## 4. 状態（Status）の意味

| 状態 | 意味 |
|---|---|
| NEW / SCREENING | 登録直後／判定中 |
| READY | 適合候補（75点以上・不足情報なし・書類作成の対象） |
| NEEDS_REVIEW | 要確認。**自動応募の対象外**（50〜74点／情報不足／重複の疑い／結果不明） |
| REJECTED | 不適合（49点以下、または必須条件を満たさない＝点数に関係なく） |
| DUPLICATE | 同一求人（求人ID／正規化URLが一致）。再応募しない |
| QUEUED | 応募待ち（1日20件まで） |
| SUBMITTED | 応募済み。**証拠を記録したときだけ**この状態になる |
| FAILED | 応募失敗 |
| INTERVIEW / OFFER | `python3 jobbot.py advance ID interview`（または offer） |

## 5. 判定のしくみ

**点数（100点）**：学歴・専攻 25／言語 25／技術 20／経験・職位 15／勤務地・形態 10／キャリア 5。
75点以上＝適合候補、50〜74＝要確認、49点以下＝不適合（`config.json` の `thresholds` で変更可）。理由は `Match Reason` 列に出ます。

**点数に関係なく REJECTED になる条件**：米国市民権・永住権・セキュリティクリアランス必須／OPT・F-1不可の明記／修士・博士が必須／必須経験3年以上／Senior・Manager等の職位／履歴書にない必須資格（CPAなど）や必須言語（スペイン語など）／開始日が2027年12月より前（あなたの就業可能時期は2028年1月）／卒業年の条件が合わない／応募期限切れ。

**情報不足なら NEEDS_REVIEW（自動応募しない）**：勤務開始日の記載なし／卒業条件が不明確／就労資格・OPT・スポンサーシップの記載なし（「OPT/CPT歓迎」や「スポンサー可」の明記があれば不足扱いにならない）／スポンサーなし／米国外勤務。
→ `review` で確認項目が出ます。求人ページで確かめ、問題なければ `resolve` で解除します（点数が低い・ハード不適合の求人は解除できません）。

**重複防止**
- 同じ会社の同じ求人ID、または正規化URL（`utm_` 等の追跡パラメータ・`www`・末尾`/`・`#`を無視）が同じ → `DUPLICATE`。応募済みのものと一致した場合はメモに `ALREADY APPLIED`。
- 会社＋職種＋勤務地が同じ（会社名の Inc./LLC 等の違いは無視）、または同社・同勤務地で職種名がほぼ同じ → `NEEDS_REVIEW`（保留）。
- キュー追加の直前にも、応募済み／応募待ちの求人との重複を再確認します。

## 6. 応募書類（英語）

`data/applications/<ID>_<会社>_<職種>/` に作成：`resume.docx/.md`、`cover_letter.docx/.md`、`intro_100w.txt`（約100語）、`form_answers.md`、`claims_check.txt`。

- 内容は `data/profile.json`（履歴書から作成）の事実だけを使います。求人ごとに変えるのは、**並び順・強調・選ぶ経験**だけです。
- **自動で埋めない項目**：就労資格・スポンサー・給与・経験年数・人種性別等 → `[HUMAN INPUT REQUIRED]`。
- `claims_check.txt` が `FAIL` の書類（履歴書にない用語・数字の実績表現が混入）は、キューに入りません。
- **Python / Excel / 基礎データ分析**：あなたの申告ですが、マスター履歴書には記載がありません。点数計算には加点しますが、**書類には書きません**。履歴書に追記して事実確認ができたら、`config.json` の `documents.allow_unverified_skills` を `true` にし、`profile.json` に反映してください（Pythonは実際にコースで使った内容を履歴書に書くのがおすすめ）。

## 7. 1日の上限と集計

- 1日の**キュー追加**は最大20件（`daily_application_limit`）。同じ日に何度実行しても20件を超えません。余った READY は翌日に回ります。
- `python3 jobbot.py stats` で **応募候補数／キュー追加数／応募成功数／応募失敗数／結果不明** を別々に表示します。
- **応募成功**は `mark-submitted --evidence` で証拠を入れたときだけ記録（証拠が空だとエラー）。
- **結果が不明**なとき：`python3 jobbot.py mark-unknown ID --note "…"`。再送・再キューを禁止し、確認メールなどを調べて `mark-submitted`（証拠つき）か `mark-failed` で確定させます。

## 8. コマンド一覧

```
python3 jobbot.py demo                       サンプルで動作確認（テストモードのみ）
python3 jobbot.py daily                      毎日の一括実行
python3 jobbot.py import [CSVパス]           求人を取り込む（省略時 input/jobs.csv）
python3 jobbot.py screen                     NEWを重複確認→判定
python3 jobbot.py list [--status READY]      一覧（先頭の # が ID）
python3 jobbot.py show ID                    1件の詳細
python3 jobbot.py review                     要確認の一覧と確認項目
python3 jobbot.py resolve ID --clear 項目     確認済みを解除（--all で全部）
python3 jobbot.py docs [ID] [--force]        応募書類を作る
python3 jobbot.py queue [--max N]            READYを上限までキューへ
python3 jobbot.py mark-submitted ID --evidence "…"
python3 jobbot.py mark-failed ID --reason "…"
python3 jobbot.py mark-unknown ID --note "…"
python3 jobbot.py advance ID interview|offer
python3 jobbot.py stats [--date YYYY-MM-DD]
python3 jobbot.py export                     data/exports/ にCSV（jobs_tracker.csv が管理表）
python3 -m unittest discover -s tests -v     自動テスト
```

## 9. ファイル構成

```
config.json            設定（テストモード・上限・しきい値・優先職種）
.env.example           APIキー置き場の見本（使うときだけ .env にコピー。.env は共有しない）
data/profile.json      履歴書から作った候補者プロフィール（事実の唯一の出どころ）
data/jobs_test.db      テスト用DB（SQLite）　/ data/jobs.db は本番用（別ファイル）
data/applications/     求人別の応募書類
data/exports/          CSV出力（jobs_tracker.csv ＝管理表、jobs_full.csv、events.csv）
data/logs/             実行ログ
input/jobs.csv         あなたが求人を貼る場所　/ jobs_template.csv, sample_jobs.csv（架空）
jobbot/                プログラム本体　/ tests/ テスト　/ examples/ 出力見本
```

管理表の列：Job ID, Company, Job Title, URL, Location, Start Date, Score, Match Reason, Eligibility Questions, Status, Date Found, Date Queued, Date Applied, Submission Evidence, Notes（先頭に操作用の Row ID を追加）。

## 10. 本番モードへ切り替える

1. `data/profile.json` と `config.json` を見直す（特に就業可能時期・優先職種）。
2. `config.json` の `"test_mode"` を `false` にする。本番DB（`data/jobs.db`）は空から始まります（テストデータは混ざりません）。
3. 応募の送信は引き続きあなたが行います。

## 11. 将来の拡張（構造だけ用意済み）

`jobbot/sources/` に `JobSource` を継承したクラスを追加し、`sources/__init__.py` に登録、`config.json` の `sources` に追記します。**許可されたAPI・データ提供**のみを使い、CAPTCHAやアクセス制限は回避しない方針です。APIキーは `.env` に置きます。

## 12. 実装状況

**実装済み・テスト済み**：フォルダ/設定、プロフィール、SQLite管理、CSV取り込み、重複防止、適合判定、ハード不適合、要確認処理、英語の応募書類、捏造チェック、1日20件上限、集計、証拠つき記録、結果不明の再送禁止、CSV出力、ログ、自動テスト。

**未実装**：求人サイト／APIからの自動収集、応募フォームの自動入力・自動送信（意図的に未実装）、LLMによる書類の文章改善（`llm.enabled` は予約のみ）、FAILED の再試行コマンド、確認メール（Gmail等）の自動照合、英語以外の書類。
