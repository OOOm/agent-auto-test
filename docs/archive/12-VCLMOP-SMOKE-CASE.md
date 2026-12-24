# 12 · 用户案例复盘：vclmop 查询类冒烟（2026-12-16）

> 来源：用户导出的独立会话 `sessions/20261216-110037-vclmop查询冒烟`（zip：`20261216-110037-vclmop查询冒烟.zip`，
> 含 `测试过程复盘.md`、`.aat/`、`test-report/`、生成物与 `.playwright-cli/` 日志）。
> 本文件是复盘与 v0.9.3 处置记录；不改用户会话产物。

## 反馈 issue 索引（2026-12-16）

| issue | 轮次 | 修复版本 |
|---|---|---|
| [#127](https://github.com/OOOm/agent-auto-test/issues/127) | v0.9.2 首轮 vclmop 查询冒烟（8 个工具缺陷） | v0.9.3（PR #115） |
| [#128](https://github.com/OOOm/agent-auto-test/issues/128) | v0.9.3 复测：卡点/慢点/bug + 从 skill 掉出去 | v0.9.4–v0.9.5（PR #117 / #119） |
| [#129](https://github.com/OOOm/agent-auto-test/issues/129) | 另一用户 0.8.1 变更说明评估（截图稳定等待） | v0.9.6（PR #121） |
| [#130](https://github.com/OOOm/agent-auto-test/issues/130) | v0.9.6 复测（一）：大 auth-state / runId / 退出码 / safe-delete trace | v0.9.7（PR #123） |
| [#131](https://github.com/OOOm/agent-auto-test/issues/131) | v0.9.6 复测（二）：锚点模糊定位 strict mode | v0.9.8（PR #125） |

## 任务与结果

| 项 | 内容 |
|---|---|
| 目标 | 在测试环境 `http://test-vclmop-www.dev.veh` 用账号 `010400` 重跑 Excel 中 8 条查询类冒烟 |
| 边界 | 独立会话、后台 headless、只读不写业务数据；不测其余 80 条菜单 / 写入类 / 验证点 sheet / 数据正确性 / 分页 |
| 结果 | 8 条全红（0 通过 / 8 失败），两轮全量耗时约 **6.6 min / 6.3 min** |
| 真因 | 不是页面功能失败：执行器的新浏览器上下文**没有登录态**（落在 `#/login`）；随后 `triage` / `pipeline` / `triage --apply` 又因 `AttributeError` 崩，归因只能手工构造 `.aat/triage.json` 才能过报告闸门 |

## 一、问题清单（现象 → 根因 → v0.9.3 处置）

| # | 现象（证据） | 根因 | v0.9.3 处置 |
|---|---|---|---|
| 1 | `aatpy pipeline --check`、`aatpy triage`、`aatpy triage --apply` 都报 `internal.unexpected: AttributeError: 'str' object has no attribute 'get'`（日志 run `20261216-110838-371f` / `112400-62d3` / `112643-68fb`） | Node 执行器把 `cases[].error` 写成**裸字符串**（还带 ANSI 颜色码），`docs/03` 的契约是 `{message, stackFirstLine, signature}`；`triage_run()` 按 dict 调 `err.get()` → `str.get` 崩。**ANSI 是独立缺陷**：15 条 `toHaveURL/toContainText` error 带 `\x1b[22m` 色码，不洗掉时断言规则一条都命中不了 | `node_runner._cases_from_report` 归一为 dict（去 ANSI、`signature` 数字归一）；`triage_run` 兼容旧结果的字符串 error；`classify` 先 strip ANSI。旧 `.aat/runs/*/results.json` 不重跑也能 triage |
| 2 | `.aat/decisions/*` 里 `scope`/`triage` 记录的 payload 是**嵌套的** `payload.payload`；8 条 triage 决策落盘后 `apply` 仍“未定性”；第一次 8 条决策因 PowerShell 写出的 UTF-8 **BOM** 全部 `usage.bad-json` | `decide --file` 用 `utf-8` 读文件（BOM 直接抛）；输入文件照 decision 记录形状写了 `{payload:{...}, rationale, evidence}`，被整个当 payload 本体 → 落盘的 payload 没有 `caseId`/`class` | 读文件改 `utf-8-sig`；`decide` 自动解包 decision 记录形状（payload + rationale + evidence）；`apply_decisions` 兼容历史嵌套记录；triage 决策缺 `caseId` 或 `class∉{A,B,C,未定性}` → `usage.bad-decision`，不再静默写废决策 |
| 3 | `aatpy do snapshot` 报 `env.do-failed: 动作失败：### Error / SyntaxError: Unexpected token ')'`，只能改用 `do shot` + `recon` | `do.py` 里 snapshot 的 run-code JS **多了一个右括号**（12 个 `(` / 13 个 `)`） | 修正括号并抽成模块常量 `_SNAPSHOT_JS`；回归测试用 Node 做 JS 语法解析（无 node 时 skip） |
| 4 | `login` 保存的 `auth-state.json` 里 `cookies=[]`、`localStorage=userInfo,vmp_version`、**`sessionStorage` 永远为空**（源码注释声称会补抓）；`run` 的 8 条全落在 `#/login`；`recon --auth-state` 新会话也进不了登录态 | `CliDriver.save_state()` 的 sessionStorage dump 是 run-code 的 JS：它跑在 **CLI 的 Node vm 上下文**里（只暴露 `page`），直接引用 `location`/`sessionStorage` → `ReferenceError` 被 `try/catch` 吞掉 → 返回 `{}` → `extra.get("session")` 空 → 静默不合并 | dump 改到 `page.evaluate(() => ...)` 的**页面上下文**里读 origin + sessionStorage，再合并回 auth-state.json。已用真 `@playwright/cli` 0.1.26 + Chrome 本地复现：旧 JS 返回 `"{}"`，新 JS 返回 `{origin, session:[…]}` |
| 5 | `recon --url … --auth-state auth-state.json --session check1/freshcheck` 报 `env.cli-failed: auth-state 注入失败（addInitScript 步骤）：CLI 报错，原文已隐去…`；已登录会话（`--session login`）同样注入却成功 | **未定位**：CLI 原始报错按 R4 安全口径被隐去；本地真 CLI 复现同一段 addInitScript JS 可以成功，说明是当时环境相关的瞬时/CLI 内部失败（机制上 CLI 的 run-code 会对 daemon 进程级 unhandledRejection 敏感，但无实据证明本次就是它） | 未改（没有证据不乱改；重试只算防御，没证实前不写成已修）。修复 #4 后 auth-state 会带上 sessionStorage，建议真机复跑时再观察 |
| 6 | 首轮 `report --check` 拒：`有失败用例没有截图：CASE-01（必须给证据）`；但 CASE-01 有 `test-results/…/trace.zip`（15 KB）。报告「证据」表的 trace 列对 Node 轮次也全是 `—` | ① `node_runner` 只挂 `shots`，从不把 `test-results/**/trace.zip` 挂回 `cases[].artifacts.trace`（pytest 路径有 `collect_traces`，Node 路径没有）；② `report --check` 的失败用例证据闸门**只认截图**，与 skill 口径「证据 = 截图 / 事件流 / trace」不一致 | Node 路径也 `collect_traces` 并按项目根相对路径挂 `artifacts.trace`；闸门改为「截图或 trace 至少要有一样」（`evidence.enabled=false` 仍拒）。报告 trace 列从此有链接 |
| 7 | `recon` 探 `pendingCase` 得到 0 锚点，写了一张 `stats={nodes:0,anchors:0}` 的事实卡；但 2.4 秒后截的图里整页已渲染（菜单/表单都在） | CLI 路径 `navigate` 后**立即** `run_code(COLLECT_JS)`，SPA 路由刚跳转时 DOM 还没渲染完 → 静默落 0 锚点卡 | collect 结果为空时短轮询重试（最多 3 次 × 1 s）；仍为空就认 0（不编锚点）。fake CLI 加 `nodes_sequence` 模拟慢首屏并加回归测试 |
| 8 | 案例里 39 条 `execute_command` 的 `exitCode` **全是 0**，但 audit 记录有 exit 1/2/3/4（如 `plan lint` 1、`auth-state-missing` 3、验证码 4、`triage` 1） | Windows `aatpy.cmd` 模板在 `if (...)` 括号块里写 `exit /b %errorlevel%`：块内的 `%errorlevel%` 在**解析期**就展开（恒为 0），把 aatpy 的退出码吞了 → SKILL 的「exit 3 / exit 4 停下问人」在 Windows 失效 | `LAUNCHER_CMD`（`install.py`）与离线包 `AATPY_CMD`（`build-offline-bundle.py`）两块模板都改成**块内 `goto <label>`、块外 `exit /b %errorlevel%`**；加防回退测试（`%errorlevel%` 不得再出现在缩进块里）。**真机复核待做**（本轮无 Windows 环境） |

## 二、为什么 8 条全红（证据链）

- 两轮 `.aat/runs/*/results.json`：8 条 `failed`，7 条 URL 收到 `http://test-vclmop-www.dev.veh/#/login`，CASE-05 到达 `#/handWork` 但正文无“手工立案”；`test-results/*/error-context.md` 的页面快照是登录页；CASE-05 的 trace 末帧也是 Login（并入登录态失败，不是独立渲染 bug）。
- 生成物 `support/auth.ts` 里的 `context.addInitScript` **执行了**（trace `test.trace` 有 “Add init script”），注入参数里有完整的 `localStorage.userInfo`（含 accessToken），但同页 console 仍是 `OriToken: undefined` 并挂载 `<Login>`；已登录 CLI 会话的 console 是 `OriToken: Bearer eyJ…`（`.playwright-cli/console-…03-08-21-784Z.log:1`）。→ 缺的不是 localStorage，而是**会话态**（最可能 sessionStorage）。
- 同一个 CLI 会话里连续 `goto`（`--session login`）能保持登录；换一个新 context（Node 执行器）或新 CLI 会话就回到登录页 —— 与「sessionStorage 没有被保存」一致（Playwright storageState 只带 cookies + localStorage）。但案例里没有 sessionStorage 的转储，**严格说这是高置信推断，需真机复跑确认**。
- 因此修复 #4 是「登录态交接」的关键修复；**仍需在能访问 `test-vclmop-www.dev.veh` 的机器上真机复跑 8 条**确认（本机网络不通，不能虚构已验证）。

## 三、观察到但本轮不改的点

- **每个失败用例约 36–42 s**：其中 teardown 约 27 s（`Tearing down "context" exceeded the test timeout of 30000ms`），两轮合计浪费约 13 min。本地用同 config + `support/auth.ts` 的 context override + trace retain-on-failure 跑 1 条失败只 8.5 s，不重现 → 偏站点/环境层，`aatpy` 侧没有可直接改的代码点；建议另立需求：`run` 开跑前做登录态预检（落到登录页就 fail fast）。
- **`report --check` 在 `triage --apply` 崩后拒绝出报告**：设计内（没有归因不给过），修好 #1/#2 后无需手工补 `.aat/triage.json`。
- **`decide` 的输入格式误解**：文档已补“输入就是 payload 本体；也接受 decision 记录形状的包装”两说（见 [`docs/02-CLI-CONTRACT.md`](../02-CLI-CONTRACT.md)）。

## 四、待办（另一用户 v0.8.0 反馈，本轮只记录、不修）

> 来源：另一用户用 **v0.8.0** 做冒烟后的反馈（聊天截图 + Excel 例子）。
> 他提到「报告里有些截图的时机不对，基本都是空白」，并说自己本地改了一版 0.8.1（他自述改了什么：
> 两个证据模板 `shot()` 截图前等 load + iframe ready、3 秒超时兜底；`config` 加 `evidence` 段；
> `run`/`node_runner` 透传 `AAT_SHOT_*`；同步文档等）。**那是他本地自己的修复，与本仓库 main 无关**，
> 不当作本仓库已修，也不作为必须照搬的方案；他发来的 zip / 发版说明 / 复测报告也是他本地产物。
> 本仓库 main 这边只记「另一用户看到了截图时机不对」这个反馈：v0.9.2 的 `shot()` 无任何等待
> （`grep AAT_SHOT|iframe|networkidle aatpy` 只有 `AAT_SHOTS_DIR`），本案例 CASE-05「断言前」截图同样空白。
> **本轮不修。**

- **T1 截图时机偏早 / 空白**：报告里部分截图为空白（另一用户 v0.8.0 反馈 + 本案例 CASE-05 同症状）。
  待办（方案未定，等排期）：`shot()` 截图前等待页面就绪（等什么、等多久我们自己定；总预算可配、超时兜底不打断用例）。
- **T2 失败截图盲区**：`goto` 抛错时 `shot()` 还没执行 → 失败用例无截图（修 #6 后已有 trace 可当证据，
  但仍值得在失败路径兜底截图，或给闸门补事件流证据）。
- **T3 Excel 冒烟话术**（非工具 bug，写给用例作者）：另一用户的示例把「步骤」写成 1) 登录；2) 点一级菜单「车险」；
  3) 点二级菜单「报价单查询」；4) 查看列表首屏；「预期」写成可观察判据（如“页面出现「查询」按钮与报价单列表表头
  （报价单号/投保人/保费/状态…），且列表有数据（或明确允许为空但表头存在）”）；并写明条件分支/豁免
  （“如果没有可『继续支付』的数据忽略，没数据不代表错误”）。可作为写 plan / Excel 用例的参考。

## 六、0.9.3 复测反馈（2026-12-16 第二轮 vclmop 查询冒烟）

> 来源：用户发来的 `测试过程-卡点慢点Bug总结.md`（会话 `20261216-131840-vclmop查询冒烟`，run-id `20261216-132634-2615`，aatpy 0.9.3）。
> 结论：8 条导航/断言都执行完成、**无断言失败**，但全部记为失败（0/8）——原因是本机 safe-delete 钩子让 context teardown 超时（环境问题），已按 C 类归因、闸门通过。

| # | 反馈 | 处置 |
|---|---|---|
| 1 | 卡点：`session new` 建出的 config `baseUrl` 是模板默认 `127.0.0.1:4173`，要手改 | **v0.9.5**：`session new` / `init` 支持 `--base-url <url>`（直接写好 config） |
| 2 | 卡点：login 要 CSS 选择器，`recon`/`do snapshot` 只给 role，验证码图不在快照里 | **v0.9.4 已修**（login 自动识别登录表单，5 个 selector 可省略）；**v0.9.5** 给 recon 锚点加 `css` 建议字段 |
| 3 | 卡点：login 成功后要手改 config 加 `browser.authState`（否则 gen 不生成 `support/auth.ts`） | **v0.9.5**：登录成功自动把 `browser.authState`（+ 空/演示默认时的 `baseUrl`）写回 `.aat/config.json` |
| 4 | 慢点/Bug：8 条每条 30–110 s；error 是 `Tearing down "context" exceeded the test timeout of 30000ms` / `[safe-delete] … ETIMEDOUT`；断言已过 | 定性本机环境（IDE safe-delete 钩子拦 context 关闭）。**v0.9.5**：`triage` 新增规则 `teardown-timeout` → C 候选（0.8）——不用再人工硬判；根因仍在本机环境（关钩子/换环境） |
| 5 | Bug：CASE-01「断言前」截图白屏（SPA 渲染时序，断言阶段才等到「派工人员」） | **v0.9.5**：`shot()` 截图前等页面就绪（load → iframe → DOM 稳定；预算 `evidence.shotWaitMs` 默认 3000 ms，`AAT_SHOT_WAIT_MS` 透传；超时兜底不打断用例） |
| 6 | Bug：报告头 `环境：- · chrome · playwright-node · Python -`（环境缺、执行器与 Python 标识矛盾） | **v0.9.5**：Node fingerprint 补 `os` + `baseUrl`；`report` 用 `env_summary()`：`baseUrl · os · browser · runner [· Python x]`，无 Python 信息时不写 `Python -`（Markdown/HTML 同源） |
| 7 | 从 skill 掉出去：失败诊断直接读 `results.json`，`log show` 只有审计事件 | **v0.9.5**：`log show <run-id>` 附带 `results`（summary + `cases[].error` + `collectError`）并渲染「运行结果」，每条 error 直接可见 |
| 8 | 从 skill 掉出去：改 config 无命令可替 | 见 #1、#3（`--base-url` + 登录后自动写回 authState/baseUrl） |
| 9 | 从 skill 掉出去：`chrome-devtools` 的 `new_page` 10 s 超时、`list_pages` 列出用户其它标签 | 外部工具行为；**v0.9.4 起登录不再需要它**（自动识别）；SKILL 已写「不许用 chrome-devtools 等外部浏览器 MCP」 |
| 10 | 从 skill 掉出去：`plan lock` 没停下来要人签字（按预授权）；PowerShell `Set-Content` 被本机编码策略拦 | 流程判断 / 本机限制，非工具缺陷（按技能：`plan` 唯一必须人确认；批量决策可用文件写入工具逐个写再 `decide`） |

**未验证**：0.9.5 的 `shot()` 等待、`log show` 扩充、config 自动写回均只做离线测试，未在真实站点复跑。

## 七、另一用户 0.8.1 变更说明评估（2026-12-16）

> 来源：`agent-auto-test-0.8.1-变更说明.md`（另一用户基于 0.8.0 的本地修复：截图前稳定等待）。
> 结论：方向与我们的 0.9.5 一致（截图前等待）；有 3 点值得采纳，已进 v0.9.6；其余不照搬。

**已采纳（v0.9.6）**
- `evidence.shotFullPage`（默认 true → `AAT_SHOT_FULL_PAGE`）：iframe 页面整页截图效果不好时可关。
- `evidence.shotStabilize`：`off` / `load` / `load+frames`（默认）→ `AAT_SHOT_STABILIZE`；我们 0.9.5 的默认等待（load → iframe → DOM 稳定）作为 `load+frames` 实现。
- `shotReadyTimeoutMs` 作为 `evidence.shotWaitMs` 的别名（兼容他们配置里的键名）。

**可作旁证（不改代码）**
- 他们在 iframe 网格页面实测：25 条用例的 24 张白屏截图 → 0 张白屏（平均 7.9 KB → 85 KB），CASE-01 由 A 类失败转为通过，耗时 +14% → 印证「截图前等待」方向有效（我们 0.9.5 的实现覆盖 load + iframe + DOM 稳定，比它多一步）。

**不照搬 / 已不需要**
- `verify` 禁用词（`networkidle` / `.catch(` / `wait_for_timeout`）与「两套执行器一起改、改完 `gen --force`」——我们一致（0.9.5 就踩过 `networkidle` 被 verify 拦）。
- 他们「已知问题：report 用 `shutil.rmtree` 清 evidence 会被 safe-delete 拦」——我们的 main 已是「不批量删除、直接覆盖本轮文件」（旧文件留在原地），不复现。
- 他们的 `_shot_env` 各自写一份 → 我们合成一个 `config.shot_env()` 两套执行器共用；其 iframe 检查读 `contentDocument.readyState`（跨域 iframe 会 catch 跳过）→ 我们走 Playwright `page.frames` 的 `wait_for_load_state("load")`（跨域也适用）。
- IT 白名单哈希 / 版本号 / 0.8.1 发布包：属他们分支事务，与我们无关。

## 八、0.9.6 复测反馈（2026-12-16 第三轮 vclmop 查询冒烟）

> 来源：用户 14:51 发来的「工具 bug（可复现，建议报维护者）」「环境/外部冲突」「慢点」「流程性卡点」「下次避坑建议」截图（aatpy 0.9.6 离线包）。
> **关键发现**：把生成 `playwright.config.ts` 的 `trace: 'retain-on-failure'` 改成 `'off'` → 直接 `aatpy run` → **8/8 全绿、43 秒**（关 trace 前 451 秒、8 条全红）。红的原因是 safe-delete 守卫在 context 关闭时清 trace 临时文件被拦（`Tearing down "context" exceeded the test timeout of 30000ms` / `[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED] count:500 threshold:500`）——断言其实都过了。

| # | 反馈 | 处置（v0.9.7） |
|---|---|---|
| 1 | 72 KB auth-state 注入：整段 JS 拼进 argv → WinError 206 → 误报 `env.cli-missing: 找不到 CLI 命令：node`，recon 不可用 | `run-code` 的 JS > 6000 字符自动写临时文件 + `--filename=`；WinError 206 单独映射 `env.cli-too-long`（不再冒充缺 node） |
| 2 | `log show <runId>` 报 `content.run-not-found`：results.json 的 runId 与日志文件名不一致 | `run` 的 runId 直接用本次命令的审计 runId（无 logger 才自生成）→ 同名日志存在；`--run <显式 id>` 仍以显式为准 |
| 3 | PowerShell 下 `aatpy.cmd` 退出码被吞成 0 | `--json` 错误输出新增 `exitCode`；文档写明看 stderr `code:` / JSON `error.code`+`exitCode`，别信 PowerShell exitCode |
| 4 | 手改 `playwright.config.ts` 的 `trace: 'off'` 会被 gen 覆盖 | `runner.options.tracing` 对 Node 也生效（gen 写 `use.trace`）；设 `"off"` 后 `pipeline` 也不会覆盖；triage 的 `teardown-timeout` 提示里也写了这个开关 |
| 5 | 「大 auth-state 两难：没有工具级开关只给 run 不给 recon 用」 | 修 #1 后 recon 注入大 state 也能走（JS 走文件）；文档另给 recon 的替代（同会话 `do goto`/`do snapshot`） |
| 6 | 慢点：首轮 451 s（teardown 超时）；关 trace 后 43 s | #4 之后设 `runner.options.tracing: "off"` 即可；每个浏览器动作起一个 node 进程属 CLI 架构（建议批处理合并，用户已做） |
| 7 | `plan draft` 后 coverage 要手工补 | 设计使然（`plan lint` 要求五类覆盖或写 `notCovered`），不改 |
| 8 | `triage` 把 teardown 红列为「8 条待定性」 | 0.9.5 已有 `teardown-timeout` 规则 → C 候选（0.8）；仍需人工 `decide`（设计） |

**未验证**：v0.9.7 的改动都只有离线测试（大 state 走 `--filename`、runId 对齐、`runner.options.tracing`、`exitCode` JSON），未在真实 Windows/测试环境复跑。

## 九、0.9.6 复测反馈（二）：锚点模糊定位（2026-12-16 15:09 轮）

> 来源：用户发来的 0.9.6 另一轮总结（会话 `sessions/20261216-145329-20261216-145321-vclmop-query-smoke-8`，run2 `20261216-150901-dac1`）。
> 业务结论：8 条 URL hash、功能名、错误文案断言无报错、页面正常，**未发现页面业务 bug**。卡点仍是 safe-delete（trace 清理）+ 大 auth-state（0.9.7 已修）。

**新 bug：锚点定位缺陷**（v0.9.10 改为默认 exact，见 §十一）—— recon 把折叠头按钮「查询派工人员信息」与真正的「查询」按钮都收成 `getByRole('button', { name: '查询' })` 这类**子串匹配**；运行时 strict mode 命中 2 个元素（`getByRole` 的 name 默认是子串匹配，不是全等）。该轮用 `exact: true` 的 custom 点击绕过。

- **v0.9.8**：`anchors.disambiguate_exact()`（`recon` 里 dedupe 之后调用）—— 当某锚点 `name` 是另一个锚点 `name` 的子串时，给短的那个加 `exact: true`（`locator` 变 `getByRole('button', { name: '查询', exact: true })`，锚点多一个 `exact: true` 字段）。无冲突的锚点保持原样。
  - Node `gen`：`anchor["locator"]` 原样 → 带 `exact: true`；Python `gen`：`anchor_expr()` 用 `anchor.exact` → `page.get_by_role("button", name="查询", exact=True)`；`js_locator_to_py` 早已支持 exact 语法。
  - 残留：两个**同名**锚点（name 完全一样）dedupe 后仍会 strict 命中多个，`exact` 救不了（要手工加限定/换锚点）；已写进 docs/03。
- 本轮其它反馈均已在 v0.9.7 处理：大 auth-state 注入 → `run-code` 超 6000 字符走 `--filename`；`env.cli-missing` 误报 → `env.cli-too-long`；safe-delete 拦 trace 清理 → `runner.options.tracing: "off"`（写在 config 里，gen/pipeline 不覆盖）；慢点「每动作起 node 进程」是 CLI 架构、「登录两段式」是设计。
- 该轮「trace 每轮约 3400 个资源文件（js/css/jpeg），写入与清理成本高」——`tracing: "off"` 后不再产生这些文件。

**未验证**：v0.9.8 的 exact 消歧只有离线单测（`disambiguate_exact` / `anchor_expr` / Node 生成物），未在真实页面复跑。

## 十、v0.9.9 收口（Mission ATO-2026-012）：遗留项 + 下一轮真机验收清单

> 来源：Mission `ATO-2026-012`（issue #133，2026-12-16 16:20 经 Human Owner「确认」批准；draft 见 `missions/ATO-2026-012/`）。今天五轮反馈（#127–#131）已修；本 Mission 只做**遗留项**。

| 项 | 结论（v0.9.9） |
|---|---|
| T2 失败路径兜底截图 | **已做**：生成的 Python / Node 用例把主体包进 try/except（Node try/catch）；动作/断言抛错时先 `shot(page, caseId, 100, "失败")` 再 re-raise。`step=100` = 「失败」。之前 `goto` 一抛错，后面的 shot 还没执行 → 失败没截图 |
| T3 Excel 冒烟话术 | **已写**：`docs/archive/07-INPUTS.md`「冒烟用例怎么写（Excel 话术）」（步骤 / 预期 / 空态 / 路径 / 边界 + 照抄示例） |
| T4 同名锚点 strict 残留 | **不改**（结论）：0.9.8 的 exact 只解「name 是别的锚点 name 子串」（v0.9.10 起默认 exact，见 §十一）；name 完全相同的两个元素，`dedupe` 只留第一个、`exact` 救不了。自动 `.first()`/`.nth()` 是替用户猜元素（技能硬规则：同名/近似不许自己挑一个）→ 手工换锚点 / 加限定。测试钉住行为 |
| T5 `recon --auth-state` 注入未定位 | **维持未定位**：R4 安全口径把 CLI 原文隐去（可能回显含 auth-state 的 JS）、本机连不上测试环境 → 无证据，不编造修复 |

### 下一轮真机复测验收清单（0.9.4–0.9.9 修复逐项勾）

复测前：safe-delete 机器在 `.aat/config.json` 设 `"runner": {"options": {"tracing": "off"}}`，用 0.9.9 包。

- [ ] `aatpy version` = 0.9.9；`doctor` 通过
- [ ] login：`--user` + `--password-env`（不带 selector）→ 自动识别 → exit 4 读图 → 同会话续跑成功（0.9.4）
- [ ] `session new --base-url <测试环境>` → `.aat/config.json` 的 baseUrl 正确（0.9.5）
- [ ] login 成功后 config 自动有 `browser.authState`（0.9.5）
- [ ] 大 auth-state（>30 KB）下 `recon` 不报 `env.cli-missing`（0.9.7）；锚点带 `css` 字段（0.9.5）
- [ ] 「查询」锚点 locator 带 `exact: true`（当页面有「查询派工人员信息」时）（0.9.8）
- [ ] `pipeline` 一轮：`run` 全绿、`report --check` 通过；无 30 s teardown 超时（tracing off，0.9.7）
- [ ] 故意造一个失败用例：报告里有 `CASE-xx-100-*.png`「失败」截图（0.9.9）
- [ ] `log show <runId>` 不再 `content.run-not-found`；能看到事件 + `results` + `cases[].error`（0.9.5 + 0.9.7）
- [ ] `--json` 错误输出带 `exitCode`（0.9.7）；PowerShell 退出码不对时以它为准
- [ ] 断言前截图非白屏（load → iframe → DOM 稳定，0.9.5 / 0.9.6）
- [ ] 报告头 `环境：<baseUrl> · <os> · chrome · playwright-node`，无 `Python -`（0.9.5）
- [ ] teardown 红时 triage 有 `teardown-timeout` C 候选（0.9.5）；`decide --kind triage` 后 `report --check` 过

> 未做 / 不在本轮：teardown 慢的根因在本机 safe-delete（环境，不是 aatpy）；`new_page` / `list_pages` 是 chrome-devtools MCP 行为；`plan lock` 前显式人确认属技能流程。

## 十一、0.9.6 辅助人管理查询冒烟（13 条）反馈（2026-12-16 · Mission ATO-2026-013）

> 来源：`skill优化反馈报告.md`（基准 aatpy 0.9.6，辅助人管理查询冒烟 13 条；证据索引见其 §5）。Mission `ATO-2026-013`（issue #136，2026-12-16「批准」）。
> **0.9.7–0.9.9 已修（本轮不重做）**：1.2 大 auth-state → `env.cli-missing`（0.9.7）；1.3 `log show <runId>` not-found（0.9.7）；1.1 的 `runner.options.tracing` + teardown C 候选（0.9.7 / 0.9.5）；2.1 的「锚点间 name 子串」exact（0.9.8）。

| 项 | 处置（v0.9.10） |
|---|---|
| **2.1 余项** | `to_anchor` 对 `role + name` **默认 `exact: true`**（name 空白归一；>40 字截断时不加）→ 隐藏/未入锚点同名（「诉讼查询」）也挡住；0.9.8 的 `disambiguate_exact` 移除（其「只比锚点 name」的检测看不到隐藏元素） |
| **2.2** | `do click <文字>`：精确+可见 → 精确 → 可见 → 任一；找不到 → 立即报错 + 候选清单（不再 `getByText().first()` 点隐藏节点、空等 30 s） |
| **2.3** | `do fill`：可见/数量校验 + 候选清单；`readonly` 明确提示（`readonly 控件不能 fill`） |
| **2.4** | `plan lint` `smoke.too-many` 的 fix 给出 `.aat/config.json` 的 `guards.maxP0` 改法（`≥N`） |
| **2.5** | `ingest` 的 `expected` 同义词加「通过标准」「验收标准」「通过条件」；「预期URL(hash)」不再抢 expected |
| **1.1 余项** | Node `runner.options.workers` 生效（gen 写 `workers: N`）；`run --workers <n>` / `run --trace <mode>` 参数（只影响本轮，不改 config / 生成物） |
| **P2** | `do --timeout <秒>`（click/fill 的动作超时 + 子进程超时）；`status` 全部完成后不再提示 report（改「全部步骤已完成：看 report.html」）；docs 补 PowerShell `$LASTEXITCODE` 一句（`;` 串联只反映最后一条） |

> 未做：`recon` 批量 URL、登录态跳过注入（0.9.7 之后不需要）、已修项。**0.9.10 候选未发版**。
> 这一轮之后 `exact` 不再是「锚点间子串冲突才加」（§九 的 0.9.8 行为），而是默认 exact（§十一）。

## 五、v0.9.3 验证范围

- 新增回归测试覆盖：Node error 形状/ANSI、旧字符串 error triage、`triage --apply` 兼容嵌套 payload、
  `decide` 的 BOM/包装/校验、`do snapshot` JS 语法、`save_state` 的 sessionStorage 页面上下文读取、
  Node trace 挂回 + 闸门接受 trace、recon 0 锚点重试、Windows 启动器退出码模板。
- 本地用真 `@playwright/cli` 0.1.26 + Chrome（系统 Chrome）复现并验证了 #3、#4 的真实 CLI 行为；#8 仅静态/模板验证（无 Windows 机器）。
- **没有**在用户的测试环境真机复跑；**没有**验证修复后 8 条是否变绿 —— 这需要用户侧网络。

> 最后核对：v0.9.19 · 2026-12-23 · 对应 aatpy 22 命令 / 1126 测试
