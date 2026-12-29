# 国内访问部署指南（Gitee / EdgeOne / OSS）

## 先说结论

- **Gitee Pages 已下线**，官方暂无恢复计划，因此不能再用 Gitee 直接托管网页。
- Gitee 仍可作为**代码仓库镜像**，或用 **Gitee Go** 跑定时任务（免费额度以你账号控制台为准），但它不负责网站发布。
- 想让国内手机/电脑访问更快，推荐把纯静态的 `docs/` 目录发布到 **腾讯 EdgeOne Pages**（或阿里云 OSS / 腾讯云 COS + 已备案域名）。
- 本项目是纯静态站点，**任何静态托管都能直接用**，数据更新仍由 GitHub Actions 完成；托管平台只负责把 `docs/` 发布成网址。

> 备案提示：使用平台默认赠送域名可先直接访问，无需自有域名备案；但若绑定**自定义域名并使用中国大陆加速区域**，按云厂商要求通常需要完成 ICP 备案。具体以 EdgeOne/云厂商控制台提示为准。

---

## 方案一：EdgeOne Pages 连接 Git 自动部署（推荐，免 Token）

前提：已按 `README_云端部署.md` 把代码推送到 GitHub，且 GitHub Actions 能定时更新 `docs/data`。

1. 打开 EdgeOne Pages 控制台：<https://console.cloud.tencent.com/edgeone/pages/>
   （首次使用按提示开通，选择 Pages / Makers，而不是只做 CDN 加速的普通 EdgeOne。）
2. **创建项目 → 从 Git 仓库导入**，按提示用 GitHub 授权并选择你的仓库。
3. 构建设置按下面填写（本项目没有构建步骤，产物就是 `docs/`）：
   - **框架预设**：选择“无 / None / 静态站点”一类；若必须选框架，选任意一项后手动清空构建命令。
   - **根目录（Root Directory）**：`./`
   - **输出目录（Output Directory）**：`docs` ← 最关键，填错会“构建成功但打开 404”。
   - **构建命令（Build Command）**：留空。
   - **安装命令（Install Command）**：留空。
4. 加速区域可先选**全球加速**；部署完成后平台会生成一个默认 `*.edgeone.*` 域名，手机电脑均可打开。
5. 之后 GitHub Actions 每个交易日把新数据 commit 到 `main`，EdgeOne 监听到 push 会自动重新部署，无需额外配置。

> 若以后绑定自己的域名：在项目“域名管理”添加域名，按指引加 CNAME / DNS 验证，平台自动签发 HTTPS 证书；使用大陆加速与自定义域名前留意备案要求。

参考：EdgeOne 构建配置（根目录/输出目录/构建命令）
<https://edgeone.cloud.tencent.com/pages/document/162936788693114880>

---

## 方案二：GitHub Actions 用 CLI + API Token 直接发布（不依赖 Git 授权）

如果不想让 EdgeOne 授权访问 GitHub，可以让 Actions 抓完数据后用 EdgeOne CLI 直接上传 `docs/`。

1. 在 EdgeOne Pages 控制台生成 **API Token**，复制保存。
2. 在 GitHub 仓库 **Settings → Secrets and variables → Actions** 新建 Secret：
   - 名称：`EDGEONE_API_TOKEN`
   - 值：上一步的 Token。
3. 在 `.github/workflows/daily.yml` 的“提交更新”步骤之后，加入一个部署步骤（仅在你配置好 Token 后启用）：

```yaml
      - name: 部署到 EdgeOne Pages
        env:
          EDGEONE_TOKEN: ${{ secrets.EDGEONE_API_TOKEN }}
        run: |
          npm install -g edgeone
          edgeone pages deploy ./docs -n ashare-dashboard -t "$EDGEONE_TOKEN"
```

说明：

- `./docs` 是要发布的静态目录；`-n ashare-dashboard` 是项目名，不存在会自动创建。
- 新版 CLI 包名为 `@edgeone/makers`、命令为 `makers deploy`；若旧命令不可用，按官方 CLI 文档替换。
- 命令参数以官方文档为准：
  <https://edgeone.cloud.tencent.com/pages/document/162936923278893056>
- 若希望“只部署、不提交 git”，可去掉 workflow 里的 commit/push 步骤；但保留提交有助于留存数据版本并触发方案一的 Git 部署。

---

## 方案三：Gitee 只做代码镜像 / 用 Gitee Go 定时

### 3.1 代码镜像到 Gitee（国内 clone 更快）

- 在 Gitee 新建同名仓库，手动 `git remote add gitee ...` 后推送；
- 或在 GitHub Actions 增加一个同步步骤，用 Gitee 私人令牌把 `main` 同步过去（令牌存为 GitHub Secret，不要写进代码）。
- 注意：Gitee 镜像本身**不会生成可访问的网站**（Pages 已下线）。

### 3.2 用 Gitee Go 替代 GitHub Actions 跑定时任务

- Gitee Go 支持 cron 定时触发，但需要在 Gitee 仓库的“流水线”里可视化开通，并以你账号实际的免费构建额度/计费提示为准。
- 运行内容与本项目一致：安装 `requirements.txt` 后执行
  `python update_static.py --detail-limit 120`，再把 `docs/data` 提交回 Gitee 或用 CLI 部署到 EdgeOne。
- Gitee Go 的 YAML 语法与 GitHub Actions 不同，需要按其流水线编辑器生成；确定走这条路线时再单独配置。

Gitee Go 定时触发文档：
<https://help.gitee.com/gitee-go/pipeline/trigger/>

---

## 方案四：阿里云 OSS / 腾讯云 COS（已有备案域名时最稳）

- 开通对象存储，开启“静态网站托管”，把 `docs/` 内全部文件上传到 Bucket 根目录（确保根目录有 `index.html`）。
- 2024 年后 OSS/COS 的**默认域名会强制下载文件而不是预览网页**，需要绑定自定义域名；中国大陆 Bucket 绑定的自定义域名需完成 ICP 备案。
- 可在 GitHub Actions 抓数后用云厂商 CLI/SDK 增量上传 `docs/`，或用官方同步工具。
- 适合已有备案域名、追求稳定国内访问的情况；没有域名和备案时，优先用方案一。

阿里云 OSS 静态网站托管说明：
<https://help.aliyun.com/zh/oss/user-guide/static-website-hosting/>

---

## 常见问题

| 现象 | 处理 |
|---|---|
| EdgeOne 构建成功但打开 404 | 输出目录应设为 `docs`，且 `docs/index.html` 存在；构建/安装命令留空。 |
| 默认域名能开、自定义域名打不开 | 检查 CNAME/DNS 验证与证书状态；大陆自定义域名确认备案要求。 |
| 数据不是最新 | 先看 GitHub Actions 当天是否成功；Git 集成部署在 commit 后还需 1–2 分钟；强制刷新或清缓存。 |
| 想用 Gitee Pages | 该服务已下线，暂无恢复计划，请改用 EdgeOne / OSS / COS。 |
| 深度股票显示“排队中” | 云端按批次回填；在 Actions 手动触发并填 `codes` 优先更新。 |
