# 13 · 测试人员安装与使用指南

> **给业务测试 / QA 看的一份手册**。不需要懂代码：你告诉 AI 要测什么，它调工具跑完，把报告交给你。
>
> 适用版本：**v0.9.15**（候选；最新已发布 v0.9.13 除 `--profile batch-smoke`、测试资源新鲜度提示外同样适用）。
> 读完你会：装好离线包 → 用一份 Excel 跑出一份可交付的测试报告 → 看懂报告、做两个必做的判断。
> 更细的 AI 操作手册见 [09-USAGE.md](09-USAGE.md)；命令全集见 [02-CLI-CONTRACT.md](02-CLI-CONTRACT.md)；输入表怎么写见 [07-INPUTS.md](07-INPUTS.md)。

## 0. 它能帮你做什么

把「人工点网页做验收」变成「跑一遍、留证据、出报告」：

- **你给**：Excel/Word 用例 + 测试环境地址 + 账号 + 验收标准
- **AI 做**：导入 → 登录 → 探查页面 → 写计划 → 生成用例 → 执行 → 归因 → 出报告
- **你还要做**：过登录验证码/人机验证、确认范围与计划、看报告做定性

适合：上线前的 Web 功能冒烟/回归（登录、查询、列表、表单、流程）。
不适合：接口测试、App 自动化、性能压测。

## 1. 安装前准备

| 项 | 要求 |
|---|---|
| 电脑 | Windows 10/11，**有桌面会话**（要能弹出浏览器窗口登录、看验证码）|
| 浏览器 | 系统已装的 **Chrome**（或 Edge：让 AI 把 `browser.channel` 改成 `msedge`）|
| 网络 | 能访问测试环境；**安装离线包不需要外网** |
| 运行环境 | 离线包自带 Node 运行时与依赖；aatpy 本身需要 Python 3.10+（安装脚本会处理）|
| 环境/账号 | 测试环境 URL + 能登录的账号；**密码不要写进 Excel 或共享文档** |
| 用例 | `.xlsx` / `.docx`（旧的 `.xls` / `.doc` 请先另存为 xlsx / docx）|
| AI 助手 | 能执行命令的 AI 客户端（如 CodeBuddy）。没有的话让 IT 同事跑安装 |

## 2. 安装（只做一次，约 5 分钟）

### 2.1 拿到安装包

`agent-auto-test-v0.9.15-python-3.12-win_amd64.zip`（约 51 MB，离线可用）。
发布页：<https://github.com/OOOm/agent-auto-test/releases>（latest 以页面为准）。

### 2.2 装（两种方式任选）

**方式 A（推荐）：把包丢给 AI**

在 CodeBuddy 里说：

```
这个包你装一下：D:\share\agent-auto-test-v0.9.15-python-3.12-win_amd64.zip
装完把环境自检（doctor）结果给我。
```

它会：解压 → 建运行环境 → 离线装依赖 → 跑自检 → 注册成客户端技能 → 把结果贴给你。

**方式 B：自己双击**

