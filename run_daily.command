#!/bin/bash
# ダブルクリックで毎日の処理を実行（Mac）。取り込み→判定→書類→キュー→集計→CSV
cd "$(dirname "$0")" || exit 1
python3 jobbot.py daily
echo
echo "完了。管理表: data/exports/jobs_tracker.csv"
open data/exports 2>/dev/null
read -n 1 -s -r -p "何かキーを押すと閉じます"
