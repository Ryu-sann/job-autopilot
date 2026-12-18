#!/bin/bash
# 初回だけ実行（Mac）。応募書類を Word(.docx) で作るための部品を入れます。入れなくても .md では出力されます。
cd "$(dirname "$0")" || exit 1
python3 --version || { echo "python3 が見つかりません。https://www.python.org/downloads/ から入れてください"; exit 1; }
python3 -m pip install --user -r requirements.txt
python3 jobbot.py init
python3 -m unittest discover -s tests
read -n 1 -s -r -p "完了。何かキーを押すと閉じます"