1. 把 zip 解压到固定目录，例如 `D:\tools\agent-auto-test\`
2. 双击包根里的 **`install.cmd`**，看到「完成」即可（会顺带把技能注册到 CodeBuddy；检测到 DSH 也会一起注册）
3. 重启客户端（CodeBuddy），技能列表里应能看到「agent-auto-test」

> 只有要换 Python 执行器（`runner.kind=pytest`，一般用不到）才需再运行包根的 `install-python.cmd`。

### 2.3 验证装好了

让 AI 跑环境自检，或自己看结果：`aatpy doctor`（Windows 命令行用 `aatpy.cmd doctor`）。
默认 Node 栈 **6 个探针全绿**：`python`、`browser`、`browser-driver`、`node`、`playwright-test`、`target`。
**有一个红 → 把 `doctor` 原文/截图发维护者，不要硬跑。**

> 首次在 Windows 机器上运行可能遇到环境差异：请把 `doctor` 原文 + 窗口截图发回来。

### 2.4 安装常见问题

| 现象 | 处理 |
|---|---|
| 双击没反应 / 被杀毒拦 | 找 IT 放行（离线包根有「IT 白名单申请单」）；或换目录重试 |
| 报「缺 node」/「缺 @playwright/test」 | 确认跑过 `install.cmd`（离线包自带 node）；让 AI 跑 `doctor` 看原文 |
| 报「缺 python」 | 装 Python 3.10+；或请 IT 同事看包内说明 |
| `doctor` 退出码 3 | 环境缺件 = **硬停**，按提示补齐；不要绕过 |

## 3. 开始用：准备你的 Excel

一条用例一行。**必须**有：用例编号、标题、步骤/操作、预期（通过标准）。常用列：

| 列名（示例） | 说明 |
|---|---|
| 用例ID / 序号 | 唯一编号（如 test-044）|
| 标题 | 这条测什么 |
| 一级菜单 / 二级菜单 | 页面在菜单里的位置（可选；给探查/导航提示）|
| 预期URL(hash) | 目标页 hash（如 `#/auxiliary`；没确认的可写「待确认」）|
| 通过标准 / 预期结果 | **这里写判据**：怎样算过 |
| 操作步骤 | 如「点击菜单『辅助人管理』→『公估行管理』→ 点『查询』」|
| 测试倾向 / 备注 | 选数建议（如「优先选 901（北京）」）|

**写好「通过标准」的技巧（重要）**

- 要验证的文案用引号：`出现「公估行管理」`；不出现的写 `不出现「暂无数据」`
- 说清数据量：`至少返回 1 条数据行` → 自动生成 `minRows` 断言
- 跳转：写 `预期URL(hash)` 列（`#/auxiliary`）→ 自动生成 `url` 断言
- 空态不算错就写明「空态豁免」；这轮做不到的写进「这一轮没测什么」
- 一条只写一件事；认不出的列会被标成「未识别列」提醒你

> ⚠️ 别把「说明 / 备注 / 复用」这类非用例 sheet 混进来——会被跳过。
> 有多张用例表时，让 AI 用 `--sheet 用例` 指定。

## 4. 第一次跑：对 AI 说的话

把这段发给 AI（按实际改）：

```
帮我把这份 Excel 跑一轮冒烟：
- Excel：D:\...\辅助人管理查询冒烟-测试用例-13条.xlsx
- 环境：http://test-vclmop-www.dev.veh（测试环境）
- 账号：010400   （密码我单独给 / 在环境变量里）
- 范围：只跑「用例」sheet 的 13 条；只读，不造数据
- 通过标准：按 Excel 的「通过标准」列
- 先跑 probe、问完开工 6 问，确认计划后再执行
```

AI 会先问/确认 **开工 6 问**：①测哪个流程/页面（URL）②哪个环境 ③怎么登录 ④哪些必须测、哪些不测 ⑤什么算通过 ⑥能不能造数据（另有一个「要不要看测试过程」）。
答清楚，它会记成 scope 决策。**中途换环境/换范围/换账号要重新说。**

### 4.1 一次完整流程（AI 做，你不必记命令）

`准备/自检 → 导入 Excel → 登录 → 探查页面 → 计划（确认后锁定）→ 生成 → 执行 → 归因 → 报告`

你会在这些点被叫到：

1. **登录要验证码**：浏览器窗口弹出 + 截验证码图 → 告诉它数字（简单图片验证码它能读图；读不清/扫码/超时再找你）
2. **计划确认**：它讲「准备测这 N 条 + 不测什么 + 怎么算过」→ 你点头/改
   > ⚠️ 目前「人确认」是 AI 的流程约定，**工具不会强制弹窗**。如果它没问就直接开跑，回一句「先把计划和范围贴给我确认」。
3. **失败定性**：看截图，告诉它 A / B / C（见 §6）

## 5. 你会拿到什么：报告怎么看

一次运行一个会话目录 `sessions/<日期时间>-<任务名>/`，报告在 `test-report/`：

| 文件 | 用途 |
|---|---|
| `report.html` | **主报告**（推荐）；截图可点开**灯箱**（←→ 翻、ESC 关）|
| `report.xlsx` | Excel：汇总 / 用例明细 / 失败归因 / 覆盖 / 证据索引（让 AI 加 `--xlsx`）|
| `report-share.html` | **单文件分享版**：截图已内嵌，发微信/邮件打开就能看（加 `--standalone`）|
| `summary.md` | 文本摘要 |
| compare.md | 与上次运行对比（加 `--compare <上次 runId>`）|
| `evidence/` | 截图 / 事件流 / trace 原件 |

