#!/bin/bash
# 雙擊啟動合頁 Foldroom 本機原型（只限本機、全部假資料）
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "搵唔到 Python 3。請先按 Mac 提示安裝「指令列工具」，再雙擊一次。"
  read -r -p "按 Enter 關閉…"
  exit 1
fi
(sleep 1.5; open "http://127.0.0.1:8765/") &
python3 server.py
