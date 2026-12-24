#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo ">>> 创建 Python 虚拟环境 (.venv)..."
python3 -m venv .venv
source .venv/bin/activate

echo ">>> 安装 Playwright..."
pip install --upgrade pip
pip install playwright

echo ">>> 安装 WebKit (Safari 同源内核)..."
playwright install webkit

echo ""
echo "安装完成！接下来请运行："
echo "1. 首次登录 X 和 Instagram（只需一次）："
echo "   .venv/bin/python scripts/fetch_schedules.py --login"
echo "2. 执行一次真实抓取："
echo "   .venv/bin/python scripts/fetch_schedules.py"