**报告从上往下看**

1. **头部**：run-id / 功能 / 环境 / 开始时间；总数 / 通过 / 失败 / 跳过
2. **交付闸门**：通过 / 未通过（列出问题）——**「通过」才可交付**
3. **结果表**：每条 用例 / 标题 / 状态 / 耗时 / 证据
4. **准备步骤**：这次登录、探查用到的 run
5. **失败归因**：定性 / 依据 / 建议动作
6. **这一轮没测什么**：漏掉的（须你认可）
7. **证据**：按用例的截图（点图放大）/ trace

**闸门会拦**：0 条用例、没写「没测什么」、失败用例没截图/trace、失败没定性、`custom` 未人审。
所以「闸门未通过」通常不是产品红，而是**还差人确认/补材料**。

## 6. 失败了你要做的判断（最重要）

| 定性 | 什么情况 | 你要做什么 |
|---|---|---|
| **A 用例/锚点问题** | 元素找不到、定位失效（页面改版）| 让 AI 改用例/锚点，别急着提缺陷 |
| **B 产品缺陷** | 断言不通过、接口业务错；手工复现也失败 | 提缺陷单，这条**保留红** |
| **C 环境问题** | 网络 / 限流 / 发版窗口 / 超时 | 排查环境后重跑，别判成缺陷 |

> **红线**：B 类绝不能让 AI 改成绿。测试变绿但缺陷还在，比红着更糟。
> 拿不准就写「未定性」——闸门会拦，等想清楚再定。

## 7. 产出的测试资源：能复用什么、什么时候会过期（重点）

跑一轮下来，除了报告，你还会产出一套**测试资源**。它们决定「下一次还要不要重新探索、还能不能信」。
一句话区分：**报告是「这次的结论」；资产是「下次还能用的本钱」。**

### 7.1 都有哪些资源

| 资源 | 是什么 | 存在哪 | 能跨会话复用吗 | 什么会让它过期 |
|---|---|---|---|---|
| **`plan.json`** | 这轮测什么：用例、步骤、断言、期望、notCovered | 会话根目录 | ✅（进资产）| 需求/页面变了 → 要改断言重建 |
| **`.aat/plan.lock.json`** | 冻结的 plan hash + **被引用锚点的摘要**（`anchorDigest`/`anchorCount`；防清单被悄悄改，重采后 locator 变了也看得出来）| `.aat/` | ✅（随资产原样带入）| 改 plan 后要重新 lock；重采后 locator 变 → `plan lint` 报 `anchor.stale`，确认后重新 `plan lock` |
| **`.aat/facts/*.json`** | **页面锚点快照**（元素 role/name/locator；录制时的截图路径）+ 采集时间 `collectedAt` + 本页锚点摘要 `anchorDigest` | `.aat/facts/` | ✅（随资产）| **页面一改版就可能失效**（锚点找不到 / 匹配到别的元素）；锚点 locator 变了 `plan lint` / `gen` 会提示（见 §7.3）|
| **`.aat/decisions/*.json`** | 人的决策：scope（开工 6 问）、triage（A/B/C 定性）、改计划… | `.aat/decisions/` | scope 随资产；triage 属本次运行 | 范围/环境变了要重新记录 |
| **`.aat/config.json`** | 执行策略：baseUrl、channel、runner 选项（tracing/workers…）| `.aat/` | ✅（白名单，去掉凭据相关）| 换环境/换执行器要改 |
| **`.aat/sources/*.json`** | Excel 解析出来的用例（cases.json 等）+ `index.json` 里源文件的 sha256 | `.aat/sources/` | ✅（可选，随资产）| Excel 改了要重新 ingest；再跑 `ingest` 会提示「Excel 已变更」，资产会话里 `gen` 会提示重新导出资产（见 §7.3）|
| **`*.assets/`（资产包）** | 上面这些的**白名单打包**：`plan.json`、lock、scope 决策、config、facts、可选 sources + `README.md` + `_meta.json`（摘要）| 你指定的目录 | ✅ **复用入口** | 见下（sha/摘要/lock 绑定）|
| `test-report/`、`evidence/` | 报告 + 截图/trace/事件流 | 会话目录 | ❌ 不是资产（归档/交付用）| — |
| `auth-state.json`、`.aat/login/` | 登录态 / 验证码 | 会话 | ❌ **永远不进资产** | 过期就重新 login |

