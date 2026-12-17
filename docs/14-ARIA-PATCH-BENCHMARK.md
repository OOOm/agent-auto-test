# 14 · 对标分析：runtime-aria-patch（aria）与 aatpy 的融合路线

> 分析对象：另一团队的 **runtime-aria-patch 2.0.0**（zip 包 + 一份外部分析稿《runtime-aria-patch-aria-工具链分析.md》）
> 对照对象：本仓库 **agent-auto-test（aatpy）v0.9.17（候选）**
> 日期：2026-12-17 · **只读静态分析**：解压到 `.cache/runtime-aria-patch/` 逐文件阅读；未运行其工具、未改其源码，也未改 aatpy
> 目标：取其精华，融会贯通 —— 哪些吸收、哪些拒绝、怎么落到 aatpy 的流程里

## 0. 一页结论

**一句话**：aria 的强项是「把没有无障碍语义的老页面，在运行时变成**有语义、可定位**的页面」；aatpy 的强项是「**用例级质量治理**」。两者不是替代关系 —— 融合方式是把 aria 的**语义适配层**接到 aatpy 的 **recon 之前**，把 aria 的**证据前移**接到 aatpy 的**断言 / 失败证据**里，同时**保留 aatpy 的用例、冻结、闸门、审计、资产骨架不动**。

**最值得吸收的 4 件事**（按优先级）

| # | 思想 | aria 里的实证 | 在 aatpy 的落点 | 级别 |
|---|---|---|---|---|
| 1 | **运行时语义适配层** | 页面脚本执行前注入补丁：给缺失的控件补 `role` / `aria-label` / `aria-required`，`getByRole` 才能用 | **recon 之前**注入（`addInitScript`）；recon / gen / run 三处同一份注入 | **P0** |
| 2 | **语义来源可区分** | 补丁写的节点打 `data-aria-patched` / `data-aria-auto`，与页面原有语义分开 | facts 的 anchor 标「语义来源：原生 / 补丁」 | P1 |
| 3 | **判定瞬间的证据前移** | 失败时 `dumpState` 落「各帧 aria 树 + DOM 片段」；截图/结果只在断言通过后写 | 失败（及断言后）额外落**受控的 DOM 快照**；0.9.16 的 101 断言后截图已补上截图这一半 | P1 |
| 4 | **站点适配外置（preset）** | `presets/gwt.js`、`vue.js`、`jsp.js` 可叠加，核心零站点类名 | `aria` 的 preset 选择 + 站点 playbook（常见组件库的坑位） | P2 |

**明确不吸收**（详见 §5）：用例 = 脚本内联、手写 spec + 直接调 Playwright CLI、明文凭据 / 录制原样记密码、「跑通即通过」的无闸门流程、无自动化测试的交付。

**融合公式**：

```
aatpy 阶段骨架（scope → session → doctor → recon → plan lint/lock → gen → run → triage → report --check → assets）
  + aria 的语义适配层（recon 之前注入，补 role/name）
  + 证据前移（DOM 快照 / 语义来源）
```

**下一步建议**：先开一个 **P0 spike**（选 1 个 aatpy 现在抓不到锚点的 GWT 页面：注入补丁 → recon 能拿到 role/name 锚点 → 走完 plan → gen → run），验证成立后再正式排期。P1/P2 可以跟在后面各做一个小 Mission。

## 1. 两套工具速览

