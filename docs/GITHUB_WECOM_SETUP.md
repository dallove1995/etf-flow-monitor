# 保姆级教程：把 ETF 监测搬到 GitHub，每天推送到企业微信

这份教程假设你**只在手机上**（或不想折腾命令行）。按顺序做，大约 20-30 分钟；仓库自带历史缓存，Actions 首次运行一般几分钟。如果缓存丢失、需要全量抓取，可能等 15-25 分钟。

做完之后：

- 每个交易日（周一至周五）的**次日早上 08:30 北京时间**自动跑一次，推送前一交易日日报；也就是周二到周六早上收到周一至周五的数据；
- 企业微信群会收到一段日报：最新 4 个宽基读数、近 5 日触发、年度拆解；
- GitHub Actions 里能下载完整 HTML 看板；
- 周末、节假日、当天份额还没更新时，定时任务会安静跳过，不会发旧数据。

## 手机用户先看这里

你**不需要电脑**。路线 A 的命令是在你这台手机的 Ubuntu 环境里执行的；如果不想自己输入，直接把命令交给我代跑即可。  
整个流程里必须由你本人完成的只有三件事：

1. 在手机浏览器里完成 GitHub 登录授权；
2. 在 GitHub 网页添加 `WECOM_WEBHOOK` Secret；
3. 点一次 Actions 的 `Run workflow` 做测试。

密码、验证码、账号 token 不要发到聊天里；GitHub 授权在浏览器完成即可。

---

## 正式开始前，先确认三件事

1. 你有一个 **GitHub 账号**（没有就先去 https://github.com/signup 注册）。
2. 你有**企业微信**，并且在要收消息的群里能添加「群机器人」。
   - 群机器人只能把消息发到**群**，不能私聊个人。建议建一个只有你自己的「ETF 日报」群；如果企业微信要求至少两人，就拉一个同事或自己的小号。
   - 如果群里看不到「群机器人」，可能是你没有权限，找群主/管理员开一下。
3. **不要把 webhook 地址发到聊天里、截图里、代码里**。它相当于一个密码；泄露了就删掉机器人重新建一个。

---

## 第一部分：创建 GitHub 空仓库

用手机浏览器打开 https://github.com/new 。

按下面填：

| 项目 | 填什么 |
|---|---|
| Owner | 你的账号 |
| Repository name | `etf-flow-monitor`（或其他名字） |
| Description | 随便，可不填 |
| 可见性 | **Public** 或 **Private**，见下方说明 |
| Add a README file | **不要勾** |
| Add .gitignore | **不要勾** |
| Choose a license | **不要勾** |

点 **Create repository**。

> **Public 还是 Private？**
> - Public：GitHub Actions 一般不计免费分钟，代码和数据公开；
> - Private：代码不公开，但 Actions 会消耗免费分钟数（每月 2000 分钟）。本项目的每日任务用缓存后通常几分钟，够用。
> - 无论哪种，`WECOM_WEBHOOK` 都是 Secret，不会因为仓库公开而泄露。

---

## 第二部分：把代码推送到这个仓库

### 路线 A（推荐，手机也能用）：在这台 Ubuntu 环境里直接推

打开当前环境的终端（或者直接对我说「按教程路线 A 帮我执行」）。找不到终端入口也没关系，可以让我代跑命令；GitHub 浏览器授权那一步仍然需要你自己点。

```bash
cd /root/workspace/etf_flow_monitor

# 只检查，不会改文件；应该看到提交记录和干净的工作区
git status
git log --oneline
```

如果还没有安装 GitHub CLI：

```bash
sudo apt-get update
sudo apt-get install -y gh
```

登录 GitHub：

```bash
gh auth login
```

交互选项这样选：

1. **GitHub.com**
2. **HTTPS**
3. **Authenticate Git with your GitHub credentials?** → Yes
4. **How would you like to authenticate GitHub CLI?** → **Login with a web browser**
5. 屏幕会出现一个一次性验证码。把它复制下来，打开手机浏览器访问 https://github.com/login/device ，输入验证码，点授权。

> 这里**不要**输入密码或 token 到聊天里；浏览器会直接完成授权。  
> 如果你在这个会话里让我代跑，我可以帮你执行命令，但 GitHub 浏览器授权这一步仍然需要你自己点。

登录成功后，创建仓库并推送：

```bash
gh repo create etf-flow-monitor --public --source=. --remote=origin --push
```

- 想要私有仓库就把 `--public` 换成 `--private`。
- 如果仓库已经在网页上建好了（空的），用：

```bash
git remote add origin https://github.com/<你的用户名>/etf-flow-monitor.git
git push -u origin main
```

