# 09 · 使用说明

> 给**用这个工具的人**。你不需要记命令，也不需要懂代码——你告诉 AI 要测什么，
> 它自己调工具、自己跑、最后把证据和报告交给你。
>
> 这份文档只讲：**怎么说**、**你会拿到什么**、**哪些判断必须你来做**。
（装和跑都是 AI 的事。）
>
> 只想看「怎么装、Excel 怎么写、报告怎么看」的**用户版**：见 [13-USER-GUIDE.md](13-USER-GUIDE.md)。

**执行器支持矩阵**：只有 Node 栈（`runner.kind=playwright-node` + `browser.driver=cli`）。pytest 执行器栈已彻底移除，不再支持；`runner.kind=pytest` / `browser.driver=pytest` 会被拒绝。

## 这是什么

把「人工点页面做验收」变成「跑一遍、留证据、出报告」。

适合：每次上线前要手工点一遍的 Web 流程（登录、下单、审批、报表……）。

不适合：接口测试、App、性能压测。

## 你只需要做两件事

| # | 做什么 | 大概多久 |
|---|---|---|
| 1 | 告诉 AI 要测什么（一个网址 + 一个账号） | 一句话 |
| 2 | 看报告，做两个判断 | 5 分钟 |

**装也由 AI 做**，见下。

## 第一步：让 AI 装（只做一次）

把安装包丢给它就行——比如在 CodeBuddy 里说：

```
这个包你装一下：D:\share\agent-auto-test-v0.9.2-python-3.12-win_amd64.zip
装完把环境自检结果给我
```

它会自己：解压 → 建运行环境 → 离线装依赖 → 跑自检 → **注册成客户端技能** → 把自检结果报给你（按 `runner.kind` × `browser.driver` 的探针：默认 Node 栈是 python / 浏览器 / `@playwright/cli` / node / `@playwright/test` / 站点连通性）。
装完后技能目录是自包含的（带 `.venv` 和 `aatpy.cmd`），重启客户端就能在技能列表里看到。

安装包**不联网、不下载浏览器、不写注册表**，只用机器上已装的 Chrome。

> **如果你的 CodeBuddy 不能在这台机器上执行命令**（纯网页版 / 云端），
> 那就让 IT 或有权限的同事双击包里的 `install.cmd`——它会顺带把技能注册到 `%USERPROFILE%\.codebuddy\skills\agent-auto-test`
> （检测到 DSH 也会一起注册）。看到"完成"就算装好。
> 之后 AI 就能用了。

## 第二步：怎么说

开场它会问你固定的 7 个问题（每个任务都问，回答一次就行）。**提前想好这 7 个，能省一半时间**：

| 它问 | 你最好提前准备 |
|---|---|
| 测哪个流程/页面？ | 一个能打开的网址 |
| 哪个环境？ | 测试 / 预发 / 生产 |
| 怎么登录？ | 只给**账号**，或答应它"你自己登一次"。**不要给密码**——决策记录会把内容原样存下来 |
| 哪些必须测、哪些不测？ | 两句话：必测的、这轮不测的 |
| 什么算通过？ | "看到订单列表第一页 10 条"这种具体的 |
| 能造数据吗？ | 能不能新建/修改，会不会发通知 |
| 要不要看测试过程？ | 想亲眼看浏览器操作就说"要"（跑 `--headed`）；默认后台跑 |

第 1、3、4、5 个它一定问到（缺了没法开工）；第 2、6 个拿不到它会按最保守的方式做，并在报告里写明。

> **这是硬约束**：没把这 6 个问题的答案记下来，工具会拒绝冻结清单（报 `content.scope-missing`）。
> 所以每次任务的边界都会被留档，换环境/换范围也要重新记一次。



在 CodeBuddy 里直接说人话就行。几个真实例子：

```
用 agent-auto-test 给 https://uat.example.com/order/list 写一套冒烟用例，
账号 test01，登录我自己先登一次
```

```
把这批手工用例自动化：\\share\test\采购订单用例.xlsx
```

给 Excel 是**最常见**的用法。它会：解析表格 → 生成清单草稿 → 探页面取锚点 →
按你写的"步骤/预期"把每条补成可跑的用例 → 冻结前让你确认一遍。

草稿里它**不会替你猜**锚点和期望值。拿不准的会**带着截图来问你**：

> "CASE-02 的「查询」页面上有两个同名按钮，截图里 1 和 2，点哪个？"

你回一个编号就行。没补完的条目冻结不了清单，它会明确告诉你还差哪几条。

```
昨天那套订单流程再跑一遍，只看失败的
```

```
登录后进任务列表那条，断言是不是写错了？我看截图已经跳过去了
```

它会自己决定跑哪些步骤，中间可能反问你几件事（见下一节）。

## 它会问你什么（你只要回答）

| 它问 | 为什么问 | 你怎么答 |
|---|---|---|
| "这个页面要登录，帮我登录一下" | 需要一次真实登录态，它拿不到密码 | 在弹出的浏览器里登一次，或者把它要的账号给它 |
| "我准备测这 8 条，确认吗" | 清单是"测什么"的唯一依据，必须人确认 | 看一遍，删掉不要的、补上漏的 |
| "这条红了你判断是谁的问题" | 三类原因它分不清，只有人知道 | 看截图，一句话说明（见下一节） |

## 第三步：你会拿到什么

一份**网页报告**（`report.html`），四块内容：

1. **结果表**——每条用例通过还是失败、花了多久
2. **失败归因**——为什么红、证据、建议动作
3. **这一轮没测什么**——它主动交代漏了哪些
4. **证据**——每一步的截图；失败用例的完整 trace（能像录像一样回放，在 `.aat/runs/<run-id>/test-results/` 里，或 `aatpy replay` 直接打开）

整个报告目录可以打包走：截图、事件流、trace 都归档在 `test-report/evidence/` 下，链接不会断。

> 外发前注意：事件流（`evidence/events/*.jsonl`）与 `summary.md`/`report.html` 里的**绝对 URL** 已做凭据脱敏（userinfo、token/password 等 query 与 fragment 参数值换成 `***`；相对/嵌套 URL 按 N8 ①/③ residual，可能保留 token/userinfo）；`summary.md`/`report.html` 的 shot 标签与 `evidence/shots/index.jsonl` 按 N7-A 清洗（旧 run 重新生成报告也洗；归档 index 只保留 object+字符串 label 行，语法坏行/非对象/label 非字符串或缺失行跳过；当前 run 无源 index 时旧归档 index 不自动清理，外发前重新生成或清理旧 `test-report/`）。**path 与其它参数（如手机号）保留**；**截图 PNG、`trace.zip`、`.aat/runs/<id>/raw/` 原始报告、`test-results/` 附件、源 `shots/index.jsonl`、Node 原始 events、旧 `results.json`/旧 `.aat`、生成 `tests/` 标签/plan·smoke 输入均为原文**；`.aat/` 与 `test-report/` 发出去之前自己过一眼（N7-B；Owner-Agent 已接受，不构成 R10 豁免；N8 ①/③ 为 accepted residual）。**T14 边界（R3b）**：离线包 13 wheels/install-python 的 Windows 真机安装、Chrome/greenlet/Device Guard/IT 白名单/包体积尚未在本机验证，外发前按 [`docs/06-ROADMAP.md`](06-ROADMAP.md) R3b T14 清单自审；不写“Windows 已验证”。

## 你必须做的两个判断

### 判断一：红了算谁的问题

它会按规则给个候选，但**最终定性要你点头**：

| 定性 | 什么情况 | 你要做什么 |
|---|---|---|
| **A 用例/锚点问题** | 元素找不到、定位器失效（页面结构变了、锚点过期） | 让它改用例或锚点，别急着提缺陷 |
| **B 产品缺陷** | 断言不通过、接口返回业务错误，手工复现同样失败 | 提缺陷单，这条测试**保留红** |
| **C 环境问题** | 网络不通、被限流（429/502/503）、超时且没有请求记录 | 排查环境后重跑，别判成产品缺陷 |

> 定性词表以 `aatpy/core/triage.py` 的规则表为准；`未定性` 表示人还没点头，闸门会拦。

**关键**：B 类（产品缺陷）绝不能让 AI 改成绿。测试变绿但缺陷还在，比红着更糟。

### 判断二：「没测什么」你能不能接受

报告里有一节「这一轮没测什么」，比如：

> 审批流：演示页没有审批，需要审批人手机确认，本轮不自动化

你看一眼：这些空白**是否可以接受**。不能接受就让它补；能接受，报告才算过关（工具会强制要求写，写不出来不给过）。

## 什么时候它会停下来找你

工具设计成**该停就停**，不会自己乱猜：

| 情况 | 它会说 | 你要做 |
|---|---|---|
| 环境缺件（Chrome 没装、依赖没装） | "环境自检未通过" | 按它说的装，或找 IT |
| 需要人工登录 / 扫码 | "需要你登录一次" | 手动登一次 |
| 清单里有它不确定的期望值 | "这条预期是什么" | 告诉它正确值 |
| 有失败但没定性 | "还有 N 条未定性" | 做判断一 |
| 目标站点连不上 | "目标站点连不上（连接被拒绝/超时）" | 查地址端口、VPN、服务有没有启；**它不会硬跑一轮** |
| 页面上有同名按钮，它拿不准 | 发一张标注截图："1 和 2，点哪个？" | 回一个编号 |
| 配置文件被写坏了 | "content.config-bad: .aat/config.json 不是合法 JSON（第 2 行第 1 列）" | 修好 JSON（字符串用双引号、不能有注释/尾逗号），或直接删掉 `.aat/config.json` 用默认配置 |
| 参数写错了 | "usage.unknown-flag: 未知参数：--case" + 可用参数清单 | 让它按列出的参数重写，别让它猜 |

## 默认看不到浏览器窗口

测试默认是**无头**跑（headless），屏幕上看不到浏览器在动——这是有意的：更快、不抢焦点、
公司机也不会因为弹窗被安全策略打断。

过程中的证据仍然完整：

- 每一步都有截图（`test-report/evidence/shots/`）
- 失败的用例有 trace，可回放
- 报告里能逐条看

**想亲眼看它操作**：加 `--headed`（Node 与 pytest 执行器都生效；pytest 命令末尾追加 `--headed`；`smoke --headed` 同样透传）

```bash
aatpy.cmd run --headed        # 跑用例时把浏览器窗口显示出来（pytest 也生效）
aatpy.cmd recon --url <url> --headed
```

或者在 `.aat/config.json` 里固定：

```json
{ "runner": { "options": { "headed": true } } }
```

> `--headed` 在有桌面会话的机器上才有效；远程会话/无桌面环境会起不来。

**headed 的优先顺序（0.10.1 / #215 P1）**：`--headed` > `.aat/decisions/` 最新 scope 决策的 `payload.headed`（bool）> `--no-ask` > `runner.options.headed` > TTY 询问（仅 stdin TTY 且非 `--json`）。scope 的 `headed` 就是开工第 7 问的答案（问一次记一整个任务），所以它压过 `--no-ask` 与 config；`--no-ask` 仍压过 `runner.options.headed`，只是不再打印询问。agent/CI 固定用 `aatpy run --no-ask`：scope 写了 `headed:true` 仍会开窗，`headed:false` / 没写则无头。坏 JSON / 非 scope 决策 / `headed` 非 bool 都忽略并回退旧行为。