| 项 | runtime-aria-patch（aria 2.0.0） | agent-auto-test（aatpy v0.9.17 候选） |
|---|---|---|
| 本质 | Node.js + Playwright 的「运行时补 ARIA + spec 生成/调试」工具链，附带 `legacy-aria-automation` 技能 | Python 命令式 E2E 测试工具（默认 Node 执行器）+ 质量闸门 |
| 解决的问题 | 让 `getByRole` 在**没有无障碍语义**的老系统（GWT / Vue Element UI / JSP jQuery+Bootstrap）上稳定定位 | 把 Web E2E 变成**可审计、可复用**的命令流水线 |
| 技术栈 | Node 20+；`playwright-core` / `@playwright/test` 1.65；本机 Chrome；CJS 工具 + ESM spec | Python 3.10+ 核心（标准库）；Node 执行器 `@playwright/test`；可选 pytest 栈 |
| 入口 | `start.bat` / `open.js` / `record.bat` / `npx playwright test` | `aatpy` 22 个命令 |
| 交付物 | `recordings/<日期>-<业务>.spec.js` + 关键截图 + `result.json` | plan / results / 报告（HTML + xlsx + 单文件）/ 证据 / 审计日志 |
| 对「写脚本」的态度 | 核心就是生成脚本；AI 全程操作浏览器 | 硬规则禁止手写脚本，用例是 `plan.json`，由 `gen` 渲染 |
| 用例载体 | spec 里的 `test.step` + 内联断言（文档驱动时先写一份简短规格 md） | Excel → `cases.json` → `plan.json`（用例是一等公民） |
| 强项 | 无语义页面的**探测广度**；单流程深度固化；上手快 | 用例级**质量治理**：lint/lock、覆盖声明、归因定性、交付闸门、资产复用、审计与脱敏 |
| 弱项 | 无闸门、无覆盖统计、无归因、无资产、无审计；凭据管理弱 | 无语义页面抓不到锚点；流程重、首轮成本高 |

**关系判断**：两者不在同一维度。aatpy 解决「测试可信、可追溯、可复用」（质量治理），aria 解决「本来探不到的老系统能探到」（能力覆盖）。**aria 补的是 aatpy 的短板，而不是替代 aatpy 的骨架。**

## 2. aria 全景

### 2.1 六个组成部分

| 组件 | 文件 | 干什么 | 规模（行） |
|---|---|---|---|
| **补丁核心** | `runtime-aria-patch.js` | 纯 ES5 IIFE，无依赖；按 DOM 结构与行为（相邻文字、cursor、onclick、class 含 btn 词）补 role/name；幂等、每帧独立 | 1704 行 / 86 KB，11 节 |
| **预设** | `presets/{gwt,vue,jsp}.js` | 只写 `window.__runtimeAriaPatchConfig`：站点/组件库专用的 selector（如 `el-select` 下拉 → listbox/option） | 42 / 57 / 65 |
| **注入与夹具** | `tools/{open,record,presets,aria-fixture,save-auth}.js` | `open.js` 起带补丁的 Chrome；`record.js` 复用注入 + Playwright codegen；`aria-fixture.js` 覆盖 `context` 夹具，给每个测试注入；`presets.js` 统一解析 `--preset` / `ARIA_PRESETS` | 97 / 110 / 72 / 189 / 66 |
| **动作库** | `tools/aria-gwt.js` | 425 行「老系统通用动作」：frame 轮询、场景就绪、可见浮层、联想下拉、筛选下拉、金额回读、失败落盘、`saveResult` | 425 |
| **辅助** | `tools/captcha/*`（8 文件）、`spec-edit.js`、`pack-portable.js`、`credentials.js` | 离线验证码（Canvas 字模比对，不联网）；按 `// >>> SPEC-BEGIN/END: <name>` 标记块定点编辑 spec；打包独立分发目录 | captcha 1700+；220；394；70 |
| **技能与参考** | `skills/legacy-aria-automation/` | 技能说明 163 行 + `references/` 4 篇（locator-playbook 290、spec-first-order 245、helper-kit 127、document-driven-order 102）+ 模板 5 个 | 84 KB |
| **交付示例** | `recordings/*.spec.js` | 2 个真实业务 spec（个险录单 H014 / F020，各约 600 行） | 595 + 579 |

压缩包约 34 MB：其中 `node_modules`（playwright-core / playwright / @playwright/test）与 `test-results` 的 trace 占了大头；**没有 `test/` 目录**（注释里提到「见 test/」，但 zip 里没有随包测试）。

