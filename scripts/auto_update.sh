#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

mkdir -p logs
LOG_FILE="$ROOT_DIR/logs/update-$(date +'%Y-%m-%d').log"

echo "=== $(date +'%Y-%m-%d %H:%M:%S') 开始更新 FANTASTICS 日程 ===" >> "$LOG_FILE"

# 若配置了 Git 远程仓库，先拉取网页端管理员的手动修改/删改记录
if git rev-parse --is-inside-work-tree >/dev/null 2>&1 && git remote | grep -q .; then
  git pull --rebase >> "$LOG_FILE" 2>&1 || true
fi

# 运行抓取（使用 --visible 以绕过 X 的无头浏览器拦截，跑完会自动关闭窗口）
"$ROOT_DIR/.venv/bin/python" "$ROOT_DIR/scripts/fetch_schedules.py" --visible >> "$LOG_FILE" 2>&1

# 若未来配置了 Git 远程仓库（如 GitHub Pages），自动提交并推送更新
if git rev-parse --is-inside-work-tree >/dev/null 2>&1 && git remote | grep -q .; then
  git add data/schedules.json data/schedules.js index.html
  if ! git diff --cached --quiet; then
    git commit -m "chore: auto schedule update $(date +'%Y-%m-%d')" >> "$LOG_FILE" 2>&1
    git push >> "$LOG_FILE" 2>&1
    echo ">>> 已自动推送至远程仓库" >> "$LOG_FILE"
  fi
fi

echo "=== $(date +'%Y-%m-%d %H:%M:%S') 更新完成 ===" >> "$LOG_FILE"