> **资产 = 可复用的测试资源**（通过 `aatpy assets export --to <目录>.assets` 导出）。
> 里面绑了四类校验：**源 Excel 的 sha256**、**锚点摘要**（facts 的 `{id: locator}` 哈希）、**lock hash**（plan 的 hash）、**整包 digest**。v0.9.15 起 `plan.lock` 还绑**被引用锚点摘要**（`anchorDigest`/`anchorCount`）。
> 它们只能证明「资产/快照自己没变/没被改」——**不能证明被测系统没变**；`assets verify` 也只做自洽校验（`freshness:not-checked`），不检测过期。

### 7.2 系统更新了，旧 plan / 旧资产还能用吗？

> 一句话：**能跑，但不能盲信**。旧 `plan.json`（已 lock）和旧资产在机制上仍可用：
> `plan lock` 冻结 plan 内容的 hash **并记下被引用锚点的 `{id: locator}` 摘要**；`assets verify` 只校验资产自洽——**它们都不知道你说要测的系统已经更新了**；摘要相等也只说明锚点 locator 字符串没变，**不等于**页面没变。

系统更新后直接拿旧资源跑，可能：

| 现象 | 含义 |
|---|---|
| 仍然全绿 | 不一定真对：可能页面恰好没变，也可能锚点还匹配着但**测到的东西已经不一样**（锚点腐化、假绿）|
| 红一片 | 通常是锚点/文案失效 → **A 类**，不是产品缺陷；要重新探查对齐 |
| 部分红 | 文案或页面变了 → 改断言 |

**推荐处置（系统更新后）**：

```bash
# 1) 重新登录
aatpy login ... --session login
# 2) 重新探查（批量记得带 --session login）
aatpy recon --from-pages pages.json --session login --only-text "查询,重置"
# 3) 看旧 plan 哪里失效
aatpy plan lint        # anchor.unknown（旧锚点在新 facts 里找不到）+ anchor.stale（锚点 id 还在但 locator 变了）
# 4) 重绑锚点 / 改断言（人确认；别为了变绿乱改期望）
# 5) 重新冻结（lock 会按当前 facts 刷新锚点摘要，不会被 anchor.stale 卡死）
aatpy plan lint && aatpy plan lock
# 6) 生成→跑→对比（锚点摘要对不上时 gen 会先报 content.anchor-stale 并拒绝写生成物）
aatpy gen && aatpy run
aatpy report --html --xlsx --check --compare <上次 runId>
# 7) 重新导出资产（旧资产作废，换新目录）
aatpy assets export --to <新目录>.assets
```

如果旧资产会话里直接 `recon` 后再 `gen`：会撞 `content.asset-anchor-mismatch`（资产记录的锚点摘要变了）——这正是「资产过期了」的信号：**重新导出**，别绕过。普通（非资产）会话里重采后直接 `gen` 则报 `content.anchor-stale`（**不写生成物**）——按 `plan lint` 更新 plan，确认无误后重新 `plan lock`，或重新导出资产。

**什么时候旧资源还能直接用**：

| 场景 | 旧资源 |
|---|---|
| 换人/换会话，**系统版本没变** | ✅ 可用（登录要重做）|
| 只改 Excel 文字、页面没变 | facts 还能用；**plan 要改 → 重新 ingest（会提示 Excel 已变更）→ lint → lock → 重新导出资产** |
| **系统更新**（页面结构/文案可能变）| ❌ 别直接复用 → 先 recon（fresh），再重出资产 |
| 换环境（测试↔预发）| ❌ 未做 `--env`；重新 recon |

### 7.3 现在有哪些过期提示、哪些还没有（v0.9.15 / #168）

**已经会提示的**（都是「快照对账」，不是「保证页面没变」）：

