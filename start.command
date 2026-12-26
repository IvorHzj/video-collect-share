#!/bin/bash
cd "$(dirname "$0")" || exit 1
for py in python3.12 python3.13 python3.11 python3; do
  if command -v "$py" >/dev/null 2>&1; then
    "$py" bootstrap.py
    exit $?
  fi
done
echo '请先从 https://www.python.org/downloads/ 安装 Python 3.12，再双击此文件。'
read -r -p '按回车关闭…'