## 目录命名：一律会话目录

每个任务一个目录，名字 `<YYYYMMDD-HHMMSS>-<任务名>`，放在 `sessions/` 下：

```bash
aatpy.cmd session new --name 查询冒烟     # → sessions/20261214-161530-查询冒烟
aatpy.cmd session new --name 查询冒烟 --profile batch-smoke   # 批量冒烟：runner.options.tracing=off + workers=1
```

已经自己建过（比如 `vclmop-smoke-20261214`）？规整它：

```bash
aatpy.cmd session adopt --name 查询冒烟   # 改名并挪进 sessions/
```

## 多会话并行（同时跑多个任务时）

同一个目录只够一个会话用：`plan.json`、`tests/`、`.aat/` 证据、`test-report/` 都在根下，两个任务同时开工会互相覆盖。

**一个会话一个目录**：

```bat
aatpy.cmd session new --name 订单冒烟
cd sessions\20261214-101530-订单冒烟
```

- 目录名是 `<时间戳>-<任务名>`；任务名里的 `<>:"/\|?*` 会换成 `_`，超长截到 40 个字符
- 同一秒、同名会直接拒绝（报 `content.session-exists`），**不会覆盖**已有会话
- 会话目录不自动清理：要归档就把整个目录打包（含 `test-report/` 和 `.aat/`），要删就整个删
- 不在会话目录里也能跑（老工程兼容），只是 `doctor` 和 `pipeline` 会多一行提示

## 0.9.13 实测三坑修复（v0.9.14 / #163）

- **批量 recon 弹窗 + 会话**：`--from-pages` 推荐带已登录会话——`aatpy recon --from-pages pages.json --session login --only-text "查询,重置"`（`default` 会话不是登录会话；不带 `--session` 时走 default 并按 `browser.authState` / `--auth-state` 注入）。CLI 驱动在 `open`/`state-apply` 后自动 `dialog-dismiss`；`is_open`/`current_url`、state-apply 的 run-code 步骤、`collect`/title 被 alert 挡（`run-code is blocked by an open … dialog`）时自动 `dialog-dismiss` 并重试（0.10.1 起每次最多 3 次、间隔 0.3s；持续被挡仍 `env.cli-failed`，失败页不写/不覆盖 facts）。`do click/fill` 的 run-code 默认**不**自动 dismiss（显式 `do dialog accept/dismiss` 不变）；pytest 驱动不处理弹窗。**自动 dismiss 是兜底，复用已登录会话仍是最稳路径**。
- **assets 源路径允许相对 `..`**：`sources/index.json` 的 `inputs[].path` 与 `_meta.sources[].path` 允许相对路径含 `..`（如 `../../辅助人管理查询冒烟-测试用例-13条.xlsx`、`a/../b.xlsx`、`..\..\x.xlsx`；路径只是来源元数据、绑定靠 `sha256`，不归一/不改写 index）；仍拒绝对路径 `/…`、`C:…`、UNC `\\…`。`assets export → verify → import → session new --from-assets` 全通。
- **`--profile batch-smoke`（避开 safe-delete 假红）**：`aatpy session new --name <任务> --profile batch-smoke` 或 `aatpy init --dir <目录> --profile batch-smoke` 会一次写好 `.aat/config.json` 的 `runner.options.tracing="off"` + `workers=1`（只 merge 这两键；可与 `--base-url` 同用）；不给 `--profile` 时 config 逐字节不变（v0.9.14 当时；v0.9.19 起默认已安全，见新节）。只认 `batch-smoke`（大小写敏感）；非法/缺值/与 `--from-assets` 同用、`session adopt --profile` → `usage.bad-value`（exit 2，不建目录/不改文件）。只影响默认 Node 执行器（pytest 栈的 tracing 仍由 pytest.ini 决定）。

## 探索加速（v0.9.13 / #140）：批量 recon / 文案过滤 / 无锚点快路径 / pytest --headed

- **一次 recon 多页（O1）**：把页面写成 `pages.json`（`[{"name":"order-list","url":"https://.../#/order/list"}, {"url":"/#/home"}]` 或 `{"pages":[...]}`；相对 URL 需 `.aat/config.json` 有 `baseUrl`）。`aatpy recon --from-pages pages.json --session login --json` 串行跑完，整批只开一个 `browser.session`、auth 只加载一次；**默认会话 `default` 不是登录会话，推荐带 `--session <已登录会话>`（如 `--session login`）**；不带 `--session` 时走 default 并按 `browser.authState`/`--auth-state` 注入（open/state-apply 后自动 dismiss、`is_open`/collect 被挡自动 dismiss 一次并重试是兜底）。输出 `pages[]` + `summary{total,ok,failed,skipped,anchors,warnings}` + `errors[]`；失败页不写/不覆盖旧 facts，其余页继续；全部成功/全跳过 exit 0，任一失败 exit 3（`--json` 仍给 aggregate）。页名：显式 `name` > URL 末段 > `page-NN`，重名 fail-fast；`needsRecon:false` 的页跳过（全跳过不启浏览器/不加载 auth）。
- **只留要用的锚点（O2）**：`--only-text "查询,新增"`（逗号/中文逗号；空白归一、拉丁不区分大小写、CJK 原样、OR）或页面 `targets`（只读；CLI 显式覆盖页面 targets，不并集）。在 dedupe 后按锚点 `name`（截 40 字）子串匹配，保留原 ID/顺序/空号；`stats.anchors`=保留数、`stats.nodes` 不变；facts 增加 `filter{targets,before,kept,dropped,source}` 与必要 `warnings`。无匹配时写 0 锚点 facts + `filter-no-match` 警告 + exit 0（不重跑 0 节点）；保留 >10 只 `filter-over-target` 警告不截断。**没有 `--targets` 参数**；targets 脱敏后入库、不进日志（argv `--only-text` 打码）。
- **无锚点快路径（O3）**：`contains`/`notContains`/`url`/`minRows`/`custom` 断言与 `goto`/`waitForResponse` 动作**不需要锚点**；只有 case 的全部步骤与断言都无锚点时才可以 0 次 recon 直接 `plan lint → lock → gen → run`。需要 `visible`/`text`/`click`/`fill` 等锚点动作或断言的用例仍必须先 `recon`（工具不会自动跳过 recon；`plan draft` 仍是 `draft:true`，要人确认）。`smoke --pages pages.json` 适合无 plan 的批量页面冒烟；要批量取锚点用 `recon --from-pages`。
- **pytest `--headed`（O5）**：`runner.kind=pytest` / `--driver pytest` 下 `run --headed`、`runner.options.headed: true` 与 `smoke --headed` 现在都真正把 `--headed` 传给 pytest（追加在命令末尾）；`--no-ask` 优先于 `runner.options.headed`；非 headed 的 pytest 命令逐字节不变，Node 执行器/`--workers`/`--trace`/login/do/recon 不变。真桌面窗口仍属 T14 手工项（无桌面/远程会起不来）。
- **本轮未做（residual）**：O4（snapshot 与 recon 合并）/探索默认不开窗、#141（prepare-lite）、#146（assets 目录）另行排期；单 URL/默认行为/契约不变；`--from-pages` 只做串行批量、不做多页 JS/worker（并行 worker 见下一节 #238）；不读 plan/prepared。详见 [`docs/06-ROADMAP.md`](06-ROADMAP.md)。

## 探索提速 v2（#238）：项目清单复用 + 增量 recon + 并行 workers

目标：下一次探索复用上一次的「页面清单 + 目标文案 + facts」，少 recon、少等待、少手拼 `pages.json`；**`plan` 仍是唯一必须人确认的关**（不会自动改 plan/lock）。不新增 LLM/依赖，不改 `plan_hash`/lock/`anchorDigest` 语义。ATO-2026-029 起另含复用安全与清单加固（auth/过期/会话指纹、密钥 HMAC、跨进程锁/原子写/0600/符号链接拒绝、凭据行不落清单、真实 Chrome 验证）。

**一份可直接照抄的 `pages.json`**（相对 URL 需要 `.aat/config.json` 的 `baseUrl`；`needsRecon:false` = 这页先不探）：

```json
{
  "pages": [
    {"name": "order-list", "url": "/#/order/list", "targets": ["查询", "新增"], "title": "订单列表"},
    {"name": "home", "url": "/#/home", "targets": ["查询"]},
    {"name": "help", "url": "/#/help", "needsRecon": false, "title": "暂不探查"}
  ]
}
```

第一次跑完项目里就有项目级清单 `.aat/pages.json`（行字段 `name`/`url`/`targets`/`needsRecon` 已沉淀，`lastRecon` 记录采集摘要）：

```bash
# 1) 第一次：普通 pages 文件；跑完自动 upsert 进 .aat/pages.json
aatpy recon --from-pages pages.json --session login --json
# 2) 下一次任务：直接复用项目清单（未变页 unchanged 跳过，不启浏览器、不访问该页）
aatpy recon --from-pages .aat/pages.json --session login --json
# 3) 只改动一页？写一个只含该行的稀疏文件；只更新并只运行列出的行
cat > update.json <<'EOF'
[{"name": "order-list", "url": "/#/order/list", "targets": ["查询", "导出"]}]
EOF
aatpy recon --from-pages update.json --session login --json
# 4) 并行：>=2 个可执行页时按输入顺序轮询分给独立 worker；默认 1 = 串行
aatpy recon --from-pages .aat/pages.json --workers 2 --auth-state auth-state.json --json
```