| 你做了什么 | 谁会发现 | 提示长什么样 | 拦不拦 |
|---|---|---|---|
| recon 重采后，被引用锚点的 locator 变了 | `plan lint` | `[anchor.stale]`（plan 级）：锁定/当前摘要短前缀 + 被引用锚点数；fix 提 `plan lock` | 拦（exit 1）|
| 同上，直接 `gen` | `gen` | `content.anchor-stale`（写生成物前拦）；fix 提 `plan lint` / `plan lock` / 不写生成物 | 拦（exit 1，**不写** `tests/` 与 `.aat/gen.json`）|
| 改了 Excel 没重新 ingest 又跑 `ingest` | `ingest` | stderr `warning: Excel 已变更，请重新 ingest：…` + JSON `staleInputs` + 文本「过期提示」 | 不拦（exit 0；本次 ingest 会按最新文件刷新）|
| 资产会话里 index 与 `.aat/assets-meta.json` 的 sources 不一致（改 sha / 增删源）| `gen` | `warning: 资产/plan 可能过期：源 Excel 已变更…重新导出资产` + JSON `warnings` 的 `sources-stale` | 不拦（exit 0，照常生成）|
| 采集时间 | facts 里的 `collectedAt` + `anchorDigest`（只是记录，不判过期）| — | 不拦 |

⚠️ 下面这些**还不会**自动发现：

- **页面改版但 anchor id 还在、locator 字符串没变**（锚点指到了别的元素）——没有页面指纹/稳定锚点，`anchor.stale` 查不出来；摘要相同 **≠** 页面没变。
- **没有「N 天过期」/按时间判过期**：`collectedAt` 只是给人看的采集时间。
- **没有 `--require-fresh` 强制闸门**（D 不做）：上面所有提示都不会让 `run` / `report --check` 失败；来源 sha 提示一律**非阻断**。
- **`assets verify` 不检测过期**：只做自洽校验（`freshness:"not-checked"`），不对比线上页面、不读取源 Excel、不比较你项目里的 index。
- 旧 `plan.lock`（没有 `anchorDigest`/`anchorCount`）**不会自动迁移** → 跳过 stale 检查，旧会话首次仍可能静默错位；下次 `plan lock` 才绑定。
- 旧 facts 没有 `collectedAt`/`anchorDigest` 照常能跑（A 的比对按 anchors 现算，仍能检出 stale）。
- 源项目导出资产后 index 再变：源项目没有 `.aat/assets-meta.json` → 无提示，要重新 export 才知道。
- 源 Excel 已不在本机（换机器/资产导入）→ 不误报（不读文件）；`ingest --probe` 不提示。

所以**「更新了没有」仍要由你判断**：系统发版了/页面改版了 → 就按 §7.2 走一遍 fresh。
（页面指纹/稳定锚点、`--require-fresh` 仍属 #146 P1 延后项。）

### 7.4 怎么知道一轮是 fresh / from-assets / mixed

报告里会写「来源」：

| 来源 | 含义 |
|---|---|
| `fresh` | 完整链路（重新探索过）|
| `from-assets` | 从资产起、没重探（快速复跑）|
| `mixed` | 资产 + 新页/改页（列 `freshReconPages`）|

要验证「系统更新后探索链路正常」，**必须跑一次 fresh**；`from-assets` 只能证明「执行稳定」。

## 8. 之后再用：快、可复用

### 8.1 同一会话再跑一遍（最省事）

跟 AI 说：「不要重新探索，直接跑（`aatpy run`），再出报告 `--compare <上次 runId>`」。

### 8.2 换会话 / 换人 / 隔天重跑（用例资产）

第一次跑完，让 AI 导出资产（**资产是什么、里面有什么、什么时候会过期，见 §7**）：

```
把这次成果导出成用例资产：aatpy assets export --to D:\...\辅助人管理查询冒烟.assets
```

以后：

```
用 D:\...\辅助人管理查询冒烟.assets 资产复跑：session new --name 复跑 --from-assets <资产>；
不要重新探索、不要改 plan；login → gen → run → report --html --xlsx --compare <上次 runId>。
```