推送后打开仓库页面检查：应该能看到 `README.md`、`config.json`、`etf_monitor/`、`out/`、`.github/workflows/daily.yml` 等文件。  
（`.github` 是隐藏目录，网页文件列表里可能不显示，但 Actions 页面会识别它。）

### 如果 `gh` 在这台手机上启动失败：Deploy Key 方式

部分 Android proot 环境里，Go 写的 `gh` 会报 `signal ... no signal stack` 或 `non-Go code disabled sigaltstack` 并退出。这时改用仓库级的 SSH Deploy Key，比给账号 token 更安全：

1. 生成密钥（如果提示没有 `ssh-keygen`，先执行 `apt-get update && apt-get install -y openssh-client`）：

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_etf_flow -N '' -C 'dsh-etf-flow-deploy'
cat ~/.ssh/id_ed25519_etf_flow.pub
```

2. 在 GitHub 新建**空**的公开仓库。
3. 进入仓库 `Settings → Deploy keys → Add deploy key`：
   - Title 随便写，例如 `DSH phone`；
   - Key 粘贴上一步输出的**公钥**（整行，以 `ssh-ed25519` 开头）；
   - 必须勾选 **Allow write access**；
   - 点 `Add key`。
4. 在本地配置远程并推送：

```bash
cd /root/workspace/etf_flow_monitor
git remote add origin git@github.com:<你的用户名>/etf-flow-monitor.git
git config core.sshCommand 'ssh -i ~/.ssh/id_ed25519_etf_flow -o IdentitiesOnly=yes'
git push -u origin main
```

5. 推送成功后，可以在仓库 `Settings → Deploy keys` 删除这把 key，减少长期权限；以后需要再推送时重新生成即可。

### 路线 B（有电脑时）：GitHub Desktop

如果你更愿意用鼠标：

1. 在手机里把 `etf_flow_monitor.zip` 发到电脑并解压（或用本教程所在的项目目录）。
2. 电脑安装 GitHub Desktop：https://desktop.github.com/ ，登录 GitHub。
3. 打开 GitHub Desktop → `File` → `Add local repository` → 选择解压后的项目目录。
4. 点 `Publish repository`，填名字 `etf-flow-monitor`，按需要勾选 `Keep this code private`，然后发布。
5. 后续的企业微信 Secret、手动触发步骤和下面完全一样，都在网页上操作。

> 如果你使用的 zip 里没有 `.git`，GitHub Desktop 会把它加入本地仓库；直接 Publish 即可。

---

## 第三部分：企业微信群里添加机器人

以企业微信手机端为例（电脑端路径类似）：

1. 打开你要收消息的群（建议专门建一个「ETF 日报」群）。
2. 点右上角的 `...`。
3. 找到 **群机器人**。
4. 点 **添加群机器人** → **新创建**。
5. 起个名字，比如 `ETF资金流`，点添加/完成。
6. 复制生成的 **Webhook 地址**。它长这样：

```text
https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
```

7. 先放到剪贴板里，**不要**发到聊天、朋友圈或提交到代码仓库。

> 找不到「群机器人」：通常是权限问题，让群主/管理员添加；或者是企业微信管理员在后台限制了群机器人。  
> 机器人只能向当前群发送消息，个人私聊需要企业微信自建应用，配置复杂得多；本教程先用群机器人的方式。

---

## 第四部分：把 Webhook 存成 GitHub Secret

回到刚才的 GitHub 仓库页面：

1. 点仓库顶部的 **Settings**。
2. 左侧菜单：**Secrets and variables** → **Actions**。
3. 点 **New repository secret**。
4. **Name** 必须完全一致：

```text
WECOM_WEBHOOK
```

5. **Secret** 粘贴完整的 Webhook 地址（包含 `https://` 和 `key=`）。
6. 点 **Add secret**。

也可以在浏览器直接打开：

```text
https://github.com/<你的用户名>/<仓库名>/settings/secrets/actions
```

完成后，仓库的 Actions secrets 里应该能看到 `WECOM_WEBHOOK`，但看不见内容——这是正常的。

> 名称大小写、下划线都要一样。不要填成 `WECOM_WEBHOOK_URL`，不要加引号，不要在前后加空格。  
> 如果填错：在同一个页面点该 Secret 旁边的更新/删除，重新添加。

---

## 第五部分：手动跑一次，确认能收到消息

1. 打开仓库顶部 **Actions**。
2. 如果页面提示工作流未启用，点 **Enable workflows / I understand my workflows, go ahead and enable them**。
3. 左侧点 **daily-etf-flow**。
4. 右侧点 **Run workflow**。
5. Branch 保持 **main**，点绿色 **Run workflow** 按钮。
6. 第一次一般几分钟（仓库自带历史缓存）；如果缓存丢失、需要全量抓取，可能要 10-30 分钟。不要反复点，等它跑完。