- **A · 项目清单复用**：`.aat/pages.json`（`{"schemaVersion":1,"pages":[...]}`，也接受根数组）把「页面 → targets → needsRecon」沉淀下来；任意 `--from-pages <file>` 在成功/部分失败/全跳过时按 `name` upsert：已有行原位更新、新行追加、未列出的行保留（稀疏文件 = 只更新/只运行列出的行）。下一次直接 `--from-pages .aat/pages.json`；相对 URL 保持原文、按当前 `baseUrl` 解析。`--only-text` 原文**不**写入项目清单（页行自带 `targets` 才沉淀）；`auth-state` 不进清单。普通 pages 文件的既有 stdout/`pages[]`/facts/审计顺序不变。**加固（ATO-2026-029）**：`.aat/pages.json`/`.aat/pages.key`/`.aat/pages.lock` 新文件 0600（POSIX；既有更严且 owner 可读权限如 0400 保留；0000/0200/0100 收紧 0600）、原子写（临时文件 + `os.replace`，清理 `.pages-*.tmp`）、符号链接拒绝（`.aat` 目录、清单、密钥、锁；`content.pages-missing`；仅此 `--from-pages` pages 状态文件范围，默认日志/单 URL recon 仍沿用既有行为）、`.aat/pages.lock` 跨进程锁串行化清单**读取**→合并→写回（项目清单输入的读取也在锁内；并发 recon 不丢行/不坏 JSON）；**含疑似凭据的 URL/targets 行不落清单**（`redact_url`/`redact_text` 会改写即视为凭据；仍可运行；stderr warning 不回显值；写回时移除同名旧行；按最终生效行判定，旧凭据行被新干净同名行替换不会误删/误警告；项目清单里的凭据行强制运行——即使 `needsRecon:false`——并移除）。
- **B · 增量 recon（仅输入是 `.aat/pages.json` 时默认启用）**：未变页返回 `status:"skipped", reason:"unchanged"` + `reusedFrom`/`anchors`/`anchorDigest`/`collectedAt`（可追溯），整批不启浏览器/不校验或注入 auth/无 `browser.session`（既有 auth 过期预警仍可能读取现有 auth 文件打 stderr warning）；`render` 显示 `[SKIP] <page> unchanged（复用 .aat/facts/<page>.json，锚点 N）`。复用前要求：行指纹与 `lastRecon.fingerprint` 一致，facts 合法、`page`/脱敏 `url` 匹配、有 `collectedAt`，`anchorDigest` 与 `lastRecon` 及现算一致。**指纹（ATO-2026-029）** = 项目密钥 HMAC-SHA256（`.aat/pages.key` 32 字节/0600，不写清单/不进资产；旧 `sha256:` 指纹或旧/缺 key 元数据 → 一次重探后刷新），覆盖 page、解析后 URL、有效 targets/source、aria 脚本、采集器摘要、**auth-state 文件内容摘要 + 过期状态（ok/expiring/expired/unreadable）+ base session 名**。**以下必重探**：url/targets/CLI `--only-text`/aria 变化；auth 文件内容变化、增删 auth、session 名变化；auth `expired`/`unreadable`（**永不复用**）；`expiring`（24h 内未过期）指纹一致可复用；facts 缺失、旧 facts 缺 `collectedAt`/`anchorDigest`、摘要不符/被改；行内 `needsRecon:true`。`needsRecon:false` 仍跳过。`summary.anchors` 计入 unchanged 复用锚点（`needsRecon:false` 不计）。全跳过短路不启浏览器/不注入 auth；但若 auth 配置/状态与元数据不一致会先重探（`--auth-state` 缺失/坏按既有 `env.auth-state-*` 失败，不再静默 all-skip）。**边界**：`unchanged` 是「项目清单行 + facts 摘要自洽」的**本地复用**，不是线上 DOM/JS 改版检测——线上页面改版而清单未改时可能复用旧锚点；要强制重探把该行 `needsRecon` 设为 `true`（可长期保留；删掉/改回 `false` 恢复）。预登录会话（`--session` 已登录、无 auth 文件）的登录/登出/换账号在浏览器外不可观测 → 仅 session 名入指纹（边界）。没有 `filtered` 跳过原因。
- **C · 并行 workers**：`--workers <n>` 仅用于 `--from-pages`（默认 1；无值/非十进制正整数/0/单 `--url` 配 workers → `usage.bad-value`，浏览器动作前失败；派生 worker 会话名超过 base 64 字符上限也 `usage.bad-value`，写清单/浏览器前失败；错误 fix 按来源提示 `--session` 或 `browser.cliSession`）。`workers=1`（或只有 1 个可执行页）走既有串行路径，输出/facts/CLI 调用顺序不变；`n>1` 时有效 worker 数 = min(n, 可执行页数)，按输入顺序轮询分配 slot：**同一 slot 的页面严格串行驱动同一会话，不同 slot 并行且各有独立会话**；worker 0 复用 base 会话（如 `--session login`），其余用 **`base-aat-w2`/`base-aat-w3`…**（如 `default-aat-w2`；命名空间降低与用户会话误撞；已有用户会话恰名 `<base>-aat-wN` 仍可能被复用），各 worker 独立 CLI 会话/page 状态与独立 `browser.session`/`browserSession` 审计；单页 `AatError` 隔离，`pages[]`/`errors[]` 仍按输入顺序，任一失败 exit 3，summary 同义；`Logger` 写序加锁保证 seq 连续。并行鉴权：`--auth-state`/`browser.authState` 整批只加载一次、每 worker 各自注入；已有登录会话只有 base worker 复用（**并行请带 `--auth-state`**，或为每个 worker 单独登录）。并行结束保持 keep-open：按需 `aatpy do close --session <base>` 与 `-aat-w2`… 收尾。
- **真实 CLI 配置（ATO-2026-029）**：`browser.cli` 写字符串命令或参数数组都行，两种形式都会按会话注入 `-s=<session>`（数组配置不再共享默认会话）；**若配置命令里已显式写了 `-s=`/`--session`，以配置为准、不再重复注入**（硬编码会话会让并行 worker 共用该会话；隔离请用 `--session`/`browser.cliSession`）；`recon`/`do`/`login` 调真实 CLI 时以**项目根为 cwd**，所以 `.playwright/cli.config.json`、daemon workspace/session 身份与 `--cwd`/项目根一致。真实 `@playwright/cli` 默认（无项目配置）在普通本机可用；本机受限环境可在项目根放 `.playwright/cli.config.json` 指定 `channel: chrome`、`chromiumSandbox: false`、`args: ["--no-sandbox"]` 等（这是 Playwright CLI 自己的配置，不是 aatpy config）。
- **真实 Chrome 验证（ATO-2026-029 R7）**：本机 macOS + 系统 Chrome + `@playwright/cli 0.1.26` + 本地演示站已真跑通过（最近一次 `Ran 2 tests in 43.818s OK`，skipped=0）：`workers=2` 真实独立会话/顺序（真实 CLI daemon 目录出现 `default.session` 与 `default-aat-w2.session` 两条会话记录，且逐页 `title` 来自真实页面）、`--auth-state` 双 worker 注入、项目清单第二次全 unchanged（仅 `command.start`/`command.end`，无 `browser.session`/页面动作）、auth 内容变化/过期 JWT 必重探、挂起页真实超时隔离（错误码为 `env.cli-timeout`、其他页 ok、errors 输入顺序、exit 3）。可重复 opt-in 测试（输出须 `Ran 2 tests … OK`；若 skipped=2 说明环境未满足）：`AAT_REAL_CHROME_SMOKE=1 AAT_REAL_CLI="$PWD/.cache/node/node_modules/@playwright/cli/playwright-cli.js" python3 -m unittest -v tests-py.test_browser_commands.RealChromeReconSmokeTest`（默认/CI skip；`AAT_REAL_CLI` 省略时用仓库根 `.cache/node/...`）。**仍属 T14**：Windows/Edge、真实公司站点/SSO/验证码、真实多账号权限差异未验证；不宣称线上 DOM 改版检测。
- **不做 / 边界**：不改 `plan_hash`/lock/`anchorDigest`/facts 既有字段/锚点算法；不自动改 plan/lock；不新增 LLM/依赖/命令/动作/断言/事件/错误码；不把并行扩到 login/do/smoke/run；#141 prepare-lite、O4、线上页面指纹另排期。普通页行镜像用户 pages 文件里的 URL/targets 原文（0600/POSIX；别把凭据写进清单；疑似凭据行不落清单）；不含 auth-state 值/CLI `--only-text`/密钥。`.aat` symlink 拒绝仅覆盖 `--from-pages` 的 pages 状态文件（清单/密钥/锁）；默认 `.aat/logs/` 与单 URL `recon`/`do`/`login` 仍沿用既有 `.aat` 行为。

## 资产复用与运行对比（v0.9.13 / #146）

- **导出**：`aatpy assets export --to order.assets`（目标必须不存在或空；无 `--force`）。只带白名单：`plan.json`、`.aat/config.json`、`.aat/plan.lock.json`、`.aat/decisions/<scope>.json`、可选 `.aat/sources/{cases,manual,index}.json`、`.aat/facts/*.json` + 生成的 `README.md`/`_meta.json`；**不带** auth-state/login、runs/logs/explore/questions/evidence/test-report、截图、tests/support/node_modules。`browser.authState` 剔除 + warning；允许内容里的凭据/敏感 URL/凭据键/凭据文件名 → 硬拒（`content.asset-credential`）；错误/日志/README/meta 不回显值/绝对 home。
- **校验/导入**：`aatpy assets verify --from order.assets` 只读**自洽**校验白名单/凭据/config/plan/lock/scope/sources/digest（`sha256-manifest-v1`）/anchor（`{id:locator}` 摘要）/README（JSON additive `freshness:"not-checked"`；文本写明「仅自洽校验——不对比线上页面、不读取源 Excel、不检测过期」；项目 index / 源 Excel 变化不影响 verify）；`aatpy assets import --from order.assets --into 新目录` 导入空目录/不存在目录；root 仅允许已有 `.aat/logs`（保留）；不写 session/scaffold/tests（只落资产；要完整可跑会话用 `session new --from-assets`）；不覆盖已有内容；写 `.aat/assets-meta.json`。
- **建会话（带来源）**：`aatpy session new --from-assets order.assets`（`--name` 可省，默认资产目录名去 `.assets`；`--base-url` 与 `--from-assets` 互斥；baseUrl 来自资产 config）。先完整校验资产再建目录；`--dir`/目标不得在资产目录内（否则 `content.asset-target-invalid`，不创建任何目录）；`session.json.assetSource{assetDir,assetDigest,importedAt,pages}` + `.aat/assets-meta.json`；错误用相对路径（成功 JSON 的既有 `path`/`sessionsRoot` 可绝对，属兼容例外）；**仍需按既有流程 `aatpy login`**（资产不含登录态/凭据）。`session adopt` 不支持 `--from-assets`。
- **锚点/lock 绑定**：导出时按 facts 锚点 `{id: locator}` 计算 `_meta.pages` 摘要；verify/import/from-assets 缺页/多页/摘要不符 → `content.asset-anchor-mismatch`；`gen` 对已绑定资产的已有页缺失/摘要变化 → 拦（`content.asset-anchor-mismatch`，写生成物前），不在 meta 的新页允许 fresh；旧会话无 `.aat/assets-meta.json` 行为不变；lock 原样带入保留 `lockedAt`、不重算/不自动 lock，失配 → `content.asset-lock-mismatch`（先 `plan lock` 再重新导出）。v0.9.15 / #168 起 `plan lock` 还绑被引用锚点摘要 `anchorDigest`/`anchorCount`（`hash` 仍只算 plan；旧 lock 无字段照旧）：lock 后重采 locator 变 → `plan lint` `anchor.stale` / `gen` `content.anchor-stale`（写生成物前拦，不写生成物）；确认后 `plan lock` 刷新摘要（不会被卡死）。
- **来源（provenance）**：`run`（Node/pytest/smoke/pipeline/`--no-log`）写 results additive `provenance{mode,assetDigest,importedAt,freshReconPages}`：无资产=fresh；资产未变=from-assets；新页/改页=mixed（`freshReconPages` 升序）；旧 results 不改写、旧报告输出逐字节不变；新 run 报告增 `- 来源：<...>（覆盖范围声明，非质量标签）`（md/html/xlsx 汇总行/standalone/json 同源）。
- **对比**：`aatpy report --run <当前> --compare <基准>` 写独立 `test-report/compare.md`（`--json` 增 `comparePath`/`compare`；文本增 `对比：test-report/compare.md`）；默认 summary/html/xlsx/standalone 逐字节不变；差异不失败（`--check` 仍只看当前 problems）；缺 base → `content.run-not-found`、无 current → `content.no-run`、坏 JSON/形状 → `content.run-bad-json`、`--compare` 无值 → `usage.bad-value`；compare.md 只含 run-id/汇总/状态迁移（fixed/regressed/new/removed/unchanged/changed）/来源/collectError 布尔，不含原始 error/stderr/title/凭据；不传 `--compare` 不写/不删旧 compare.md。
- **边界**：`sources/index.json` 的 `inputs[].path` 与 `_meta.sources[].path` 允许相对路径含 `..`（`../../x.xlsx` 等；来源元数据、绑定靠 sha256，不归一/不改写），仍拒绝对路径 `/…`、`C:…`、UNC `\\…`；`sources.columns` 整棵子树放行（含 `expected`/`steps`/列名键），值仍做凭据扫描；凭据文件名/键按设计拒绝（`facts/token.json`、列名键 `password` 等；业务值 `Token`/`Password`/`密码错误` 放行）；源项目 `.aat`/plan/config/lock 符号链接也拒（`asset-invalid`）；资产 `.aat/decisions/` 只允许 `_meta.scopeDecision` 一个文件。真实资产目录、真 login+验证码、真 Chrome/pytest、Windows/GBK、真实 compare/复用耗时收益未在本机验证（T14）；多环境 `--env`、页面指纹/稳定锚点（#146-P1b）、D `--require-fresh` 闸门、按时间判过期、压缩/大产物、截图入资产、compare 进 HTML/xlsx 延后；`assets verify` 只自洽不判过期；O4/默认不开窗、#141 prepare-lite 不做。