- 资产里是**可复用的测试资源**（计划 + 锚点 + 范围/配置）；**不含登录态**（每次还要登录），也**不含生成物/截图**（会重新生成）
- 第一次全程约 7–30 分钟；复用资产通常 **2–5 分钟**（看登录和 run）
- **系统更新/页面改版后别直接用旧资产** → 先按 §7.2 重新探查，再重新导出

### 8.3 批量冒烟的两个坑

- **safe-delete 假红**：公司机若有 safe-delete 钩子，首轮可能全红并报 `Tearing down "context" exceeded…` / `SAFE_DELETE_*`。
  让 AI 用 **`aatpy session new --name <任务> --profile batch-smoke`** 建会话（自动写 `tracing: off` + `workers: 1`）再跑。
  （v0.9.13 没有这个参数时：把 `.aat/config.json` 的 `runner.options` 设为 `{"tracing": "off", "workers": 1}`）
- **批量探查要带登录会话**：`aatpy recon --from-pages pages.json --session login --only-text "查询,重置"`
  —— 不带 `--session login` 会落到没登录的默认会话，会被登录页弹窗挡住。

## 9. 常见问题（FAQ）

- **为什么 13 条全红、每条 30 秒超时？** 大概率 safe-delete → `--profile batch-smoke`（见 §8.3）。
- **为什么点到隐藏菜单 / 点错「查询」？** 0.9.10 起锚点默认精确匹配（`exact: true`）；还遇到就把截图发维护者。
- **验证码怎么办？** `login` 会弹浏览器并截验证码图；简单图 AI 能读；读不清/扫码/短信 → 你来看。
- **登录态会保存吗？能复用吗？** 登录后存在本机会话目录（`auth-state.json`）——**不要外发**；新会话要重新登录。
- **能改 Excel 吗？改了会怎样？** 能；重新导入即可。资产会按源文件 sha256 绑定，对不上会提示。
- **报告能发给别人吗？** 发 `report-share.html`（单文件，截图内嵌）。**截图是页面内容，外发前过一眼**；`.aat/`、`auth-state.json`、`.aat/login/` 不要打包。
- **`exit 3` / `exit 4` 是什么？** 3 = 环境缺件（硬停）；4 = 登录要验证码/超时（人工）。**不是测试失败**。
- **能测生产吗？** 先只读、只冒烟；写操作/造数据必须你明确同意（第 6 问）。
- **为什么报告里有「这一轮没测什么」？** 这是闸门要求写清的覆盖边界——请确认能接受。

## 10. 目录里都有啥（不用记）

```
sessions/20261217-092255-辅助人管理查询冒烟/     ← 一次任务一个会话目录
├── plan.json               本次测什么 / 断言
├── .aat/                   配置、日志、锚点事实卡、决策（含登录态线索，勿外发）
├── test-report/            报告：report.html / report.xlsx / report-share.html / summary.md / compare.md
│   └── evidence/           截图 / 事件流 / trace
└── *.assets/               导出的用例资产（可选）
```

## 11. 遇到问题发什么给维护者

- `aatpy doctor` 原文 / 截图
- `test-report/summary.md`、失败截图
- `.aat/logs/` 里对应时间段的日志（**不要发** `auth-state.json`、`.aat/login/`）
- 当时你说了什么、AI 跑了什么、报了什么错

## 附：命令小抄（AI 用；你不需要背）

Windows 命令行里把 `aatpy` 换成 `aatpy.cmd`。

| 想干什么 | 命令 |
|---|---|
| 环境自检 | `aatpy doctor` |
| 导入 Excel | `aatpy ingest --source <xlsx> --probe` → `aatpy ingest --source <xlsx>` |
| 新建会话 | `aatpy session new --name <任务> [--profile batch-smoke]` |
| 登录 | `aatpy login --url <登录页> --session login` |
| 批量探查 | `aatpy recon --from-pages pages.json --session login --only-text "查询,重置"` |
| 生成并跑 | `aatpy pipeline --check` |
| 出报告 | `aatpy report --html --xlsx --standalone --check [--compare <runId>]` |
| 导出 / 复用资产 | `aatpy assets export --to X.assets` / `aatpy session new --from-assets X.assets` |

> 最后核对：v0.9.15 · 2026-12-17 · 对应 aatpy 22 命令 / 908 测试