### 2.2 注入管线：顺序不可换，全帧覆盖

```
① highlight 配置脚本      → 先置 window.__runtimeAriaPatchConfig.highlight
② presets/*.js            → 只往 config 追加组件选择器（gwt / vue / jsp；可叠加 all / none）
③ runtime-aria-patch.js   → 读 config，真正打补丁（86 KB ES5，每帧独立、幂等）
④ keepFrames()            → 持续 rAF 循环，防无头/后台窗口下 GWT 动画卡死（rAF 驱动的展开动画停住 → Playwright 等稳定也卡）
```

- 注入方式：`context.addInitScript({path})` → **每个 frame**（含后开的 iframe / popup）都在页面脚本执行之前拿到补丁；`document.open()/document.write()` 重写文档后 `rootObserver` + `reattach()` 会把补丁跟到新文档。
- **三个入口共用同一条管线**：`open.js`（交互探查）、`record.js`（录制）、`aria-fixture.js`（测试）。
- 就绪判定：`ready(page)` 轮询所有 frame 的 `window.__runtimeAriaPatch.version`，并**补扫一次**（srcdoc / document.write 的 iframe 启动时 DOM 可能还没解析完）；新 iframe / popup / DOM 大改后再 `ready` 或 `scan`。
- 补丁幂等：同一 window 重复注入只生效一次；**自己写的节点带 `data-aria-patched`（role）/ `data-aria-auto`（aria-label）**，用于区分页面原有语义。
- 逐元素 `try/catch` 隔离（一个怪节点不影响其它节点）；`warn()` 只告警一次不刷屏；用户配置的选择器写错只忽略并告警。

### 2.3 三条规则（A / B / C）+ 守卫哲学

补丁开头写明「**做四件事**」：给没有名字的表单控件补 aria-label（必填补 aria-required）；给看起来能点的元素补 role=button + aria-label；给已有语义但名字为空的链接/按钮补名字；MutationObserver 持续监听。

| 规则 | 做什么 | 关键设计（值得学的） |
|---|---|---|
| **A · 表单控件认领相邻文字** | 没有名字的 input/select 等 → `aria-label`（必填再补 `aria-required`） | 名字来源有顺序：**相邻文字**（同一容器 / 标签在上 / 穿过包装层）→ placeholder → name/id 里的单词；找标签时碰到「别的字段」就停；把 `*`（含 `::before` 伪元素里的星号）识别为必填；`cleanLabel` 剥冒号/星号、汉字间空格折叠（「保　单　号」→「保单号」而拉丁词空格保留） |
| **B · 伪按钮 / 下拉项转正** | 没有 role 但「像能点」的元素 → `role="button"` + `aria-label`；弹层 → `listbox`、条目 → `option`；触发它的按钮补 `aria-haspopup` | 信号：`onclick` 属性、class 含 `btn`/`button` 词、`computed cursor:pointer`（含**时间片队列**开销控制）；**读不出名字的不转正**（「没名字的按钮是新增的缺陷」）；文字变了名字跟着刷新；表格单元格里的 cursor:pointer 排除（行选择不是按钮） |
| **C · 已有语义、名字为空** | 图片链接 / 图标按钮 → 从 `title`、`img alt/name/文件名`、图标类名（fa-trash / el-icon-delete）补 `aria-label` | **iframe/frame 不参与**（它自己没有文字，id/name 是框架内部标识符；拿它当名字只会读出 "pharos web entry"） |

**「宁可不打，也不打错」** —— 文件头原话：每条守卫都对应一种真实会误伤的 DOM。还有一串很细的排除：嵌套交互元素不转正、容器含后代控件不转正、已经有语义的元素不再改、`ignoreSelector`、`pointerDetection` 可关、`identifierLabels` 只作最后兜底……这些守卫都把「补坏了比没补更糟」放在第一位。