## 测试资源新鲜度（v0.9.15 / #168）

只说「快照对账」，不说「新鲜度保证」：`anchorDigest` 相等只说明被引用锚点的 `{id: locator}` 没变，**不**证明线上页面没变（页面可能改版而 locator 字符串仍相同 → 锚点腐化仍可能）。

- **A · plan lock 绑锚点摘要**：`plan lock` 在 plan 引用了锚点且当前 facts 能解析时写 `anchorDigest`/`anchorCount`（被引用锚点**去重**后的 `{id: locator}` 规范 JSON sha256，与 `_meta.pages` / `facts.anchorDigest` 同算法；`hash` 仍只算 plan、语义不变；无锚点/facts 为空不写不绑定）。lock 后 `recon` 重采且被引用锚点 locator 变 → `plan lint` 报 plan 级 `anchor.stale`（`caseId=null`；`anchor.unknown` 优先；plan 改过时 `lock.hash != plan_hash` 不判；旧/畸形 lock 跳过；旧 facts 照常按 anchors 现算）；`gen` 报 `content.anchor-stale`（exit 1，写生成物前拦，`--dry-run` 同样；不写 `tests/` 与 `.aat/gen.json`）。确认新 facts 还对得上 plan 后 `aatpy plan lock` 重新冻结刷新摘要（**不会被这条卡死**；其它 lint 违规照旧阻断）。
- **B · facts 采集信息**：`recon`（CLI 单页 / `--from-pages` 批量 / pytest 驱动）写 facts 时带 `collectedAt`（ISO8601 带本地时区偏移、秒精度）与 `anchorDigest`（该页**写入的** anchors 的摘要；`--only-text` 按保留锚点算、0 锚点也写；`--no-log` 也写）；旧 facts 缺字段照常；`collectedAt` 不参与判定（没有「多久算过期」规则）；A 的比对按当前 anchors 现算，不读存储值。
- **C · Excel 源 sha 提示（一律非阻断，exit 0）**：改完 Excel 忘了重新 ingest 就再跑 `ingest` → 覆盖旧 index 前对比旧 `inputs[].sha256` 与当前磁盘文件（按 `inputs[].path` 相对 root 解析，含 `..`；缺文件/坏 index 静默）→ stderr `Excel 已变更，请重新 ingest` + JSON `staleInputs` + render 一行；本次 ingest 会按最新文件刷新（之后不再提示）；`--probe` 不检测。资产会话（有 `.aat/assets-meta.json`）里 index 与 `meta.sources` 不一致（改 sha / 增删 path）→ `gen` stderr/render 警告 + JSON `warnings:[{code:"sources-stale",paths}]`，提示 `重新导出资产`（照常生成）；无 meta 的 fresh 会话不比较；不读磁盘 Excel（换机器/资产导入不误报）；`--dry-run` 同样提示。
- **E · `assets verify` 只自洽校验**：verify 只校验资产包内 digest / 锚点摘要 / lock / sources 记录互相一致；**不对比线上页面、不读取源 Excel、不检测过期**（JSON additive `freshness:"not-checked"`；export/import 不加）；项目 index / 源 Excel 改了 verify 仍 OK（设计边界）；README 同口径。
- **仍不做 / 未验证**：D `--require-fresh` 闸门（无新 flag）；页面指纹/稳定锚点（#146-P1b）→ 锚点腐化仍可能；按时间判过期；`anchor.stale` 是 plan 级摘要不一致，不能定位哪个锚点/哪页变了；旧 lock 不迁移（下次 `plan lock` 才绑定）；C2 只在有 `.aat/assets-meta.json` 的会话提示（源项目导出后 index 再变无提示，要重新 export 才知道）；`aatpy verify`（顶层）不查 lock/锚点；真 Chrome/真站点、真 Excel/WPS 保存后的 sha、Windows `..\..\`/跨盘符、多时区未验证（T14）。

## 语义适配层（v0.9.17 / #180 R1，opt-in）

老系统页面里常有「看起来能点、但没有任何 role」的 div/span 按钮或下拉项：`recon` 的 `COLLECT_JS` 只收带 `role`/原生语义的元素，这些控件进不了锚点。`browser.aria` 让 `recon` 与生成的用例在页面脚本执行前给它们补上 `role`，让 `getByRole(...)` 能定位；**默认不开启**，旧行为与旧生成物逐字节不变。

**怎么开启**：编辑 `.aat/config.json`（无新 CLI flag / 无新命令 / 无新依赖）：

```json
{
  "browser": {
    "aria": { "enabled": true, "presets": ["gwt"] }
  }
}
```

- 缺省、`null`、`enabled:false` = 关；`enabled` 只接受 JSON 布尔值；`presets` 当前只支持 `"gwt"`（字符串数组，重复按首次出现去重；`enabled:true, presets:[]` = 只上核心通用规则）。**只要 `browser.aria` 是对象就做结构校验**（关着也校验拼写/未知 preset/未知键）→ 非法 `content.config-bad`（exit 1，消息带字段路径，不回显整个 config）。不要把它写进别处；`run` / `verify` / `doctor` 不读该字段。
- 启用后：`recon` 在页面脚本前用**同一份组合脚本**（preset(s) 在前、core 在后，一次 `addInitScript`，全帧）注入；CLI 在既有 open/auth 动作成功后再 `goto` 一次（已有 page 也重载），pytest 在 `goto` 前对 page/context 注入；`gen` 生成的 Node `support/aria.ts`（auto fixture）与 pytest `support/aria.py`（autouse fixture）内嵌**同一个字符串**，让执行侧同样注入。**改了 `browser.aria` 要重跑 `aatpy gen`**（`run`/`verify` 不读配置）；旧 plan/lock 无需改、无需重新 lock。
- 补丁只加 `role`（button / listbox / option）与来源标记 `data-aat-aria-patched="1"`；**不写 `aria-label`**、不改文字/class/style/事件/结构；名字一律取元素现有的 `aria-label` 或归一化 `innerText`，读不出名字不转正。核心没有站点类名；当前只有最小 **gwt** preset：`.gwt-FilterPopupPanel`→`listbox`、`.gwt-FilterPopupPanel .gwt-Label`→`option`、`.gwt-StackPanelItem`→`button`（其余 GWT 按钮靠通用伪按钮规则：onclick / class token `/btn|button/` / `cursor:pointer`）。其它站点需新 preset（R3 不做）或让 AI 改页面。
- **`semanticSource` 怎么读**：仅 `recon` **本次启用** aria 时，facts 的每个 anchor 在 `stability` 之后多 `semanticSource: "native" | "patched"`（`patched` = 该元素被核心写了 role、有 marker；`native` = 原有 role/原生元素/无 marker；按元素判定，patched listbox 里的原生 button 仍是 native）。关闭 aria 时 facts 完全没有这个键；它只是 additive，不参与 `anchor.id`/`anchorDigest`/lock 摘要；补丁后 locator 变了 → 既有 `anchor.stale`/`content.anchor-stale` 照常报。
- **关闭 / 回退**：把 `browser.aria` 设为 `{"enabled": false}`、`null` 或删掉，然后**重跑 `aatpy gen`** 去掉已生成的 `support/aria.*` 与 import；旧 facts 没有 `semanticSource` 照常使用，旧 plan/lock 不用改。
- **已知边界（如实说）**：这是 opt-in 的启发式，可能误伤（例如把容器当按钮）或漏检；无名字的候选跳过；只监听 childList（不监听 class/onclick 属性变化），后改属性可能漏扫；不刷新已变文案；不补表单 label（规则 A）、不从 title/img alt/icon class 补名字（规则 C）、不写 `aria-required`；`cursor:pointer` 单独信号在 `table` 内保守跳过；table 内 div/span/li 若有 onclick/class 强信号仍可补。注入是**全帧**的，但 `COLLECT_JS` 仍只读主文档（不产 frame anchor/`frameLocator`，R4 不做）。CLI 启用 aria 时目标页会**多一次导航**（第一次文档可能未 patch、不用于采集）；该 CLI 会话的 init script 对后续页面持续生效（`do` 不读 aria 配置也会被 patch；要清用 `do close` / 新会话；`do`/`login` 不主动注入）。页面自己写 `data-aat-aria-patched` 可能被误判为 patched。真实 GWT 站点效果未验证（只用离线 GWT-style fixture + 合成 DOM）。

## 超时 / 登录过期 / 截图空白 / do 定位（v0.9.18 / #184）