运行过程中点进这次 Run：

- 绿色勾 = 成功；
- 某个步骤红色 = 失败，点开那一步看报错（下面有对照表）。

成功后：

- 企业微信群应在 `Send WeCom summary` 步骤之后收到一段日报；
- Run 页面最下方 **Artifacts** 里能下载 `etf-flow-report-<run_id>`，里面有 `report.html`、`signals.csv` 等；
- 手动触发**不检查**“数据日期是不是今天”，所以周末/白天手动测试也会发最新可用数据（例如周五的数据）；定时触发才会严格检查。
- 抓取失败会自动重试最多 8 次（每次间隔 15 分钟）；仍失败会发一条企业微信失败提醒，不会再无声跳过。

---

## 第六部分：确认定时任务

工作流里写的是：

```yaml
- cron: "30 0 * * 2-6"
```

GitHub Actions 的 cron 使用 **UTC**；北京时间是 UTC+8：

| 北京时间 | UTC | cron |
|---|---|---|
| **次日 08:30（默认）** | **00:30** | **`30 0 * * 2-6`** |
| 次日 09:00 | 01:00 | `0 1 * * 2-6` |

为什么是次日早上 08:30，而不是当天 22:00？

交易所份额和基金净值不是 15:00 收盘就立刻齐全。实测 12/28 的数据：到当晚 22:47，深交所份额和 510330 净值还没更新；510330 的净值文件次日 07:54 才更新。当天 22:00 的定时任务会经常抓不齐数据，所以默认改为次日 08:30，拿完整的 T 日数据。

工作流在 **北京时间 16:00 之前运行**时，会自动把目标日期设为“昨天”。因此：

- 周二 08:30 推送周一的数据；
- 周三到周五同理；
- 周六 08:30 推送周五的数据；
- 周一、周日不安排定时运行。

想改时间：

1. 打开仓库的 `.github/workflows/daily.yml`；
2. 修改 `- cron: "30 0 * * 2-6"`；
3. 提交修改（GitHub 网页可直接 Edit → Commit changes，或本地 git 修改后 push）。

> GitHub 的定时任务可能比设定时间晚几分钟到几十分钟（站点繁忙时更明显），这是平台正常行为，不代表配置错了。

---

## 第七部分：日常怎么用

### 收到消息后看什么

消息大致长这样：

```text
ETF 资金流日报 · 2026-12-25
模型代理估算不代表成交确认；公开份额倒推的是概率，不是实盘底牌。

最新读数
- 沪深300：净申购 88.2 亿｜z 6.3｜同向金额 0.98｜只数 3/4｜可信度 93｜疑似大资金集中申购
- 创业板指：净申购 37.5 亿｜z 5.8｜同向金额 1.00｜只数 3/3｜可信度 68｜常态波动
...
近 5 个交易日触发
- 2026-12-23 沪深300（可信度 89）（单只主导）
...
年度拆解（截至 2026-12-25）
- 创业板指：指数 -31.7%｜份额 107.8%｜累计净申购 905 亿
...
```

重点看：

- `净申购`：份额变化 × 净值，越大越值得看；
- `z`：相对“平时水位”的异常度；
- `同向金额`：金额加权的同向占比；
- `只数`：有几只核心 ETF 真正净申购。**只数低 + 金额高** = 单只主导，要警惕；
- `可信度`：规则加权分，不是概率；
- `单只主导`：报告自动打出的警告。

### 查完整看板

Actions → 点最新一次运行 → 页面底部 **Artifacts** → 下载 `etf-flow-report-xxxxxxxx` → 解压后打开 `report.html`。

### 每天自动跑，不用人操作

默认周二至周六早上 08:30 北京时间运行，推送前一交易日（周一至周五）的日报。周日、周一不运行。  
如果某个交易日的数据还没集齐，任务会自动重试；也可以手动重跑：

Actions → daily-etf-flow → Run workflow。

### 想改别的

- **改 ETF 列表/阈值**：改 `config.json`，提交。
- **改推送时间**：改 `.github/workflows/daily.yml` 的 cron。
- **换群/换机器人**：新建群机器人，复制新 webhook，更新 GitHub Secret `WECOM_WEBHOOK` 的值，不需要改代码。
- **改消息格式**：改 `etf_monitor/notify.py`，先本地 `--dry-run` 看效果。
- **暂时停用**：Actions → daily-etf-flow → 右上角 `...` → Disable workflow。
- **删除仓库**：Settings → 最下面 Danger Zone → Delete this repository。

---

## 第八部分：本地预览（不发送、不花 GitHub 分钟）

在当前的 Ubuntu 环境里：

```bash
cd /root/workspace/etf_flow_monitor

# 先确认测试全部通过
python3 -m pytest -q

# 只打印消息，不发送
python3 -m etf_monitor notify \
  --signals out/signals.csv \
  --decomposition out/decomposition.csv \
  --dry-run
```