### 2.4 探查：`__ariaTree()` 与三样映射

- 页面内 `__ariaTree()`（`{ interestingOnly:false }` / `{ root:'#main' }`）按 HTML-AAM / accname **简化计算**出可访问性树（同源子 frame 展开在 Iframe 节点下）；可在 DevTools console 直接敲，也可用 `recon.spec.js` 的 `dumpTree(page)` 把每个 frame 的 URL + 树落 JSON。
- 从树里读三样东西映射成代码：**frame URL 片段 → `frameLocator`**；**role+name → `getByRole`**；**value → `toHaveValue`**。
- **选择器一律来自探树结果，不猜**；跑挂 → 重新探树 → 改 spec → 重跑。
- 明确声明：这棵树是页面内按 HTML-AAM 简化算的，**不是浏览器内部那份 AX 树**，可能与实际 `getByRole` 有偏差（诚实的边界）。

### 2.5 两条工作流 + 录制捷径

- **spec-first-order**（已能点通的流程）：spec 是唯一工作文件；探针只回答「选择器是什么」；「写 step + 成功断言 → 只跑这个 spec → 失败看 trace → 只读探针确认 → 写回 spec → 跑到过并截图」的**增量循环**；探针绝不推进业务动作、用完即删。
- **document-driven-order**（用户给文档 / 字段表 / 截图）：先写 `recordings/<日期>-<业务>.md` 简短规格（入口、步骤/成功标志、字段映射表、异常分支、停止点），再勘察对齐 → 生成 spec → **校验停止**（未授权提交就停在提交前）。
- **录制捷径**：`record.js` 挂 Playwright codegen 边操作边出脚本；**注意它直引 `@playwright/test`、默认没有补丁**（要改引夹具），且**账号密码会原样录进脚本**（README 明说「分享前自己检查」）。
- 辅助：`save-auth.js` 存 storageState（`ARIA_STORAGE_STATE` 环境变量加载，跳过登录/验证码）；`tools/captcha/` 离线字模比对（不联网、不调云、不需训练）；`spec-edit.js` 按标记块定点编辑；`pack-portable.js` 打独立分发目录。

### 2.6 证据与产物

- `shot(page, name)` 存 `test-results/`（关键节点截图）；`dumpState(page, label)` 在 `tools/_order/` 落「各帧 aria 树 + 下拉 DOM」（失败时写，样例里能看到 `fail-*.json` 与 `.dom.txt`）。
- `result.json` 只在断言通过后写；trace 为 `retain-on-failure`，截图 `only-on-failure`（配置）。
- **没有统一报告 / 交付闸门 / 归因分类**：证据靠 console 日志与临时目录，不进「报告」。

### 2.7 一个值得单独说的工程习惯

- 核心零站点类名 → 站点差异全部进 `presets/`，**配置外置**；
- **同一算法在两种语言里的实现要一致**（他们只有 JS；我们的 Python/Node 双渲染器更需要 parity）；
- 文件头写清「做四件事 / 11 节结构 / 配置项 / 幂等 / 调试接口」——**可读的代码即文档**；
- 每条守卫配一句「对应哪种真实误伤」；
- 探针只读、业务只进交付物（**探针绝不推进业务动作**）；
- 等待是「等业务条件」而不是固定 sleep（helpers 里大量 `waitUntil` + 轮询）。

## 3. 逐项对照

