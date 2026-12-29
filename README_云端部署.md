# A股估值看板 · 免费云端自动更新版（GitHub Actions + GitHub Pages）

手机、电脑用同一个网址访问；每个交易日收盘后由 GitHub Actions 自动抓取并发布，
**不需要自己的服务器，也不需要开着电脑**。纯静态站点 + JSON 数据，前端无后端进程。

> 数据来自新浪、腾讯、AKShare、巨潮、百度股市通等公开接口，可能延迟、缺失或口径变化，
> 不构成投资建议；以交易所公告与公司定期报告为准。

> 🇨🇳 **国内访问慢 / 想用 Gitee？** 请注意 Gitee Pages 已下线，详见
> [国内访问部署_EdgeOne.md](./国内访问部署_EdgeOne.md)（推荐发布到腾讯 EdgeOne Pages，含自动部署与备案说明）。

---

## 一、它是怎么运转的

```
GitHub Actions（定时/手动）
   └─ 运行 update_static.py
        ├─ 全市场约 5500 只行情/PE/PB/市值  → docs/data/idx/（每 100 只一片）
        └─ 按市值分批回填 分红/财务/简介/PE历史 → docs/data/deep/{code}.json
   └─ 提交数据到仓库 main 分支
        └─ GitHub Pages 自动发布 docs/ 目录 → 固定网址
```

- 全市场行情每次全量刷新，并**按 100 只切成 56 片**（`docs/data/idx/0.json` … `55.json`，
  外加一片 `meta.json`）。网页首屏只请求第 0 片（约 28KB）就出列表，其余分片在后台补齐；
  相比原来一次性下载 1.4MB，弱网下首屏快约 8–10 倍。
- 深度数据每日限量回填（默认 120 只），顺序是“从未回填的大市值股票 → 最久未更新”，
  约 1–3 个月覆盖全市场第一轮，之后循环刷新。
- 未轮到的股票可以在 Actions 里**手动指定代码立即更新**。
- 仓库已自带初始数据：全市场行情 + 原 18 只样本的完整深度数据，部署后立即可用。

---

## 二、三步部署（约 10 分钟）

### 第 1 步：创建 GitHub 仓库并推送代码

1. 注册/登录 <https://github.com>，右上角 **+ → New repository**。
2. 仓库名例如 `ashare-dashboard`，选择 **Public（公开）**（GitHub Pages 免费版要求公开仓库；
   数据均来自公开行情，不含个人隐私或密钥），**不要**勾选 README/.gitignore（本地已有），点 Create。
3. 在本文件夹（含 `update_static.py`、`docs/`、`.github/` 的目录）打开终端：

```bash
cd cloud_site
git init -b main
git add .
git commit -m "A股估值看板初始版本"
git remote add origin https://github.com/你的用户名/ashare-dashboard.git
git push -u origin main
```

> 不会用命令行：可用 GitHub Desktop「Add Local Repository」发布，或在网页
> **Add file → Upload files** 拖入本目录全部内容（含隐藏的 `.github` 文件夹）。

### 第 2 步：开启 GitHub Pages

仓库 **Settings → Pages**：

- **Source** 选择 **Deploy from a branch**；
- **Branch** 选择 `main`，右侧目录选择 `/docs`，点 **Save**。

等待 1–2 分钟，页面顶部会出现网址：

```
https://你的用户名.github.io/ashare-dashboard/
```

用手机和电脑浏览器打开即可；iPhone 可在 Safari「分享 → 添加到主屏幕」当 App 使用。

### 第 3 步：验证自动任务

仓库 **Actions** 标签页：

- 左侧应能看到 **daily-market-update** 工作流；
- 点 **Run workflow → Run workflow** 手动跑一次（约 10–20 分钟，取决于深度数量）；
- 运行结束后 `docs/data` 出现新的提交，Pages 会自动重新发布。

此后按 `.github/workflows/daily.yml` 的计划，**北京时间周一至周五约 17:40** 自动运行。

---

## 三、日常使用

### 立即更新某几只股票（优先回填）

**Actions → daily-market-update → Run workflow**，在 `codes` 填入：

```
601398,600519,300750
```

留空 `codes` 时按 `detail_limit`（默认 120）批量更新。也可以把 `detail_limit` 调大（如 300）。

### 调整每日批量数量 / 时间

编辑 `.github/workflows/daily.yml`：

- 时间：`cron: "40 9 * * 1-5"` 为 UTC 09:40（北京时间 17:40）。
  例如改为北京时间 18:30：UTC 10:30 → `"30 10 * * 1-5"`。
- 默认数量：修改 `detail_limit` 的 `default: "120"`。

提交后生效。GitHub 定时任务在高峰期可能延迟数分钟到数十分钟，属平台正常现象；
节假日运行也无害，只会取到最近一个交易日的数据。