- **超时三处旋钮，单位别混**：`runner.options.{timeout,actionTimeout,navigationTimeout}` 是**秒**、**Node-only**（写进 `playwright.config.ts` 的顶层 `timeout` / `use.actionTimeout` / `use.navigationTimeout`；缺省不写、旧 config 逐字节不变；非法值 `content.config-bad` 不写文件）；`steps[].timeout` 是**毫秒**（1–600000，仅 goto/fill/click/select/check/upload/hover/waitForResponse；pytest/Node 两栈都生效）；`run --timeout <秒>` 是**秒**、仅 Node、只覆盖 test 级超时（CLI > config > Playwright 默认），不改 config/生成物；pytest 栈给 `run --timeout` → `usage.bad-value`（改用 step 级）。`run --timeout` 与子进程硬上限 `env.node-timeout`（1800s）是两个旋钮。`steps[].waitUntil`（仅 goto：`domcontentloaded|load|networkidle`）决定 goto 等哪种 load 事件；`networkidle` 合法，但 `verify` 只对 goto 的两种合法写法豁免禁用词。页慢优先 `domcontentloaded` + 放宽 `steps[].timeout`；不要让 step 超时大于 test 级超时。`--help` 会按 `allowed_flags` 自动打印该命令全部参数（含全局参数），不再手写。
- **登录态过期预警**：`login` 成功保存后从 auth-state 的 cookies/localStorage/sessionStorage 里的 JWT `exp` 取最早值写进 `.aat/login/state.json` 的 `expiresAt`（只写时间，不写 token；无 exp 不写、逐字节同旧）。之后 `run`（`browser.authState`）、`recon`（`--auth-state`/config）、`do`（读 `login/state.json` 的 `expiresAt`）在启动前若已过期或 24 小时内临期 → stderr 打 `warning: 登录态已过期…` / `登录态将在 24 小时内过期…`（`auth-state-expired` / `auth-state-expiring` 文案，仅 stderr，不改 exit code / results）；无 JWT/无 exp/坏数据静默（不误报）。看到提示就重新 `aatpy login`（或更新 auth-state）；阈值固定 24h，无新 flag/config。
- **截图空白提示**：新生成物/新结果的截图 index 行 additive `url/title/textLength/visibleElements/blank`（`EVIDENCE_VERSION` 1→2；`url` 已脱敏）；只有 `textLength==0 && visibleElements==0` 才 `blank:true` 并加 `warnings:["shot-blank"]`；`report` 的 Markdown 证据行尾加 `· 疑似空白（可能未渲染/登录态过期）`，**不阻断 `report --check`**。判定保守：骨架屏/图片页/只有背景色不会标；evaluate 失败不标；旧 index/旧 results 无新键照常读、不迁移。看到「疑似空白」先看登录态/是否真的白屏，不要只看文件大小。
- **do 定位 / 弹窗 / 回读**：`do click --selector ".x"`、`do click "查询" --nth 2`、`do fill --selector "#acc" "905…"`（`--selector` 与文字/标签互斥；`--nth` 1-based；仅 click/fill，其它动作 `usage.bad-value`；无 selector/nth 时旧路径不变）。`do dialog dismiss --all` 循环排空（单次上限 20，`truncated:true` 提示再执行一次）；没有弹窗是 `ok:true, handled:0` 的 no-op（exit 0），不是失败。`do snapshot` 每节点增 `value/placeholder/id/name/href/role/disabled`（href 写盘前脱敏）；`do fill` 的 `--json` data 增 `actual`/`valueMatched`（不一致 `warnings:["fill-mismatch"]` + stderr warning），**actual 只进 stdout，不进 audit/explore**（仍 `value:"***"`）；默认文本不显示 actual。
- **do click/fill 可操作预检（#187）**：选中目标后先 `scrollIntoViewIfNeeded` → 取 rect 中心 `elementFromPoint`（open shadow root 用 `el.getRootNode()` 取根）；若最上层不是目标/其后代 → 宽限最长约 1.5s（`--timeout` 更小时跟随）后抛 `do click 目标不可操作：{json}`，含 `blockedBy{tag,id,className}`、`visible`、`enabled`、`stable`、`inView`、`matchCount`（不再空等 30s）。`display:none` → `visible:false`；disabled → `enabled:false`。click 预检 visible/enabled/stable/无遮挡；fill 只预检 visible/enabled，**不把遮挡或 stable 判失败**（Playwright fill 不要求 pointer events / stable，遮罩/动画下仍可填）；`--selector`/`--nth` 共用预检；成功路径/文案与 `--timeout` 传参不变。
- **边界**：`--selector` 不做可见优先（需要可加 `:visible`）；`--nth` 对文字只走 exact 族（不回退 substring），越界报错会列精确匹配总数并建议 `--selector`/`do snapshot`；#187 已实现遮挡/不可见快速诊断（预检宽限约 1.5s，仍不必等满 30s）；plan 变量/custom step/凭据 warning 仍是 follow-up（R3-c）；`--timeout` 仍原样传给 click/fill 动作。
- **`runner.options.actionTimeout`（0.10.1 / #215 P1）**：单位是**秒**，不是毫秒——`"actionTimeout": 15` 生成 `use.actionTimeout: 15000`（15s），禁用按钮约 15s 报 `element is not enabled`；写 `15000` 会被当 **15000 秒（约 4.2 小时）**，不要写。**默认不改**：未配置仍不写 `use.actionTimeout`（Playwright 0 继承 test timeout；旧工程输出/行为不变，禁用按钮会等到 Test timeout）。建议新工程在 `.aat/config.json` 配 `{"runner":{"options":{"actionTimeout":15}}}` 后重跑 `aatpy gen`；无新 flag。`steps[].timeout` 仍是一个动作的毫秒级覆盖。

## 同名锚点、输入框值、用例超时、默认安全（v0.9.19 / #189）

- **新工程默认安全档**：`init` / `session new` 不传 `--profile` 也写 `runner.options: {"tracing":"off","workers":1}`（全平台统一）——避开本机 safe-delete 钩子清理 trace 造成的假红。`DEFAULTS`/`config_ts` 缺省不变：老 config（`options:{}` 或无该键）仍输出 `retain-on-failure` 且无 `workers`、不自动改；要回 trace 用 `run --trace retain-on-failure` 显式 opt-in；`--profile batch-smoke` 兼容保留（与默认等价）。`doctor` 不探测 safe-delete。
- **命中 safe-delete 的提示**：`run` 的 failed case error 里含 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` 或 `Tearing down … exceeded` 时，results 顶层 / `--json` data 增 `hints`，render 在「下一步」后打 `提示：…`（固定模板）：把 `.aat/config.json` 的 `runner.options` 设 `"tracing":"off"` + `"workers":1` → `aatpy gen` → `aatpy run`；也可本轮 `aatpy run --trace off --workers 1` 重跑。只收集真正命中的 case；无命中时 data/render/results 逐字节同旧；旧 results 不迁移。
- **同名按钮用序号**：`steps[].nth` / `asserts[].nth`（1-based）——步骤只限 fill/click/select/check/upload/hover 且带 `anchorId`；断言只限 visible/hidden/text/value；`count`/`rowCount` 是整组计数，不接受 nth。车辆定损里 `getByRole('button', {name:'带入', exact:true})` 匹配 5 个时，第 2 个写 `"nth": 2` → 渲染 `.nth(1)`（Node `.nth(1).click()` / `expect(...nth(1)).toBeVisible()`，pytest `.nth(1).click()`）；在动作 options 之前，`anchor.id`/`anchorDigest`/lock 绑定不变（加字段会改 `plan_hash`，需重新 `plan lock`）。

- **同名 locator 有几个？** recon facts 的 anchor 带 additive `matchCount`（#194；dedupe 前同 locator 的候选 anchor 数，1..N）。看到 `matchCount: 5` 就知道要用 `steps[].nth` 取第几个；单个的 anchor 通常为 1。它不进 anchorDigest/lock。
- **input 里的值用 `inputValueContains`**：`contains` 只看 body 文本，input 的 value 不是文本节点 → 看不到。用 `{"type":"inputValueContains","expected":"京AA5599"}`：整页 `input, textarea, select` 的 DOM `.value` 任一 includes（含隐藏/disabled，不按可见性过滤；`select` 取当前 value），区分大小写子串；固定 5000ms 自动等待（Node `expect.poll` / pytest `wait_for_function`）；**无锚点 scope、不接受 `nth`**；失败文案 `inputValueContains 失败：5s 内页面没有任何 input/textarea/select 的 value 包含 "<expected>"`（不回显页面 value）；`contains`/`notContains` 旧语义不变；断言词表 11 → 12。
- **`steps[].force`（#192，仅 click）**：opt-in 的稳定性逃生口。`"force": true` → Node `.click({ force: true })` / 有 timeout 时 `{ timeout: N, force: true }`，pytest `.click(force=True)` / `timeout=N, force=True`。它跳过 Playwright 全部 actionability（可能点到被遮挡元素/误点）——先看 #187 的遮挡诊断，确认目标后再用；不默认开。没有 `steps[].waitStable`：Playwright 没有只跳过 stable 的 API，lint 会拒绝并指引 force。lint 规则 `step.force`（非 bool/非 click 违规）。无字段旧输出逐字节不变。
- **用例自带超时 `cases[].timeoutMs`**：1–3600000 整数毫秒；Node 在 test 函数体 `try` 之前生成 `test.setTimeout(ms);`；优先级 `cases[].timeoutMs` > `run --timeout` > `runner.options.timeout` > Playwright 30s 默认；`steps[].timeout` 动作级、可能先触发。**pytest 栈不支持**：gen 直接报 `content.assert-unsupported`（不再 warning 后忽略；慢步骤用 `steps[].timeout`，或把 `runner.kind` 改成 `playwright-node`）。超时校验/解析的唯一模块是 `aatpy/core/wait.py`（6 入口 → step/case/global 三层 + `env.node-timeout` 子进程硬限）。
- **custom（Node）可用能力 / 边界**：generated spec 已 `import { test, expect, shot }`，`language:"js"` 的 custom 片段在 test 函数体内执行，可用 `require('fs')` 等 Node 内置模块（不是任意 npm 包，不加依赖）、`page.request.get(...)` 接口层断言、`test.setTimeout(ms)`（优先用 `cases[].timeoutMs`）、`page.locator(...).click({ force: true })`（`force:true` 跳过可操作性等待，可能点到被遮挡元素，慎用）、`await shot(page, 'CASE-01', 102, '说明')` 中间截图（99/100/101 是自动截图保留号，102+ 可用）。限制：仅 Node 栈（`language:"js"`）、Python 栈 `language:"python"` 不能照搬 Node API、不保证任意 page API/自定义 fixture、片段错误会让用例失败、不绕过 verify 禁词。
- **深链上下文 `preSteps` / `storage`（#191，Node-only，旧两步 goto 仍可用）**：若直接深链打开弹窗为空，页面可能依赖上一路由写入的 localStorage（`getTransferData`）。声明式写法（示例均为占位符）：

```json
{
  "id": "CASE-06", "title": "直通深链", "priority": "P0", "category": "render",
  "preSteps": [{"action": "goto", "value": "/<业务页>"}],
  "storage": {"localStorage": {"<transferKey>": {"env": "AAT_TRANSFER_DATA"}}},
  "steps": [{"action": "goto", "value": "/<深链目标页>"}],
  "assert": {"type": "visible", "anchorId": "<已 recon 的锚点>"}
}
```

`storage` 值只从环境变量读（`{"env":"VAR"}`，禁止把 secret/token 字面量写进 plan），运行时由 Node 侧从 `process.env` 取、缺失即显式失败；至少含一个 store 键；`origin` 可省（默认取 `baseUrl` 的 origin），用 `urlsplit` 校验/归一（拒 userinfo、校验端口、去默认端口、保 IPv6 方括号），按归一 origin 限定注入（与 `support/auth.ts` 同口径）。**trace 边界（M4）**：为防止解析后的 env 值随 `addInitScript` 参数写入 `trace.zip`，含 `storage` 的 plan 在 gen 强制 `trace: "off"`、`run` 强制 `--trace=off`（含显式 `--trace on`，stderr 有 warning）；无 `storage` 的旧 plan 不变。生成物先 `page.addInitScript` 再 `preSteps` 再正常 `steps`，不插额外 shot；`schemaVersion` 仍 1，字段进 `plan_hash` 需重新 `plan lock`。pytest 栈不支持（gen 报 `content.assert-unsupported`）；不要依赖旧 `init` 字段名，注入语义即 `storage`。

## 验证码：截下来交给模型自己读

**登录表单会自动识别，selector 可省略**：`login` 打开登录页后会认出用户名 / 密码 / 验证码输入框、验证码图片、提交按钮，
把 CSS 选择器写进 `question.json`。只有自动识别不出（或想覆盖）时才给 `--user-selector` 这类 flag。

```bash
# 首次：一般只需账号 + 密码（验证码流程它自己会识别出来），密码走环境变量（推荐）
set AAT_LOGIN_PASSWORD=<密码>
aatpy.cmd login --url <登录页> --session login \
  --user <账号> --password-env AAT_LOGIN_PASSWORD \
  --save auth-state.json