| 维度 | aria | aatpy（v0.9.17 候选） |
|---|---|---|
| 开工对齐 | 无统一入口；document-driven 才做输入盘点 | 强制开工 6 问 + scope 决策落盘 |
| 任务隔离 | 无（recordings / `_order` 混放） | `session new` 一任务一目录 |
| 环境自检 | 手动（node -v / Chrome） | `doctor` 探针矩阵，缺件 exit 3 硬停 |
| 探查对象 | 补丁后的 aria-tree（简化算法） | 页面原生 DOM 事实卡（可见节点 + rect + role） |
| 无语义页面 | ✅ 核心能力：补 role/name 后再探 | ⚠️ 弱：`COLLECT_JS` 只查 `a[href], button, input, select, textarea, [role], [data-testid], h1,h2,h3, table, img[alt]` → 无 role 的 div/span 伪按钮、自定义下拉放不进锚点 |
| 选择器来源 | 全部来自探树，不猜 | 锚点制：`anchorId` 只能引用 recon facts，`getByRole(... exact:true)`（0.9.10 起） |
| 冻结 / 人确认 | 无 | `plan lint → plan lock`（hash + 锚点摘要）；开工 6 问的 scope 决策 |
| 用例载体 | spec 内 `test.step` + 内联断言 | `plan.json`（用例 id / 优先级 / 分类 / 断言词表） |
| 覆盖声明 | 无 | `notCovered` + 报告「这一轮没测什么」 |
| 断言来源 | 手写 `expect(...)` / `mustX` | `plan.assert` 词表 → `gen` 渲染（Python / Node 双渲染器） |
| 失败处理 | 重探树重跑；无归因分类 | `triage` 候选 + `decide` 定性 A/B/C + 证据强制 |
| 交付闸门 | 无 | `report --check` 闸门（0 用例 / 没写没测什么 / 失败没证据 / 失败没定性 / custom 未人审…） |
| 报告 | 无统一报告（console + `test-results/`） | summary.md / report.html / report.xlsx / standalone / compare.md |
| 复用 / 资产 | 复用 spec 文件（改一处生效） | `assets export/verify/import` 白名单 + sha256 + anchorDigest + provenance |
| 审计 | 无统一审计链 | `.aat/logs/*.jsonl` 6 类事件 + `runId`/`browserSessionId` 串联 |
| 凭据 | `credentials.txt` 明文；录制原样记密码；storageState 在 `tools/_order/` | 凭据走 env/stdin；日志/报告/错误脱敏；资产白名单拒凭据 |
| 问人机制 | 无（靠反复 dumpTree 猜 name、改预设） | `questions.json` + 红框编号标注图，硬性带图问人不许猜 |
| 注入时机 | `addInitScript` 全帧 + 后建 iframe/popup + rAF keepFrames | 无注入（0.9.16 之前没这条） |
| 预置/配置 | presets（gwt/vue/jsp）可叠加；`__runtimeAriaPatchConfig` 一堆开关 | config.json 扁平字段；无 preset 概念 |
| 自动化测试 | zip 内**没有**测试目录（注释提到 test/） | 990 测试 / 27 文件 + `check_docs` 漂移对账 + CI |
| 平台 | Windows 为主（.bat） | Windows 离线包 + 跨平台核心 |

## 4. 精华清单：值得吸收的（逐条，含落地建议）

### 4.1 P0 · 把「语义适配层」接到 aatpy 的 recon 之前

