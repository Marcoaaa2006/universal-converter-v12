#!/bin/bash
# 雙擊執行全部自動測試（唔會改到你嘅示範資料）
cd "$(dirname "$0")/tests" || exit 1
python3 -m unittest discover -s . -p 'test_*.py' -v
echo
read -r -p "睇完結果按 Enter 關閉…"
