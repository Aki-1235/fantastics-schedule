# FANTASTICS from EXILE TRIBE 公开日程聚合

参考 `okinibi.com` 的极简布局，支持月历星标视图、进行中活动置顶、时间轴列表、成员/分类/渠道筛选及 `.ics` 日历导出。

## 监控目标（已在 `config/targets.json` 中配置）
- **X 指定账号（7 个）**：`@fantastics_live`、`@GL9_FB`、`@yuseiyagi_YY`、`@nakajima_1st`、`@fantastics_fext`、`@sekai_official_`、`@taiki__official`
- **X Tag / 关键词检索**：团名 `FANTASTICS` 及 8 位成员姓名 + `出演` / `ゲスト`
- **Instagram / YouTube / 官网**：`@fantastics_fext` 等

## 一、先在本地跑通看效果

在终端中进入项目目录 `fantastics-schedule`，依次执行：

```bash
# 1. 一键安装本地依赖（仅需一次）
bash scripts/setup_local.sh

# 2. 打开浏览器登录你的 X 和 Instagram 账号（仅需一次，登录态保存在本地 .auth/）
.venv/bin/python scripts/fetch_schedules.py --login

# 3. 立即抓取一次真实日程
.venv/bin/python scripts/fetch_schedules.py

# 4. 本地预览网页（打开浏览器访问 http://localhost:8000）
python3 -m http.server 8000
```

## 二、如何让有链接的人都能看到（免费托管 + 每日自动更新）

1. 在 GitHub 新建一个公开仓库，把 `fantastics-schedule/` 里的内容推送上去（`.gitignore` 已自动排除 `.auth/` 登录信息，不会泄露账号）。
2. 在仓库的 **Settings → Pages** 中启用 GitHub Pages（选择 `main` 分支根目录），即可获得一个所有人都能打开的公开链接。
3. **每日自动更新**：
   - 云端 GitHub Actions（`.github/workflows/daily-update.yml`）每天自动抓取免登录渠道；
   - 你的 Mac 只需配置一个工作日 `09:45` 的 `launchd` 定时任务（唤醒自动补跑），抓完 X 和 Instagram 后自动 `git push`，公开链接就会同步更新。