- **aatpy 的缺口（代码事实）**：`aatpy/core/anchors.py` 的 `COLLECT_JS` 只 `querySelectorAll('a[href], button, input, select, textarea, [role], [data-testid], h1, h2, h3, table, img[alt]')`。GWT/JSP/Vue 老页面里大量可点元素是 **div/span 没有 role**、下拉项是 li/div、伪按钮只有 cursor:pointer —— 它们**根本不会进 anchors**。
- **aria 的解法**：规则 B 补 `role=button` + `aria-label`；规则 C 补名字；preset 把 `el-select` 下拉 / `gwt-FilterPopupPanel` 等声明为 listbox/option；`exact:true` 之外还有 name 清洗（全角空格、装饰三角、冒号星号）。
- **落到 aatpy 的形态（建议，待 Review Packet 定）**：
  1. 配置：`.aat/config.json` 的 `browser.aria`（例：`{"enabled": true, "presets": ["gwt"]}`）——**opt-in，默认关**，旧行为不变；`--aria-preset` 之类的 CLI flag 可作为可选（也可能用 config 就够，避免加 flag）。
  2. 注入：`recon` 打开页面前（CLI driver 的 `apply_storage_state` 已有 `page.context().addInitScript` 先例）→ 先预设后核心；`gen` 生成的执行侧 fixture（Node/Python）用同一份注入；**三处必须同一份注入**（否则 recon 抓到的锚点，run 时不存在）。
  3. facts：anchor 增「语义来源」字段（`native` / `patched`）；`anchorDigest` 的 `{id: locator}` 算法不变（补丁后 locator 变了 → 0.9.15 `anchor.stale` 照常工作）。
  4. 预设：先支持 3 个（gwt/vue/jsp）最小集；**核心零站点类名**。
  5. 验收（建议）：在 GWT 页面上，无 role 的「查询」「下拉选项」能拿到 anchor → `plan` 引用 → `gen` → `run` 通过；无 `aria` 配置时行为和测试逐字节不变；`check_docs` 同步。
- **风险 / 前置**：注入会改被测页面（只加 aria 属性，仍可能影响 `getByRole` 匹配面）；CLI driver 注入是否可行需先 spike 验证；preset 需随页面改版维护；不引入明文凭据等 aria 的坏习惯。

### 4.2 P1 · 语义来源标注

- aria 用 `data-aria-patched` / `data-aria-auto` 区分「页面原有」和「补丁写的」。
- aatpy 可把 `anchor.semanticSource`（`native` / `patched`）写进 facts 与报告/导出；与 `anchorDigest` 兼容（只取 `{id, locator}`，新字段不影响摘要）。
- 价值：报告/证据能回答「这个 role 是页面本来就有的，还是补丁补的」；补丁失效时定位更快。

### 4.3 P1 · 判定瞬间的证据前移（DOM 快照）

- aria：失败时 `dumpState(page, label)` 落各帧 aria 树 + DOM 片段（`fail-*.json` / `.dom.txt`）；`result.json` 只在断言通过后写。
- aatpy 已在 0.9.16 补了 **101 断言后截图**（`SHOT_STEP_AFTER=101`）与 100 失败截图；下一步可补：**失败瞬间的 DOM 快照**（如 `dom/CASE-xx-100.html` 或 aria 树摘要 JSON），并**限大小 + 脱敏 + 只保留失败样例**。
- 价值：断言等待/通过那一刻页面到底长什么样（0.9.16 之前的「截图 vs 判定不一致」就是这类）；triage 归因更快。

### 4.4 P2 · 预设机制 + 站点 playbook

- aria 的 `references/locator-playbook.md`（290 行）写了 GWT / Vue / JSP 的组件级坑位（GWT 菜单悬停、Vue `el-select` 下拉挂在 body、JSP Bootstrap 的 `data-toggle` 等）。这类**领域 know-how** 正对上一步（语义适配层）需要的预设维护。
- aatpy 可以：`docs/` 增一篇「老系统适配 playbook」（GWT / Vue / JSP 各一节），SKILL 里指向它；preset 文件里每条规则注明对应的真实页面/测试。

### 4.5 可选 / 观察项