### 在自己电脑上预览 / 更新

```bash
pip install -r requirements.txt

# 仅刷新全市场行情（快，约1–3分钟）
python update_static.py --basic-only

# 刷新行情并回填 300 只深度
python update_static.py --detail-limit 300

# 指定个股
python update_static.py --codes 601398,600519

# 本地起静态服务预览（不要直接双击 index.html）
python -m http.server 8000 -d docs
# 浏览器打开 http://127.0.0.1:8000
```

---

## 四、容量、额度与访问速度

- **GitHub Actions 额度**：公开仓库的标准 runner 免费；单次任务超时设为 120 分钟。
  120 只深度约 10–20 分钟，300 只约 25–45 分钟，可按需调整。
- **仓库体积**：全市场行情分片合计约 1.6MB（每片 100 只约 28KB，首屏只取 1 片），
  每只深度 JSON 约 20–60KB（含 5 年 PE 序列）。
  每日提交会累积 git 历史；个人使用通常可接受。若长期运行后仓库变大，可定期重建无历史分支，
  或改为只保留最新数据（后续可提供清理脚本）。
- **国内访问**：`*.github.io` 在中国大陆可能偏慢或偶发打不开，这是网络环境问题，与程序无关。
  可选改善：
  1. 绑定自定义域名并接入 CDN / Cloudflare；
  2. 改用 Cloudflare Pages、Vercel、Gitee Pages 等静态托管（产物是纯静态文件，直接发布 `docs/` 即可）；
  3. 若需要稳定国内访问与实时按需抓取，再考虑云服务器版（FastAPI + 定时任务，另见完整后端工程包）。

---

## 五、指标口径

- **PE/PB/市值**：新浪全市场快照字段，市值由万元换算为亿元；PE 以源站口径为准。
- **股息率 TTM**：近 365 天已实施除息的每股税前分红合计 ÷ 最新价。
- **5 年平均股息率**：按除息日所在自然年汇总每股分红 ÷ 当年末不复权收盘价，
  得 2021–2025 各年值后算术平均；该年无除息记 0。
- **利润增速 / CAGR**：AKShare 财务摘要“归母净利润”及其增长率；
  CAGR 用 2020→2025 归母净利润 `(期末/期初)^(1/5)-1`，低基数公司会偏高。
- **PE 历史分位**：近 5 年 PE(TTM) 日序列中 ≤ 当前值的样本占比；周期股低 PE 可能是盈利顶部。
- 年度利润同比绝对值 ≥50% 时自动标“波动”，**不静默修改源数据**，请以公司年报为准。

---

## 六、故障排查

| 现象 | 处理 |
|---|---|
| Pages 打开 404 | 确认 Settings→Pages 分支为 `main`、目录为 `/docs`；等待 2 分钟；确认 `docs/index.html` 已推送。 |
| Actions 没有定时运行 | schedule 仅在默认分支存在该 workflow 后生效；GitHub cron 可能延迟；可先手动 Run。 |
| 某次抓取失败 | 公开接口偶发限流，任务会跳过失败个股并在下次重试；点进 Actions 日志可看到具体代码与异常。 |
| 首屏一直显示“载入 1/56 片” | 后续分片请求被拦截或 404：确认 `docs/data/idx/` 下所有分片都已推送；公司/校园网偶发拦截可换网络重试。 |
| 仓库里有旧的 index.json | 新版本不再使用，可删除，避免白占体积。 |
| 网页数据没更新 | Actions 是否成功、是否产生新提交；Pages 部署有 1–2 分钟延迟；强制刷新或清除浏览器缓存。 |
| 深度显示“排队中” | 该股票尚未被批次覆盖；用 workflow_dispatch 的 `codes` 手动更新，或调大 `detail_limit`。 |
| 仓库越来越大 | 深度 JSON 的 git 历史累积；可后续用 orphan 分支压缩历史，或迁移到对象存储/云服务器版。 |

---

## 七、目录结构

```
cloud_site/
├── .github/workflows/daily.yml   # 定时 + 手动更新
├── update_static.py              # 抓取、口径计算、生成 JSON
├── fetchers.py                   # 新浪/腾讯/AKShare/巨潮/百度 数据源
├── requirements.txt
└── docs/                         # GitHub Pages 发布目录
    ├── index.html
    ├── app.js
    └── data/
        ├── idx/meta.json         # 日期、总数、分片数、指数条
        ├── idx/{0..55}.json      # 全市场快照，每片 100 只（市值降序）
        └── deep/{code}.json      # 个股深度 + PE 序列
```

如需“点开任意股票都实时抓取”“更大的数据库与历史版本”“访问密码/自定义域名”，
则需要常驻后端，可改用 FastAPI + SQLite + 云服务器/家用服务器方案。