# 自动识别不出时再手给 CSS 选择器（显式 flag 优先于自动识别）：
# aatpy.cmd login --url <登录页> --session login --user <账号> --password-env AAT_LOGIN_PASSWORD \
#   --user-selector "#user" --password-selector "#pwd" \
#   --captcha-selector "#captchaImg" --captcha-input "#captcha" --submit "#loginBtn" \
#   --save auth-state.json
```

1. 它会填账号密码、截验证码到 `.aat/login/captcha.png`，把续跑参数（含识别出的选择器）写进 `.aat/login/question.json`（不含密码/答案），然后以退出码 `4` 停下（`human.captcha-required`）
2. **AI 自己读那张图**（多模态能力，不需要 OCR），读出后回填（同一条 `--session`，**不会重新 open**，所以验证码不会变）：
   `aatpy.cmd login --session login --captcha 1870 --save auth-state.json`
3. 续跑默认参数从 `question.json` 取；若页面清空了账号/密码，再加 `--user <账号> --password-env <VAR>`（或 `--password-stdin`）补填
4. 成功后写 `.aat/login/state.json` 并删除 `question.json`；**日志、状态、`question.json` 里都没有密码与验证码答案**；同时把 `browser.authState`（这次 `--save` 的路径）和空/默认时的 `baseUrl` 写回 `.aat/config.json` —— 之后 `gen` 会生成 `support/auth.ts`、`run`/`recon` 直接带登录态，不用手改配置

**`captcha.png` 是 logo / 页面没有验证码 / 自动识别没把握（0.10.1 / #215 P1）**：不要拿 logo 猜答案，也不要手写脚本。先 `aatpy.cmd do shot loginpage --session login` 读整页截图，找到真实验证码区域后再续跑：

```bash
aatpy.cmd do shot loginpage --session login
aatpy.cmd login --session login --captcha-selector "<真实验证码图的 CSS>" --captcha <答案> --save auth-state.json
```

没有 `_IMAGE_HINT` 关键词时，`login` 只会采用有几何把握的图（离验证码输入框 ≤300px、rect ≥40×20 且面积 ≥800、不在顶部 y<80、长宽比 ≤6，多个候选按距离/面积取最优）；不满足就 `captcha=None`，以 `usage.missing-arg`（exit 2）明确提示 `--captcha-selector`。`--captcha-selector` 显式指定永远优先于自动识别；验证码不是 `<img>`（canvas/背景图等）时也用它指定元素。

**密码来源**（三选一，校验在打开浏览器之前完成）：

| 来源 | 用法 | 说明 |
|---|---|---|
| 环境变量（推荐） | `--password-env AAT_LOGIN_PASSWORD` | 不进 shell 历史与审计 argv；未设置 → `usage.password-env-missing` |
| 管道（推荐） | `echo <密码> \| aatpy login ... --password-stdin` | 只读一行；空/EOF → `usage.password-stdin-empty`；PowerShell：`'<密码>' \| aatpy.cmd login ... --password-stdin` |
| 参数（已弃用） | `--password <密码>` | 保留但 stderr 告警；会进 shell 历史与子进程参数；审计 argv 打码 |

已经登录过、只是想把当前会话的登录态存下来：`aatpy.cmd login --save-only --session login --save auth-state.json`（不导航、不填表、不轮询；会话没开 → `env.browser-not-open`）。

> 之前试过本地 OCR（tesseract / Windows 自带）：对这类扭曲验证码识别率太低，
> Windows OCR 实测直接返回空。多模态模型读图更准，也少一个依赖。
> 读不清时再问用户。

## 截图稳定性（v0.9.5 起）

每一步 `shot()` 截图前会先做一次轻量等待（默认最多 3 秒，**超时照常截图、不打断用例**）：

1. 等 `load`；
2. 再等非主 iframe 的 `load`；
3. 等 DOM 稳定（body 有可见文本、且「文本长度 + 节点数」连续几次不变）—— SPA 首屏 / iframe 页面常在这一步补齐，避免截到白屏。

在项目 `.aat/config.json` 里可调：

| 键 | 默认 | 说明 |
|---|---|---|
| `evidence.shotWaitMs` | `3000` | 等待预算（ms）；0 = 不等待。兼容 0.8.1 的别名 `shotReadyTimeoutMs` |
| `evidence.shotStabilize` | `load+frames` | `off` 不等待 / `load` 只等 load / `load+frames` 再等 iframe 与 DOM 稳定 |
| `evidence.shotFullPage` | `true` | 整页截图；iframe 页整页效果不好时可设 `false` |

`run` 把这三个值透传成 `AAT_SHOT_WAIT_MS` / `AAT_SHOT_STABILIZE` / `AAT_SHOT_FULL_PAGE` 给 Python / Node 两套执行器（行为一致）。
注意：生成物里不能出现 `wait_for_timeout` / `networkidle` / `.catch(`（`verify` 会拦）；改模板后要 `aatpy gen --force` 重新生成。

**本机有 safe-delete 钩子时**（0.9.6 实测）：Playwright 的 trace 清理会被拦 → context 关闭拖到超时（`Tearing down "context" exceeded the test timeout of 30000ms` / `browserContext.close: [safe-delete] ...`，断言其实已经通过）。在 `.aat/config.json` 设：

```json
{ "runner": { "options": { "tracing": "off" } } }
```

Node 执行器会把它写进 `playwright.config.ts` 的 `trace: "off"`；**写在 config 里，`gen`/`pipeline` 不会覆盖**（手改生成物才会被下次 gen 冲掉）。实测：关 trace 后 8 条从 451 s（8 条全红）→ 43 s、8/8 全绿。

新会话更省事：直接 `aatpy session new --name <任务> --profile batch-smoke`（或 `aatpy init --profile batch-smoke`）一次写好 `runner.options.tracing="off"` + `workers=1`（并行关 context 容易撞 safe-delete 的批量阈值，串行执行稳）——等价于手动写 `"runner": {"options": {"tracing": "off", "workers": 1}}`；不自动探测 safe-delete；v0.9.19 起新工程不传 `--profile` 也默认安全档（runner.options 两键见上），旧 config 不改。

**截图时机（v0.9.16 / #176）**：生成的用例（Python / Node 同）按下面的时机截图——`step=1..N` 是每步动作后的「完成」截图；`99` 是**断言前**（全部断言之前，只发一次）；**`101` 是断言后**（v0.9.16 起：全部断言通过后在 `try` 末尾补 `shot(page, caseId, 101, "断言后：全部断言通过")`）——**通过用例的最后一张截图就是它**；`100` 是**失败**（动作或断言抛错时在异常分支先 `shot(page, caseId, 100, "失败")` 再 re-raise，v0.9.9 起；这样 `goto` 抛错也有失败那一刻的页面）。失败用例只有 `99` + `100`、**没有 101**；动作就抛错（还没到 99）时只有 `100`。

- **报告里每张截图都会标时机**：`第 N 步` / `断言前` / **`断言后`**（`summary.md` 是 `断言后 · 断言后：全部断言通过`；HTML 是 `<figcaption>断言后 · 断言后：全部断言通过</figcaption>`）/ `失败`（`第 100 步 · 失败`）。xlsx 证据索引仍是 step 数字 + label（`101` + `断言后：全部断言通过`）；standalone 单文件版同 HTML。**顺序看 `shotIndex` / `index.jsonl`（执行序：99 → 101 或 99 → 100），别按文件名字典序**（`CASE-xx-101-*.png` 按字典序排在 `CASE-xx-99-*.png` 前面）。
- **只看旧版本（≤0.9.15）的报告**：通过用例没有「断言后」截图，最后一张是 `断言前`（99）——不能只凭这张截图判断断言通过后的最终状态（这正是 #176 A 要补的缺口）。
- **旧 run 兼容**：`report --check` 不要求通过用例必须有 101（不新增闸门，旧 run 照常通过）；旧生成物重跑 `aatpy gen` 即得带 101 的新生成物（不用改 plan / 不用重新 `plan lock`；未手改自动覆盖）。每条通过用例多一次 `shot()`（最长约 3 s 的轻量等待预算 + 截图；把 `evidence.shotWaitMs` 设为 0 可关等待——config 里的值优先于同名环境变量 `AAT_SHOT_WAIT_MS`；无新开关）。
- 截图 helper 自身失败会被吞掉（证据是记录不是断言）：可能缺 101，但不影响 `passed`、不新增 problem。

## 断言顺序与「至少 N 行」断言（v0.9.11）

- `assert` 数组**按顺序执行**：等待数据出现的断言（`minRows`、轮询型 `custom`）放**最前**，`notContains「暂无数据」` 这类放后面——否则页面还在加载时会先失败。
- 「表格至少 N 行数据」不再写 custom：`{"type":"minRows","expected":1}` → 生成 `expect(page.locator(MIN_ROWS_SELECTOR).nth(0)).to_be_visible()`（Node 同）；自动等待（默认 expect 超时 5 s）。**v0.9.16 起只数「数据行」**：排除 `.ant-table-placeholder` / `.ant-table-measure-row` / `.el-table__empty-row` / `.v-data-table__empty-wrapper` 及单格 `td[colspan]:only-child` 行；正常多列/单列/`rowspan`/带其它单元格的 `colspan` 行仍计入；`rowCount` 不变（仍数所有 `row`，含表头/占位）。单格 `td[colspan]` 的合法数据行（合计/合并/分组）会被排除（偏保守的 false red），未覆盖的组件空态仍可能被数 → 用 `custom`。
- `plan draft` 现在会从「通过标准」文本抽断言草案：`minRows`（至少 N 条数据行）、`url`（预期URL(hash) 列）、`contains`（功能名 / 引号文案）、`notContains`（错误文案 / 不出现「X」）——仍是 `draft:true`，要人确认；如果整案只用无锚点断言/动作（见上文“无锚点快路径”）可不补锚点，否则仍需 `recon` 补锚点。**v0.9.16 起**：抽到 `minRows` 且原文没提「暂无数据」→ 紧跟 `minRows` 自动补 `notContains "暂无数据"`（原文提到「暂无数据」不补/不重复/不自相矛盾；`至少 0 条` 不抽不补）；空态文案不同就在确认草稿时改/删，**空态算通过的用例别写「至少 N 条数据行」**。`plan lint` 不加新规则/warnings；**`plan fill` 不改**（仍按旧 `expected_to_assert` 重写 `assert`，会把 draft 的 `minRows` / `notContains "暂无数据"` 覆盖掉）——要保留 draft 断言数组，按标准流程手工补 `steps`/锚点，别用 `plan fill` 覆盖。
- `ingest --sheet <名>`：只处理指定 sheet（如 `--sheet 用例`；`--probe --sheet` 同）；说明/备注类 sheet 不再被当用例表（表头须含 `id`/`title` 类列且是短词）。

## 报告：图片预览 / 导出 Excel / 单文件分享（v0.9.12）

- **灯箱预览**：`report --html` 的 report.html 里，点截图缩略图 → 浮层放大；上一张/下一张、`←` `→`、`ESC` / 点遮罩关闭、caption（步骤 + label）；纯内联 JS，离线可用。
- **截图时机 caption（v0.9.16 / #176）**：`99`→「断言前」、`101`→「断言后」、其它（含 `100`）→「第 N 步」+ label；xlsx 证据索引仍 step 数字 + label；`report --check` 不加规则、旧 run 兼容、按 `shotIndex` 顺序渲染。
- **导出 Excel**：`aatpy.cmd report --xlsx` → `test-report/report.xlsx`，5 个 sheet：汇总 / 用例明细 / 失败归因 / 覆盖 / 证据索引；纯标准库生成，不新增依赖；不嵌截图（给相对路径）。
- **单文件可分享 HTML**：`aatpy.cmd report --html --standalone` → `test-report/report-share.html`。
  - 截图 **base64 内嵌** + CSS/JS 内联 → 拷到任何地方 / 发微信 / 邮件，打开就能看图，不依赖 `evidence/` 目录；CLI 会报文件大小（MB）。
  - 也照常写 `report.html`；trace / 事件流 / 原始 results **不内嵌**（要看原件去原 `test-report/`）。
  - 截图是页面内容：**单文件外发前同样要人工审**（同 docs/06 N7）。
- 三个可以一起用：`aatpy.cmd report --html --xlsx --standalone --check`。

## `do click` / `do fill` 的定位规则（v0.9.10）

- **`do click <文字>`**：精确文本+可见 → 精确文本 → 包含文本+可见 → 包含文本 → **空白宽松兜底（#193）**（仅前 4 级全不中后才试）：把文字去空白后逐字用 `\s*` 连接、`^\s*…\s*$` 锚定（含两端空白）成 JS RegExp，`getByText(regex)` 先 visible 再全体 —— 所以 `do click 关闭` 能点到 DOM 文本为 `关 闭` 的按钮；旧成功路径优先、`--nth`/`--selector` 不走这条兜底；不做大小写/同音/模糊匹配（`关 闭中` 不会命中）。**不再盲点第一个**（以前 `getByText().first()` 会点到隐藏菜单项、空等 30 s）。找不到 → 立刻报错并列出候选（`text` / `visible`）。
- **`do fill <placeholder> <值>`**：只按 placeholder 找；可见的命中必须恰好 1 个（多个 → 报错 + 候选清单）；控件是 `readonly` → 明确提示改用 `do click` 点它再选选项。
- **`--selector <css>` / `--nth <n>`（v0.9.18）**：`do click --selector ".toolbar .search"` 直接 `page.locator(css)`（无 nth `.first()`，有 nth `.nth(n-1)`）；`do click "查询" --nth 2` 只走 `getByText(text,{exact:true}).nth(1)`；`do fill --selector "#accidentNo" "905…"` 的 positional 只剩 `<值>`；`do fill "请输入" "值" --nth 2` 用 `getByPlaceholder(label).nth(1)` 仍校验可见/readonly。越界/0 匹配报可读错误并建议 `--selector`/`do snapshot`。
- **`--timeout <秒>`**：click / fill 的动作超时（默认 Playwright 30 s）；探索失败不再干等。
- **`run --workers <n>` / `run --trace <mode>`**：本轮覆盖执行参数（不改 config / 生成物）；写在 `.aat/config.json` 的 `runner.options.workers` / `runner.options.tracing` 则由 `gen` 写进 `playwright.config.ts`。

## 浏览器会话与弹窗：跨命令续用（不用手工 CLI）

`do` / `login` / `recon` 默认共用命名会话 `default`（`--session <名>` 或 `.aat/config.json` 的 `browser.cliSession` 可改）。同一 `--session` 的命令接同一个浏览器；**成功与失败都不隐式关闭**，所以出错后下一步还能继续。

```bash
aatpy.cmd do attach --url https://uat.example.com/#/login --session login   # 未开→打开；已开→不导航、返回当前 URL
aatpy.cmd do dialog dismiss --session login                                 # 关掉 alert/confirm（或 do dialog accept）
aatpy.cmd do snapshot --session login                                       # 看当前页面有什么
aatpy.cmd recon --url https://uat.example.com/order/list --session login   # 复用已登录会话（已开用 goto，保留 sessionStorage）
aatpy.cmd do close --session login                                          # 收尾关闭（幂等）
```

- `recon` 不再隐式关浏览器；`do goto` 已开会话时复用当前页（不重新 open）
- 弹窗显式处理：`do dialog dismiss` → CLI `dialog-dismiss`；`do dialog accept` → `dialog-accept`；失败报 `env.do-failed` 不吞（不隐式 accept）；v0.9.18 起没有弹窗时返回 no-op（`handled:0`，exit 0），`--all` 循环排空（上限 20）
- 每个语义动作都写 `browser.action`、人工节点写 `human.intervention` 到 `.aat/logs/<runId>.jsonl`；`browserSessionId` 同名跨命令一致，`aatpy log list --session login` 可过滤
- 错误路径不会丢会话：下一步照常执行，或 `do attach` 恢复；但**会话不会自动清理**，用完 `do close`

## 需要登录的页面怎么测

**只需人工登录一次**（验证码/扫码只能人做），之后全自动：

```bash
aatpy.cmd login --url http://你的站点/#/login --save auth-state.json
```

它会开一个**可见窗口**；你在里面登录，它检测到登录成功就自动把登录态存成
`auth-state.json`（cookies + localStorage + **sessionStorage**）。

> **为什么特别提 sessionStorage**：Playwright 的 `storageState` 标准格式只有
> cookies 与 localStorage。有些系统的 token 只在 `sessionStorage`（甚至内存）里，
> 用它原生方式保存/恢复就会"登了却仍是登录页"。我们额外 dump 了 sessionStorage，
> 并用 `addInitScript` 在页面脚本之前写回——这是官方推荐做法。

**不用自己找 CLI、不用手动 state-save。**

之后每轮都无头跑，不再需要人：

```bash
aatpy.cmd smoke --pages pages.json      # 或 recon / run
```

登录态过期时会表现为"页面被踢回登录页"——重跑一次 `login` 即可。同一会话内继续探查/操作不需要重新登录：

```bash
aatpy.cmd recon --url <登录后页面> --session login
```

让工具默认用登录态（可选）：

```json
{ "browser": { "authState": "auth-state.json" } }
```

- `recon` 用 `--auth-state auth-state.json` 或 `browser.authState` 时，**CLI 与 pytest 两个驱动都会注入** cookie / localStorage / sessionStorage：CLI 复用/打开命名会话后 `addCookies` + `addInitScript`；pytest 自开自闭（`--session` 仅 CLI 驱动，pytest 下被接受但不参与），用 `new_context(storage_state=cookies+localStorage)` + `add_init_script(sessionStorage)` 后 `goto`。显式 `--auth-state` 优先，失败不回退 `browser.authState`；相对路径按项目根；缺省/`null`/空串/纯空白视为未配置，不自动找默认文件。**文件缺失** → `env.auth-state-missing`（保持既有消息/fix `找不到登录态文件：{target}`，无固定 reason）；**存在但坏/不可读/非法 JSON/结构非法/无可注入** → `env.auth-state-bad`（exit 3，只报路径 + 固定安全原因，不写任何 facts（JSON/PNG））。**注入失败/超时**：CLI 不关闭会话（`addCookies`/`addInitScript` 步骤摘要、`open`/`goto` 清洗后的 URL/错误、超时只报子命令名）；pytest 的 `new_context` 失败给 `env.auth-state-bad` 安全摘要、`add_init_script` 失败给 `env.browser-launch` 安全摘要（均 `原文已隐去`），`launch`/`new_page`/`goto`/`collect`/`shot` 用 auth-state 值 + 完整 URL 凭据清洗（不剥离脚本结构，可能保留静态 JS 关键字或 URL 形态值裸路径片段；无已知值/完整 URL 凭据，见 [`docs/06-ROADMAP.md`](06-ROADMAP.md) N9）。**facts JSON 与 PNG**：成功才写 `.aat/facts/<page>.json` + `<page>.png`；校验/缺失/坏文件/注入/launch/goto/collect/shot 失败不写/不覆盖 `.aat/facts/<page>.json`（校验/启动/注入/goto/collect 失败不产生 PNG）；`shot` 已成功而随后 `close` 失败时 `<page>.png` 可能已写入/覆盖（无 `.json`）；`shot` 自身失败也可能留下部分 PNG（未实测）。已知 cookie/localStorage/sessionStorage 值、文件原文与注入步骤的 state/JS 不进日志、`--json`、stderr、facts（`--no-log` 同样成立）
- `gen` 生成的 `playwright.config.ts`（Node 执行器）会带上 `storageState`，并生成 `support/auth.ts` 用 `addInitScript` 恢复 `sessionStorage`；`run` 直接复用
- `run`/`smoke` 执行期不接实时 CLI 会话：登录态经 `auth-state.json` 交接；准备步骤引用记在 `results.json.setup` 与报告「准备步骤」一节（**最近准备步骤引用**：最近一次成功 `login`（含 `--save-only`）的 `state.json`；不校验本轮 `browser.authState`；不代表本轮实际使用）

> `auth-state.json` 里有登录凭据，**不要提交到版本库**。

**大 auth-state（几十 KB，sessionStorage 多）**：0.9.7 起 `run-code` 的 JS 超过 6000 字符会自动写临时文件、用 `run-code --filename=` 传，不再撑爆 Windows 命令行（此前 72 KB 会 WinError 206 → 误报「找不到 CLI 命令：node」）。还可考虑：登录后 `login` 会把 `browser.authState` 写回 config，若 `recon` 注入太慢/出错，可临时加 `--auth-state` 显式指定或先用同会话 `do goto` / `do snapshot` 探查。

## 启动器选哪个解释器（顺序很重要）

`aatpy.cmd` 按这个顺序挑：

```
aatpy-mode.cmd 里决定的（AATPY_DEPS → AATPY_PY）→ 技能目录内的 .venv → 系统 python
```

**`.venv` 排最后**是有意的：技能装在 `%USERPROFILE%` 下时，里面的 `python.exe`
可能被应用控制拦（exitCode 4551）。装了 `.deps` 的机器若先试 `.venv` 会直接失败。

## 公司机被 Device Guard / 应用控制拦截怎么办

两种拦截，原因不同：

| 报错 | 被拦的是什么 | 怎么办 |
|---|---|---|
| `... .venv\Scripts\python.exe was blocked by your organization's Device Guard policy`（exitCode 4551） | **复制的 python.exe**（用户目录下的解释器） | 安装器会**自动**改用「系统 Python + 本地 `.deps`」，不新建 exe；看到日志里 `[!] 无法运行 .venv 里的 python.exe` 就说明已切换 |
| `doctor` 的 `browser-driver` 报"原生扩展被应用控制策略拦截" | **greenlet 的 `.pyd`**（Playwright Python 必需的原生扩展） | **改走 Node 栈**：新建工程默认就是 `browser.driver=cli` + `runner.kind=playwright-node`（都不需要 greenlet）；老工程把这两项改过去即可。坚持 Python 栈才需要 IT 按白名单放行 greenlet |

Node 栈下 `plan` / `ingest` / `gen` / `verify` / `run` / `report` / `recon` / `do` / `login` 全都能用（浏览器走 `@playwright/cli`，执行走 `@playwright/test`，都不依赖 greenlet）。**重装依赖不会有帮助**——`doctor` 会直接这么说。

## 公司机杀毒拦截 `python.exe` 怎么办

杀软拦的是**「用户目录下运行解释器」**这个行为，不是这个包——包里没有任何 `.exe`。

安装器会自动处理：如果 `.venv\Scripts\python.exe` 起不来，就改用
**公司已装的 Python + 本地 `.deps` 依赖目录**（不新建任何 exe）。看安装日志里这一行：

```
[!] 无法运行 .venv 里的 python.exe（杀软拦截时很常见）
    改用「系统 Python + 本地依赖目录 .deps」，不新建任何 exe。
```

两种模式都被拦时，拿离线包根目录里的 **IT 白名单申请单**找 IT：里面列了要放行的文件与 sha256，
以及"只信任包目录"的最小方案。

## 已知限制（试用期间）

- **还没在 Windows 上实测过**——离线包是按 Windows 打的（默认 Node 栈 + 可选 `install-python.cmd`/13 wheels）；第一次跑可能遇到环境问题，遇到就把窗口截图发回来；T14 手工项见 [`docs/06-ROADMAP.md`](06-ROADMAP.md) R3b
- **浏览器会话默认保持打开、不自动清理**：`do`/`login`/`recon` 成功与失败都不隐式关闭；用完显式 `aatpy.cmd do close --session <名>`
- **密码填表时的本机残余**：`--password-env`/`--password-stdin` 不进 shell 历史与审计，但填表时密码仍会经 CLI 子进程参数传递，本机进程列表可见；`--password` 已弃用并打码
- **`--session` 仅 CLI 驱动**：`browser.driver=pytest` 的 `recon` 自开自闭、不复用 CLI 会话；pytest 下请用 `--auth-state` 或 `browser.authState`（两驱动都注入 cookies/localStorage/sessionStorage，见上）
- **`recon` 的 auth-state 校验/错误码（两驱动共享）**：`--auth-state` 无值/空/纯空白 → `usage.bad-value`（exit 2）；`browser.authState` 非字符串 → `content.config-bad`（exit 1）；文件不存在 → `env.auth-state-missing`（exit 3）；存在但非普通文件/不可读/空或非 UTF-8/非法 JSON/顶层非对象/schema 非法/无可注入条目 → `env.auth-state-bad`（exit 3）；校验失败不写任何 facts（JSON/PNG）、不启动浏览器/CLI；`env.auth-state-missing` 保持既有消息/fix（无固定 reason），`env.auth-state-bad` 的固定安全 reason 不含文件内容。CLI 驱动下坏文件/坏 flag/坏 config 是显式行为变化：坏文件此前未定义——可能落 `internal.unexpected`、裸崩、目录被误判为 `env.auth-state-missing`，或走到 CLI 注入失败；现统一为 `env.auth-state-bad`（缺失仍保持 `env.auth-state-missing`）；`--auth-state` 无值/空 → `usage.bad-value`；`browser.authState` 非字符串 → `content.config-bad`；有效/缺失/注入失败摘要/keep-open/动作顺序保持不变
- **离线 Python 栈（可选；T14 未真机）**：离线包随带 13 个 win_amd64 wheels（`wheels/`）与可选 `install-python.cmd`；默认 Node 栈不需要。推荐先 `install.cmd` 再 `install-python.cmd`（反向也支持）；`install-python.cmd` 离线安装 13 包 → 临时 pytest 项目 `doctor --json` → 整文件重写 `aatpy-mode.cmd`（保留 `AATPY_NODE`）→ 客户端目录存在时刷新 skill 注册；`.venv` 优先、不可用时回退 `.deps`；pip 失败 exit 1 / doctor 失败 exit 3 均不改 mode/注册；`install-python.cmd`/`wheels/` **永不进 skill**。**Windows 真机两序、Python doctor 7 探针、pytest/Chrome/greenlet/Device Guard/IT 白名单/包体积/版本匹配尚未在本机验证（T14 手工项，不宣称 Windows 已验证）**；详见 [`docs/06-ROADMAP.md`](06-ROADMAP.md) R3b。
- **错误文本清洗**：CLI 错误回显 `run-code` JS 或只回显无 scheme 片段（`secret@host`、`token=...`）时，密码/验证码答案/账号、`auth-state` 的 cookie/localStorage/sessionStorage 值、URL 凭据片段在进日志、`--json`、stderr 前都会清洗/隐去；`recon --auth-state` 的 `state-apply`（CLI + pytest）：CLI 的 `addCookies`/`addInitScript` 只给步骤摘要、`open`/`goto` 只留清洗后的 URL/错误、超时只报子命令名；pytest 的 `new_context`/`add_init_script` 只给固定安全摘要（`原文已隐去`），`launch`/`new_page`/`goto`/`collect`/`shot`/`close` 用 auth-state 值 + 完整 URL 凭据清洗（非注入步骤可能保留静态 JS 关键字/URL 形态值裸片段；无已知值/完整 URL 凭据，见 N9）；缺失保持既有消息/fix（无固定 reason）；坏文件只报 `target` + 固定 reason；`do fill` 的值在 argv 日志、explore、错误文本里都打码；`doctor`/`run` 的 `InvalidURL` 片段与 `run` 的 `collectError.stderr`/`cases[].error` 同样清洗
- **URL 凭据在输出里打码（N7-B 原始证据除外；N8 ①/③ residual）**：`--json`、stderr、explore `actions.jsonl`（含 `click.text`/`fill.label`/`press.key` 里的绝对 URL）、facts、`question.json`/`state.json`、`report` 的 summary/HTML、`run` 的 results 错误按 old-main 规则去掉 userinfo、把 `token=` 等凭据 query 参数换成 `***`（fragment/hash 路由 query 同样处理）；path/host/`phone=`/JS 保留；**相对 URL 与嵌套 `next=`/`redirect=` 为 N8 ①/③ accepted residual**（old-main 不自动结构遮罩/不递归）；`--no-log` 下 explore/facts 也按同规则脱敏。**N7-A 已洗**：新 run `shotIndex[].label`、report summary/HTML 标签、归档 `evidence/shots/index.jsonl`（旧 run 再洗；B2 坏行跳过；O3 stale）；**N7-B 例外**：源 `shots/index.jsonl`、旧 `results.json`/旧 `.aat`、`raw/`、`test-results/`、`trace.zip`、PNG、Node 原始 events、页面正文/path/`--name`/`--save`/plan·smoke 输入/生成 `tests/` 标签不自动脱敏
- **默认 page 名 / 文件名不含凭据**：`recon` 不传 `--name` 时 `page` 只取 URL 的 hash 路由 / path 末段（userinfo、query、fragment 内 query 不参与；都没有时取 host[:port]），`do shot` 的 URL 形式名称同理；文件名/路径/audit 不出现凭据
- **边界（页面文本 / 原始证据，N7 已收窄 + N8 ①/③ residual）**：页面正文、`recon --url` path 段、用户显式 plan/smoke 输入/生成 `tests/` 标签属业务/定位数据，保留原文（N7-B）；N7-A 已洗新 run results labels、report summary/HTML labels、归档 `evidence/shots/index.jsonl`（旧 run 再洗；B2 坏行跳过；O3 stale）。N7-B 保留：`raw/`、`test-results/`、`trace.zip`、PNG、源 `shots/index.jsonl`、旧 `results.json`/旧 `.aat`、Node 原始 events；`report` 只再洗复制 events（old-main URL 规则）、summary/HTML、labels/evidence index；不迁移旧 `.aat`；`.aat/` 与 `test-report/` 外发前自审
- **安全扫尾（`docs/06` N8；final fallback：①/③ 降级 accepted residual；②/④/⑤ 保留 accepted residual）**：**① residual（old-main）**：自由文本/相对 URL（`do click '/path?token=...'` 等）不自动结构遮罩（`redact_text` 仅绝对 URL；`do` click/fill/press 仅 `"://"` 提取 `url_secrets`）；**③ residual（old-main）**：嵌套 `next=`/`redirect=` 不递归；嵌套 scheme-less/裸 userinfo、混合编码内层 path、顶层 percent-encoded userinfo、`goto alice:secret@host/...` username 部分保留（O7）；② `<3` 短值不全局替换（`?token=ab` 等完整 URL 敏感参数仍结构遮罩）；④ 旧 logs/runs 不迁移；⑤ `baseUrl` 运行期透传；**R1–R10 old-main 恢复**（fill/结构 known 值/完整 URL 整段、R7/R1–R9）；**不宣称 ①/③ 已修/“任意 URL 形态”/“应洗面 0”**
- **Excel 用例表导入后**，AI 会整理成清单给你确认，这一步没法全自动；未识别列（如「通过标准」「二级菜单（功能名）」）的值会保留在 `cases[].unmappedValues`（业务数据，外发前自审）
- 只管 Web 页面；接口、App、压测不在范围内

## 出问题时发什么

三样，缺一样都很难查：

1. 你在 CodeBuddy 里说的话 + 它的完整回复
2. 项目里 `.aat/logs/` 目录（审计日志）
3. 报告目录 `test-report/`（含截图）

打包发回来就行。

**PowerShell 下退出码看着是 0？** 0.9.6 实测 `& aatpy.cmd ...` 时 `human.captcha-required`（应 4）、`env.cli-missing`（应 3）的进程退出码可能被外壳吞成 0。别信它：看 stderr 第一行 `code:`，或 `--json` 的输出（v0.9.7 起错误 JSON 带 `exitCode` 字段）——错误码 → 退出码的映射见 [`docs/02-CLI-CONTRACT.md`](02-CLI-CONTRACT.md) 错误码表。另：PowerShell 用 `;` 串联多条命令时 `$LASTEXITCODE` 只反映**最后一条** → 逐条执行/逐条读；0.9.6 报告实测 `aatpy.cmd` 自己的 `$LASTEXITCODE` 是可信的（`do attach` 无会话 = 3）。

---

## 附：如果你要自己跑（可选）

给需要脱离 AI 自己操作的人。日常试用**不需要**看这一段。

装完后的目录里：

```bat
aatpy.cmd doctor                          :: 环境自检（按 runner.kind × browser.driver 的探针；exit 3 = 环境不满足）
aatpy.cmd session new --name 订单冒烟      :: 多任务并行时先建会话目录（单任务可跳过）
aatpy.cmd session new --name 订单冒烟 --profile batch-smoke   :: 兼容保留（新工程默认已是安全档：tracing=off + workers=1）
aatpy.cmd init --dir my-e2e               :: 建一个测试工程（注意是 --dir，不是位置参数）
aatpy.cmd init --dir my-e2e --profile batch-smoke             :: init 同样默认安全档；--profile 兼容保留（与上一行二选一）
cd my-e2e
aatpy.cmd login --url https://你的页面/#/login --session login --save auth-state.json  :: 需要登录时先登录（验证码读图后续跑）
aatpy.cmd recon --url https://你的页面 --session login  :: 取锚点事实卡（复用已登录会话）
aatpy.cmd do close --session login         :: 用完显式收尾浏览器会话
aatpy.cmd plan lint                       :: 清单校验（示例清单会有 1 条覆盖类别违规，正常）
aatpy.cmd plan lock                       :: 冻结清单（先要有一条 scope 决策）
aatpy.cmd gen && aatpy.cmd verify          :: 生成 pytest 用例 + 规范检查
aatpy.cmd run --smoke                     :: 只跑打了 @smoke 标签的用例
aatpy.cmd pipeline --check                :: 一条命令：gen → verify → run → 归因 → 报告
```

`pipeline` 里已经包含 `run` 和 `report`；要单独跑某一步再分别用 `run` / `report --html --check`。

退出码：`0` 通过 · `1` 内容不达标 · `2` 用法错 · `3` 环境问题 · `4` 需要人工（`login` 的待验证码 `human.captcha-required` / 登录超时 `human.login-timeout`）。

> 最后核对：v0.10.2 · 2026-12-26 · 对应 aatpy 22 命令 / 1132 测试