| 项 | 说明 | 建议 |
|---|---|---|
| `keepFrames` rAF 循环 | 无头 / 后台窗口时 GWT 的 rAF 动画停住 → Playwright 等稳定卡死（他们注释里写 headed 常见、无头偶发） | 若 aatpy 在 GWT 上遇到「等不到稳定」，再考虑在 fixture 里加；先验证、不急 |
| 离线验证码（Canvas 字模） | 不联网、不调云；识别数字验证码（示例 77856，置信度 ~0.9） | aatpy 现在走「模型读图 + 人兜底」，够用；可作为「模型读不清/无多模态」时的 fallback（P2 之后） |
| `record.js` 录制 | codegen 出脚本；默认无补丁且原样记密码 | **不建议**进 aatpy（用例=脚本，冲突）；最多当人工起稿的一次性工具 |
| `spec-edit` 命名块 | 按 `// >>> SPEC-BEGIN/END: <name>` 标记块定点编辑 spec | 不适用（aatpy 生成物不许手改，`verify` 就是防这个） |
| `pack-portable` | 打包独立分发目录（含 Node/Playwright/可选浏览器） | aatpy 已有离线 zip + install.cmd；思路可参考（不用靠人肉装依赖） |
| 多条 `aria` 规则的 name 清洗 | 全角空格折叠、装饰三角、冒号/星号、`::before` 星号 | 可把这些 name 归一化思路用到 `to_anchor` 的 `_display_name`（当前只是空白归一 + 40 字截断） |

## 5. 明确不吸收 / 要警惕的

| 不吸收的东西 | 为什么 | aatpy 已有的替代 |
|---|---|---|
| **用例 = spec 内联** | 无独立清单 → 无覆盖统计；无冻结 → 断言口径会漂移；「跑通 ≠ 测对」 | `plan.json` + `plan lint` + `plan lock` + `notCovered` |
| **手写 spec + 直调 Playwright CLI** | 与 aatpy 的硬规则冲突；选择器靠模型手写会漂 | 锚点制 + `gen` + `verify` |
| **明文凭据**（`credentials.txt`、录制原样记密码、`auth.json` 在包里） | 泄漏面大；不可审计 | env/stdin 凭据 + 脱敏 + 资产白名单拒凭据 |
| 「跑通即通过」、无闸门、无归因 | 无法回答「这次通过可信吗」 | `report --check` + `triage/decide` |
| 无自动化测试的交付 | 补丁改了 1700 行没有随包测试（注释里提到 test/，zip 里没有） | 990 测试 + drift 对账 + CI |
| 把运行产物（trace / `_order` / 截图 / auth）打进交付包 | 包 34 MB、含凭据与登录态：分享/外发风险 | 资产白名单 + 选择性地打包 + 保密边界 |

**另外一条要警惕的**：aria 的「跑通」高度依赖**人**（DevTools 敲 `__ariaTree`、看 name、改预设）——这套流程给熟练工用很棒，但**不能直接套到 aatpy 的「模型可执行、可审计」承诺上**；吸收时要把它变成**可被命令读到的 facts**，而不是要求人肉 console。

## 6. 融合路线（建议拆成 Mission）

| 期 | 目标 | 关键交付 | 前置 / 风险 |
|---|---|---|---|
| **P0 spike** | 验证「注入 → recon → anchor → gen → run」链路 | 一个 `aria.enabled` 实验开关；recon 注入（CLI driver 的 addInitScript 通道）；1 个 preset（gwt）；fake/静态页测试；facts 语义来源字段（可同轮） | 先确认 CLI driver 可注入 init script；不改默认行为；**先不碰资产/冻结** |
| **P1** | 证据前移 | 失败瞬间 DOM 快照（限大小/脱敏）；`data-aria-patched` → anchor 语义来源；报告/证据展示 | 与 0.9.15 anchor.stale / 0.9.16 101 截图兼容 |
| **P2** | 预置与 playbook | 3 个 preset（gwt/vue/jsp）+ 可叠加；老系统适配 playbook 文档；可选 keepFrames | 预设与页面版本漂移的维护；评测「有没有真的多拿到锚点」 |
| **不做** | 用例内联、手写 spec、明文凭据、录制式生成 | — | — |

**建议的第一刀**：一个 P0 spike（issue 可写作「语义适配层预研：recon 前置 ARIA 补丁（对标 runtime-aria-patch）」）。验证三件事：①CCLI 侧注入成立；②GWT 页面上「原来拿不到 anchor 的控件」能拿到；③启用/不启用都不破坏现有 990 测试与 `anchorDigest` 语义。