本地真正发一条到群里（可选）：

```bash
# 用 read 避免 webhook 进入 shell 历史
read -rsp "Paste WeCom webhook: " WECOM_WEBHOOK
echo
export WECOM_WEBHOOK
python3 -m etf_monitor notify
```

注意：本地 `notify` 不会检查日期；GitHub 定时任务才会加 `--require-today`。

---

## 第九部分：故障对照表

| 现象 | 最可能原因 | 处理 |
|---|---|---|
| Actions 里没有 `daily-etf-flow` | 工作流文件不在默认分支，或没启用 Actions | 确认 `.github/workflows/daily.yml` 已推送到 `main`；在 Actions 页面点 Enable |
| 红色停在第 `Check webhook secret` 步 | Secret 没加，或名字不是 `WECOM_WEBHOOK` | Settings → Secrets → Actions 里重新添加，名称完全一致 |
| 红色停在 `Fetch real data` | 交易所接口超时、被限流、当天份额还没出、GitHub runner 访问中国源不稳 | 重跑一次；看日志里是哪个接口失败；持续失败考虑自托管 runner |
| 绿色成功，但群里没消息 | `Send WeCom summary` 被跳过（数据不是今天），或 webhook 不对 | 点开该步骤日志；如果是“不是今天，跳过推送”，等数据出齐后手动重跑；如果是 webhook 错误，更新 Secret |
| 企业微信报错 `errcode` 非 0 | webhook 失效/机器人被删/地址复制错 | 重新添加群机器人，复制完整地址，更新 Secret |
| 手动运行发的是旧数据 | 手动触发不校验日期，会发最新可用数据 | 正常行为；等当天数据出齐后再运行，或看定时任务 |
| `fatal: remote origin already exists` | 之前已经加过 remote | `git remote set-url origin <仓库地址>`，再 push |
| `Repository not found` / `Permission denied` | 仓库地址不对、私有仓库没权限、gh 未登录 | 重新 `gh auth login`；确认用户名/仓库名；私有仓库要有写权限 |
| 仓库不是空的，push 报非快进 | 网页创建仓库时勾了 README | 最简单是重新建一个空仓库；或先 `git pull --rebase origin main` 再 push |
| 第一次跑很久/超时 | 缓存丢失，正在全量抓取 384 个交易日 | 等；成功后下次会明显快很多；超时可重跑，缓存会续上 |
| 某天定时任务被跳过 | 目标交易日是节假日，或份额/净值尚未更新 | 等数据出齐后手动重跑；默认次日 08:30 已尽量避开数据晚到 |
| 60 天后定时任务不跑了 | GitHub 对长期不活跃仓库会停用 schedule | 打开 Actions → Enable；或提交一次代码/README |
| Actions 分钟不够 | 私有仓库免费额度用完 | 改成 Public 仓库（代码/数据公开），或减少运行频率 |
| 机器人消息发到群里别人也看到 | 群机器人只能发到群 | 用只有自己的群；要私聊需用企业微信自建应用，不属于本教程 |

---

## 第十部分：安全与隐私

- `WECOM_WEBHOOK` 只放在 GitHub Secret；**不要**写进 README、代码、聊天、截图。
- 如果 webhook 泄露：进入企业微信 → 群机器人 → 删除该机器人 → 新建一个 → 更新 GitHub Secret。旧地址立即失效。
- GitHub **Public** 仓库意味着代码、配置、数据面板、报告都公开；不想公开就选 Private。Private 仓库的 Secret 同样是加密的。
- 工作流只读取代码和公开数据，不会读取你的个人文件；Actions 里使用默认的只读 `contents` 权限。
- 本教程不要求把企业微信账号密码、GitHub 密码或 token 发到聊天里。使用 `gh auth login` 时，授权在浏览器完成。

---

## 最后：一页检查清单

- [ ] GitHub 创建了**空仓库**（没勾 README/.gitignore/license）
- [ ] 代码已推送，`main` 分支里有 `.github/workflows/daily.yml`
- [ ] 企业微信群里已有「群机器人」，拿到了 webhook
- [ ] GitHub Secret 已有 `WECOM_WEBHOOK`（值是完整 webhook）
- [ ] Actions 里手动运行 `daily-etf-flow` 成功（绿色）
- [ ] 企业微信收到测试日报
- [ ] Actions 运行页面底部能看到 Artifact 并能下载 `report.html`
- [ ] 确认默认 cron `30 0 * * 2-6`（北京时间周二至周六 08:30，推送前一交易日）符合你的习惯
- [ ] 知道数据没更新时会跳过；需要时手动重跑

全部打勾，就完工了。