**2026-12-17 补充（按「提升 × 成本」排序，已并入 issue #180 的 R1–R5）**：R4「**多 frame（iframe / 新窗口）**」与 R5「**稳定性：失败重试 / flaky 区分**」——不属于 aria 对标，但属「老系统可测性」同一战场：aatpy 现在没有 `frameLocator` 概念（iframe 内的业务页测不了）；`retries`/`flaky` 字段恒为 0（没有重试机制）。二者详见 issue #180。

## 7. 证据与边界（可复核）

- 取证方式：zip 解压到 `.cache/runtime-aria-patch/runtime-aria-patch/`（gitignored），逐文件阅读；**未运行 aria 的工具**（没有真实 GWT 目标环境 / Windows），未与 aatpy 做交叉运行实验。
- 关键文件：`runtime-aria-patch.js`（1704 行）、`presets/{gwt,vue,jsp}.js`、`tools/{open,record,presets,aria-fixture,save-auth,aria-gwt,spec-edit,pack-portable}.js`、`tools/captcha/*`、`skills/legacy-aria-automation/references/*.md`、`recordings/*.spec.js`（2 个）。
- 外部分析稿（用户提供、非仓库文件）里的「7.5 min → 2 min」「实测 13 页」等数字为**二手引用**，本文未独立复核，引用时请标注来源。
- 包内敏感物：`credentials.txt`（明文账号密码）、`tools/_order/auth*.json`（登录态）、`recordings/tools/_order/*.json`（含 URL/报文）、大量 trace —— **未**摘录进本文，也未复制进仓库；建议对方分享前剔除（我们在 `.cache/` 只读）。
- 未验证：aria 在真实 GWT/Vue/JSP 上的成功率、我们注入后的效果、性能收益、长期维护成本；aria zip 无测试、无 CI、无测试目录（不能宣称「有测试保障」）。
- 本分析对应的 aatpy 事实：v0.9.17 候选（990 测试 / 27 文件）；`recon` 的 `COLLECT_JS` 选择器集合（`aatpy/core/anchors.py`）；`apply_storage_state` 的 `addInitScript` 先例（`aatpy/core/clidriver.py`）；101 断言后截图（0.9.16）。

## 8. 引用 / 许可边界（v0.9.17 / #180 R1 实现后补充）

- **参考快照**：只读查看 `.cache/runtime-aria-patch/runtime-aria-patch/`（runtime-aria-patch 2.0.0，Git 忽略、未入库）；核对日期 **2026-12-17**。
- **许可事实**：该发行 zip **没有 LICENSE 文件**，`package.json` 也没有 `license` 字段；本次未取得（也不声称取得）MIT 或任何上游授权。
- **clean-room**：没有复制该实现的源码、注释长文、结构、凭据或工具代码；`aatpy/templates/aria/core.js` 是本次按公开规格**原创新写**的最小实现（只加 `role` 与来源标记），`aatpy/templates/aria/presets/gwt.js` 是自写的 3 条配置。行为思路（运行时补 role、来源标记、preset 外置）来自其公开 README 与分析稿，属思想层面。
- **GWT selector 来源**：`.gwt-FilterPopupPanel`、`.gwt-FilterPopupPanel .gwt-Label`、`.gwt-StackPanelItem` 是 GWT 的公开 DOM 约定（CSS class 名，属公开事实），不是从参考实现复制 preset 全文；只覆盖 R1 验收需要的 3 条。
- **aatpy 新增代码的许可**：新增 `core.js` / `gwt.js` / `aria.py` 为 **aatpy MIT** 自有代码（源码头注已写明）；仓库 `LICENSE` 不改，不新增第三方许可证文件，无 vendored 代码、无新依赖。参考实现仍保留在 Git 忽略的 `.cache/`，不随产品分发。

> 最后核对：v0.9.17 · 2026-12-17 · 对应 aatpy 22 命令 / 990 测试
