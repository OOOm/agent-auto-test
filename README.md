# agent-auto-test · AI 辅助 Web 端到端测试（Python 版）

<!-- AAT:STATUS:START -->
<!-- 由 tools/gen_status.py 生成，别手改；更新：python3 tools/gen_status.py -->
| 项 | 值 |
|---|---|
| 版本 | v0.10.3 |
| 命令 | 22 |
| flags | 86 |
| 断言 | 12 |
| 动作 | 10 |
| 事件 | 6 |
| 测试 | 1132 |
| 测试文件 | 30 |
| docs | 7 |
<!-- AAT:STATUS:END -->

**模型只做决策，执行全部走命令，过程可审计。** 给 AI agent（以及用它的人）一套幂等的 E2E 测试命令：探查页面取锚点 → 写清单并冻结 → 生成用例 → 执行 → 失败归因 → 出报告与交付闸门；登录（含验证码续跑）、弹窗、跨命令浏览器会话也全部由命令承接。

```
模型决定：测什么 · 用哪个锚点 · 期望什么 · 红了算谁的问题 · 这轮没测什么 · 验证码是什么
命令负责：登录与会话 · 探查 · 渲染用例 · 执行 · 归因初判 · 出报告 · 记日志
```

- 当前版本 **v0.10.3**（`python3 -m aatpy version`；**已发布**，含 v0.10.2 已发布全部内容），变更见 [`CHANGELOG.md`](CHANGELOG.md)
- 唯一实现是 **`aatpy/`**（Python 3.10+）；22 个命令全部已实现，1132 项 unittest 全绿，30 个测试文件
- 第一次用看 [`docs/09-USAGE.md`](docs/09-USAGE.md)；要改工具看 [`docs/archive/08-IMPLEMENTATION.md`](docs/archive/08-IMPLEMENTATION.md)

## 是什么

把「人工点页面做验收」变成「跑一遍、留证据、出报告」：

- **清单先行**：`plan.json` 写清测什么、期望什么、这轮不测什么；`plan lint` 用规则判，不靠自觉；`plan lock` 冻结 hash，之后改一个字都要重新确认
- **锚点制**：用例只能引用 `recon` 产出的 `anchor-<page>-<n>`，生成器把锚点渲染成 Playwright 表达式——从结构上杜绝"猜选择器"
- **会话连续**：`do` / `login` / `recon` 用同一个 `--session` 接同一个命名浏览器；出错不丢会话，弹窗可显式 `do dialog dismiss|accept`，收尾 `do close`；受支持流程不需要手工调 `@playwright/cli`
- **登录闭环**：验证码三件套 + `question.json` 续跑（不重新打开页面）；密码走 `--password-env` / `--password-stdin`，验证码与密码不落盘不进日志；已登录会话可 `login --save-only`
- **复合断言**：`assert` 可为单对象或数组；`contains` / `notContains` 无锚点断言正文；`custom` 支持 Python 与 JS（按 `language` 分流，同一个 plan 不混用）
- **证据链**：每个步骤截图 + 断言前（99）/ 断言后（101）/ 失败（100）截图、页面 console/pageerror/XHR 事件流、失败 trace，都落在 `.aat/runs/<run-id>/` 下，并跟着报告归档
- **闸门**：`report --check` 会拒掉 0 条用例、没写"这一轮没测什么"、失败用例没截图、失败没定性、`custom` 未人审的报告
- **审计链**：`.aat/logs/<runId>.jsonl` 记录命令、浏览器动作与人工介入；`browserSessionId` / `runId` 把 `login → recon → do → run` 串起来
- **决策留痕**：所有判断题（范围、定性、改计划）都落 `.aat/decisions/*.json`，带 `rationale` 与 `inputsHash`

## 给谁用

| 角色 | 用它做什么 |
|---|---|
| AI agent | 按 [`docs/09-USAGE.md`](docs/09-USAGE.md) 的顺序调命令；判断题通过 `decide` 落盘；验证码读图后回填 |
| 写用例的人 | `plan.json` 是可读的清单，改它比改生成代码安全 |
| 接手的同事 | `.aat/logs/` + `.aat/decisions/` + `test-report/` 能还原"谁、凭什么、跑了什么、用了哪个会话" |

不适合：接口测试、App、性能压测（见「已知限制」）。

## 运行前提（默认 Node 栈）

新建工程默认是 **Node 栈**（`browser.driver=cli` + `runner.kind=playwright-node`），需要：

- **Node.js ≥ 18** 与 **`@playwright/test`**：有网在项目里 `npm i -D @playwright/test`；离线用离线包（随包 `node/node_modules`，含 `@playwright/test` 与 `@playwright/cli`）
- **系统 Chrome**（或 Edge：把 `.aat/config.json` 的 `browser.channel` 改成 `msedge`）
- **Python ≥ 3.10**：核心零依赖（`requirements.txt` 为空说明，不需要 pip 装第三方包）

**执行器支持矩阵**：只有 Node 栈（`runner.kind=playwright-node` + `browser.driver=cli`）。pytest 执行器栈已彻底移除，不再支持；`runner.kind=pytest` / `browser.driver=pytest` 会被拒绝。

pytest 执行器栈已移除：不再需要 `requirements-pytest.txt` / 离线 Python wheels / `install-python.cmd`。

## 30 秒上手

```bash
# 1) 环境自检（doctor 按 runner.kind × browser.driver 报缺件：默认 Node 栈查 Node + @playwright/test + @playwright/cli）
python3 -m aatpy doctor              # exit 3 = 环境不满足，停下来问人
```

```bash
# 2) 建一个测试工程（当前目录下新建 my-e2e/；默认 Node 栈：browser.driver=cli + runner.kind=playwright-node）
python3 -m aatpy init --dir my-e2e
cd my-e2e
```

```bash
# 3) 需要登录：先登录（验证码问人一次，同会话续跑），再探查 → 写 plan → 执行 → 报告
python3 -m aatpy login --url https://uat.example.com/#/login --session login \
  --user-selector '#user' --user test01 --password-selector '#pwd' --password-env AAT_LOGIN_PASSWORD \
  --captcha-selector '#captchaImg' --captcha-input '#captcha' --submit '#loginBtn' --save auth-state.json
# → exit 4 + .aat/login/captcha.png：读图后同会话续跑（不重新开页）
python3 -m aatpy login --session login --captcha 1870 --save auth-state.json
python3 -m aatpy recon --url https://uat.example.com/order/list --session login --name order-list
# 把 plan.example.json 改成 plan.json，写清 steps 与 assert（可为数组 / contains / custom）
python3 -m aatpy plan lint && python3 -m aatpy plan lock
python3 -m aatpy pipeline --check    # gen → verify → run → [triage] → report --html
```

`pipeline` 里已包含 `gen / verify / run / triage（有失败时）/ report --html`；要单独跑某一步再用 `gen`、`run`、`report --html --check`。

自检：

```bash
python3 tools/check.py           # 语法编译 + 全部 unittest（1132 项）
python3 tools/check_docs.py      # 文档编号/链接/过时说法 + 漂移检查（命令/参数/词表/事件/SKILL/版本）
python3 tools/check_drift.py     # 只跑漂移检查（代码 vs 契约文档/README/SKILL）
python3 tools/check_install.py   # 离线包自检（无 dist/ 时跳过）
python3 tools/check_labels.py    # 标签自检（gh 未登录时跳过）
python3 -m aatpy version         # 0.10.3 / 22 个命令
```

## 探索提速 v2（#238，已随 v0.10.3 发布）：项目清单复用 + 增量 recon + 并行 workers（含残差收口 ATO-2026-029）

- **A · 项目级探索清单 `.aat/pages.json`**：任意 `recon --from-pages <file>` 把页面行（`name`/`url`/`targets`/`needsRecon` + 用户额外字段）按 `name` upsert 进 `.aat/pages.json`（已有行保序、新行追加、稀疏文件只更新/只运行列出的行）；下次直接 `--from-pages .aat/pages.json` 复用。CLI `--only-text` 原文/auth-state 不进清单；普通 pages 文件的既有输出/facts/审计不变；坏/空/非普通文件/符号链接清单沿既有 `content.pages-missing`/`content.no-pages` 且不覆盖。**残差收口**：`.aat/pages.json`/`.aat/pages.key`/`.aat/pages.lock` 0600（POSIX；既有更严且 owner 可读如 0400 保留；0000 等收紧 0600）、原子写（临时文件+`os.replace`+清理 `.pages-*.tmp`）、`.aat` 目录/清单/密钥/锁符号链接拒绝（限 `--from-pages` pages 状态文件；默认日志/单 URL 不在内）、`.aat/pages.lock` 跨进程锁串行化清单读取→合并→写回（**项目清单输入的读取也在锁内**；并发 recon 不丢行/不坏 JSON）；含疑似凭据（`redact_url`/`redact_text` 会改写）的 URL/targets 行**不落清单**（仍运行；stderr 警告不回显值；按最终生效行判定，旧凭据行被同名干净行替换不误删；写回移除同名旧行；项目清单凭据行强制运行——即使 `needsRecon:false`——并移除）。
- **B · 增量 recon（仅输入是 `.aat/pages.json` 时默认）**：未变页且行指纹 + facts 的 `collectedAt`/脱敏 URL/`anchorDigest` 一致 → `status:"skipped", reason:"unchanged"` + `reusedFrom`/`anchors`/`anchorDigest`/`collectedAt`，不启浏览器/不校验或注入 auth/无 `browser.session`（既有 auth 过期预警仍可能读取现有文件）；url/targets/CLI `--only-text`/aria 变化、facts 缺失/旧字段/摘要不符、`needsRecon:true` 必重探；`needsRecon:false` 仍跳过。**指纹升级（ATO-2026-029）**：项目密钥 HMAC-SHA256（`.aat/pages.key` 32 字节/0600，不写清单/不进资产；旧 `sha256:` 指纹/旧或缺失 key 一次重探）+ **auth-state 文件内容摘要 + 过期状态（ok/expiring/expired/unreadable）+ base session 名**：auth 内容变化/增删 auth/session 名变化必重探；`expired`/`unreadable` **永不复用**；`expiring`（24h 内未过期）指纹一致可复用；全跳过短路不注入 auth，但 auth 配置/状态变化会先重探（auth 文件缺失/坏按既有 `env.auth-state-*` 失败，不再静默 all-skip）。**边界**：`unchanged` 是本地清单 + facts 摘要自洽，不是线上 DOM/JS 改版检测；强制重探把行 `needsRecon` 设为 `true`；预登录会话登录/登出在浏览器外不可观测（仅 session 名入指纹）。无 `filtered` 跳过原因。
- **C · 并行 workers**：`recon --from-pages <file> --workers <n>`（默认 1；仅 `--from-pages`；非法值/单 `--url` 配 workers/派生会话名超 64 字符 → `usage.bad-value`，fix 按来源提示 `--session` 或 `browser.cliSession`）。`workers=1`（或只有 1 个可执行页）与既有串行路径输出/facts/CLI 调用一致；`n>1` 有效 worker = min(n, 可执行页数)，按输入顺序轮询分配 slot，**同一 slot 的页面串行驱动同一会话、不同 slot 并行**；worker 0 复用 base 会话、其余 **`base-aat-w2`/`base-aat-w3`…**，独立 CLI 会话/page 状态与 `browser.session`、`browserSession`，单页失败隔离，`pages[]`/`errors[]` 按输入顺序、exit/summary 同义，Logger 加锁 seq 连续；auth 整批加载一次、每 worker 注入（并行推荐 `--auth-state`）。`browser.cli` 字符串或参数数组都注入 `-s=<session>`（配置里已显式含 `-s=`/`--session` 则以配置为准、不重复注入；硬编码会令并行 worker 共用会话）；CLI 子进程 cwd=项目根（`.playwright/cli.config.json`/workspace/session 与 `--cwd` 对齐）。
- **真实 Chrome 验证（ATO-2026-029）**：macOS 本机 + 系统 Chrome + `@playwright/cli 0.1.26` + 本地演示站真跑通过（最近一次 `Ran 2 tests in 43.818s OK`：workers=2 真实独立会话/顺序——真实 daemon 出现 `default.session` 与 `default-aat-w2.session` 且逐页标题来自真实页面、`--auth-state` 双 worker 注入、unchanged 第二次无 `browser.session`/页面动作、auth 变化/过期重探、挂起页 `env.cli-timeout` 隔离 exit 3）；opt-in 测试 `AAT_REAL_CHROME_SMOKE=1 AAT_REAL_CLI=... RealChromeReconSmokeTest`（默认/CI skip）。Windows/Edge/真实公司站点/SSO 仍 T14；线上 DOM 改版检测仍不是本机制的能力。
- **不做 / 边界**：不改 `plan_hash`/lock/`anchorDigest` 语义；不自动改 plan/lock；不新增 LLM/依赖/命令/动作/断言/事件/错误码；并行不扩到 login/do/smoke/run；#141/O4/线上页面指纹仍延后。详见 [`docs/09-USAGE.md`](docs/09-USAGE.md)「探索提速 v2」与 [`docs/06-ROADMAP.md`](docs/06-ROADMAP.md)。

## 0.9.13 实测三坑修复（v0.9.14 / #163）

- **F1 批量 recon 弹窗 + 会话**：CLI 驱动 `open`/`state-apply` 后自动 `dialog-dismiss`；`is_open`/`current_url`、state-apply 的 run-code 步骤、`collect`/title 被 alert 挡（`run-code is blocked by an open … dialog`）→ dismiss 一次 + 重试一次（`run_code` 默认 opt-in，`do click/fill` 不会悄悄吞弹窗；pytest 驱动不动）。`--from-pages` 示例统一带 `--session <已登录会话>`（如 `--session login`；`default` ≠ `login`），自动 dismiss 是兜底，复用已登录会话仍是最稳路径。
- **F2 assets 源路径允许相对 `..`**：`sources/index.json` 的 `inputs[].path` 与 `_meta.sources[].path` 允许 `../../x.xlsx`、`a/../b.xlsx`、`..\..\x.xlsx` 这类相对路径（来源元数据、绑定靠 `sha256`；不归一/不改写 index）；仍拒绝对路径 `/…`、`C:…`、UNC `\\…`（收紧：旧规则漏网的 UNC/单反斜杠根也拒）。`export → verify → import → session new --from-assets` 全通。
- **F3 `--profile batch-smoke`**：`aatpy session new --name <任务> --profile batch-smoke` / `aatpy init --profile batch-smoke` 一次写好 `runner.options.tracing="off"` + `workers=1`（避开本机 safe-delete 钩子 trace 清理假红；可与 `--base-url` 同用）；不给 `--profile` 时 config 逐字节不变（v0.9.14 当时；v0.9.19 起默认已安全，见顶部新节）；非法/缺值/`--from-assets` 冲突/`session adopt --profile` → `usage.bad-value`（exit 2，不建目录）；只影响默认 Node 执行器（pytest 栈的 tracing 仍由 pytest.ini 决定）。
- v0.9.14 为候选版本号（后并入 v0.9.15 发布）；无新命令/错误码/事件/动作/断言/依赖（flags 81 → 83，测试 845 → 871）。

## 测试资源新鲜度（v0.9.15 / #168）

只说「快照对账」，不说「新鲜度保证」：摘要相等只说明被引用锚点的 `{id: locator}` 没变，**不**证明线上页面没变（页面可能改版而 locator 字符串仍相同 → 锚点腐化仍可能）。

- **A · `plan lock` 绑 facts 锚点摘要**：lock 增 `anchorDigest`/`anchorCount`（被引用锚点去重后的 `{id: locator}` 规范 JSON sha256，与 `_meta.pages` / `facts.anchorDigest` 同算法；`hash` 仍只算 plan、语义不变；无锚点或 facts 为空不写、不绑定）；lock 后重采且被引用锚点 locator 变 → `plan lint` 新 plan 级规则 `anchor.stale`（`caseId=null`；`anchor.unknown` 优先、`lock.hash != plan_hash` 不判、旧/畸形 lock 跳过、旧 facts 照常现算）；`gen` 新错误 `content.anchor-stale`（写生成物前拦、`--dry-run` 同样、不写 `tests/` 与 `.aat/gen.json`）；`plan lock` 可重新 lock 刷新摘要（**不会被这条卡死**）。
- **B · facts 带采集信息**：三入口（CLI 单页 / `--from-pages` 批量 / pytest 驱动）的 facts 都带 `collectedAt`（ISO8601 带本地时区偏移、秒精度）与 `anchorDigest`（写入 anchors 的摘要；`--only-text` 按保留锚点、0 锚点也写、`--no-log` 也写）；旧 facts 可缺字段；`collectedAt` 不参与判定；A 的比对按当前 anchors 现算、不读存储值。
- **C · Excel 源 sha 过期提示（非阻断，exit 0）**：`ingest` 覆盖旧 index 前对比旧 `inputs[].sha256` 与当前磁盘源文件（相对 root 解析、含 `..`；缺文件/坏 index 静默跳过）→ stderr `Excel 已变更，请重新 ingest` + JSON `staleInputs` + render 一行（本次 ingest 刷新 index）；`gen` 对比当前 index 与 `.aat/assets-meta.json` 的 `sources` → stderr/render `资产/plan 可能过期…重新导出资产` + JSON `warnings:[{code:"sources-stale",paths}]`（无 meta 不提示、不读 Excel、`--dry-run` 同样）。
- **E · `assets verify` 只自洽校验**：JSON additive `freshness:"not-checked"`，文本/README 写明「仅自洽校验——不对比线上页面、不读取源 Excel、不检测过期」；不比较调用方项目 index；`export`/`import` 不加 `freshness`；`aatpy verify`（顶层）不改。
- **不做 / residual**：D `--require-fresh` 闸门（无新 flag）；页面指纹/稳定锚点（#146-P1b）；按时间判过期；`anchor.stale` 不定位具体 case/锚点；旧 lock 不迁移（下次 `plan lock` 才绑定）；C2 只在有 `.aat/assets-meta.json` 的会话提示。命令 22 / flags 83 / 断言 11 / 动作 9 / 事件 6 不变；新增 lint 规则 `anchor.stale` / 错误码 `content.anchor-stale` / warning `sources-stale`；测试 871 → 908（26 文件）；无新依赖；不发版/无 tag。

## 截图证据与判定一致（v0.9.16 / #176）

Mission ATO-2026-018。三处已确认缺口：成功用例最后一张截图固定是「断言前」、`minRows` 只数 `table tbody tr` 不排空态占位行、`plan draft` 抽了 `minRows` 不补「暂无数据」防护。命令 22 / flags 83 / 断言 11 / 动作 9 / 事件 6 **不变**；无新依赖；测试 908 → 943（26 文件）；**0.9.16 已并入 v0.9.17 发布**。

- **A · 断言后截图**：两渲染器在**全部断言通过之后**（`try` 内、断言后）追加一张 `shot(page, caseId, 101, "断言后：全部断言通过")`；每条通过用例恰好一次；**99=断言前、100=失败语义不变**；失败用例仍只有 99+100（动作就抛错时只有 100），没有 101。报告把 101 显示为「断言后」（`summary.md` / `report.html` / `report-share.html`；xlsx 证据索引仍是 step 数字 + label；100 仍「第 100 步 · 失败」）；顺序按 `shotIndex`（执行序）不按文件名字典序；`report --check` **不加规则**（通过用例只有 99 的旧 run 照常通过）；旧生成物重跑 `aatpy gen` 即得 101（不用改 plan / 不用重新 lock）。代价：每条通过用例多一次 `shot()`（最长约 3 s 等待预算 + 截图，`evidence.shotWaitMs=0` 可关等待）。
- **B · `minRows` 只数数据行**：两渲染器共用 `MIN_ROWS_SELECTOR`（`gen.py` 单一来源）= `table tbody tr:not(.ant-table-placeholder):not(.ant-table-measure-row):not(.el-table__empty-row):not(.v-data-table__empty-wrapper):not(:has(td[colspan]:only-child))`；`.nth(N-1)` 作用在过滤后的数据行上；`rowCount` **不变**。排除已知占位/测量行 + 单格 `td[colspan]` 行；正常多列/单列/`rowspan`/多格 `colspan` 数据行仍计入；单格 `td[colspan]` 的合法数据行（合计/合并/分组）会被排除（偏保守，用 `custom`）；未列出的组件多格空态仍可能被数（用 `custom`）。测试含静态选择器断言 + 真实 Chromium 合成 DOM 矩阵（缺 node/node_modules/Chrome 时 skip）。
- **C · `plan draft` 默认空态防护**：`draft_asserts` 从「至少 N 条数据行」抽到 `minRows` 且 `expected` 原文没提「暂无数据」→ 紧跟 `minRows` 补 `notContains "暂无数据"`（仍 `draft:true`，可改/删）；原文提到「暂无数据」不补/不重复/不自相矛盾；`至少 0 条` 不抽不补。**只做 draft**：`plan lint` 不加规则/warnings，`plan fill` 不改（仍按旧 `expected_to_assert` 重写 `assert`——要保留 draft 断言数组就别用 fill 覆盖）；`plan_hash`/lock 语义不变。
- **D · 文档/计数/资产**：docs/01、02、03、06、09、13 + README + CHANGELOG + 内嵌 SKILL_MD 写清 99/100/101 截图时机、`minRows` 数据行口径与边界、draft 自动补与 `plan fill` 边界；版本 0.9.16（已并入 v0.9.17 发布）；docs/assets 由 `render_arch.py` 重生成。
- **不做 / residual**：不判定 CASE-03 / CASE-13 当时最终态（0.9.13 run 无断言后截图，不追溯、不重跑真实环境）；旧 run / 旧生成物不迁移、不补 101；`report --check` 不要求 101；`minRows` 不是空态检测器；`plan fill` 不改；0.9.16 当时为候选，已并入 v0.9.17 发布；`rowCount` 不改。

## v0.9.19 / #189 · 0.9.17 OCR 切换实测反馈收口（2026-12-23 已发布）

Mission ATO-2026-021（issue #189；**2026-12-23 已发布**；PR #190 → `1d641a2`；tag `v0.9.19` + GitHub Release + 离线包 `agent-auto-test-v0.9.19-python-3.12-win_amd64.zip`（53,839,386 bytes / 51.3 MB / sha256 `23085d3de707ef830a7e193f8409af6586b1b1c9e4635fc9a837260651ff0ec9`；`check_dist` OK / `check_install` OK；Windows 真机/Device Guard 未验证，T14））。**R1 四项 + R2 两项纯文档**：新工程默认安全档（`init`/`session new` 模板写 `runner.options: {"tracing":"off","workers":1}`；`DEFAULTS`/`config_ts` 缺省不变，旧 config 逐字节兼容）＋ `run` 命中 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` / `Tearing down … exceeded` 时 results 顶层与 `--json` data additive `hints`、render `提示：`、`triage.teardown-timeout.why` 补修法（`doctor` 不探测）；`steps[].nth` / `asserts[].nth`（1-based；6 个带锚点动作 + visible/hidden/text/value；count/rowCount 不接受；两栈 `.nth(n-1)`）；新断言 `inputValueContains`（无锚点、整页 `input, textarea, select` 的 DOM `.value` 任一 includes（含可见性不过滤）、固定 5s；Node `expect.poll` / pytest `wait_for_function`；**断言 11 → 12**）；`cases[].timeoutMs`（1–3600000 整数毫秒；Node 在 `try` 前 `test.setTimeout(ms)`；pytest 只校验+stderr warning，Node-only）；R2 仅 docs：custom（Node）可用能力（`require('fs')` / `page.request` / `test.setTimeout` / `force:true` / `shot(page,id,102,…)`）与深链 warm-up 提示。**不做** P1-6/P1-7、P1-5 代码（preSteps/storage）、plan selector、recon matchCount、0.9.18 已交付项、#180/#141/#186/#187、P2。**无新命令/flag/动作/事件/错误码/依赖**；命令 22 / flags 87 / 断言 **12** / 动作 9 / 事件 6；测试 **1085 → 1126**（**28** 个测试文件不变）；docs 15 篇不变；旧 plan/config/生成物/results 默认逐字节兼容（新字段 additive）；新增 lint 规则 `step.nth` / `assert.nth` / `case.timeoutMs` / `assert.inputValueContains`。

- **交付/验证**：`python3 tools/check.py` → Ran 1126 tests / OK；`tools/check_docs.py` 0 问题（15 篇；断言 12）；`tools/check_drift.py` OK（命令 22 · 参数 87 · 断言 12 · 动作 9 · 事件 6 · SKILL 同步）；`tools/check_labels.py` 按原文（gh 未登录跳过）；docs/assets 由 `tools/render_arch.py` 重生成（0.9.19 / 22 / 1126 / 28，两次 sha 相同）。详见 `missions/ATO-2026-021/evidence/EVIDENCE-001.md`。
- **residual / follow-up**：默认安全只对新工程生效（老 config 不自愈，靠 run hint/docs 修；真实 Windows safe-delete 机器未验证）；`nth` 不做 selector、不补 matchCount；`inputValueContains` 只整页/无 scope、固定 5s、隐藏 input 也算；`cases[].timeoutMs` 仅 Node；P1-5 代码（preSteps/storage）、P1-6 force/waitStable、P1-7 「关 闭」空白归一 走 FOLLOWUP-189-A/B/C/D。

## v0.9.18 / #184 · VEHCLAIM-8591 实测反馈（2026-12-23 已发布）

Mission ATO-2026-020（issue #184；**2026-12-23 已发布**；PR #185 → `034cf73`；tag `v0.9.18` + GitHub Release + 离线包 `agent-auto-test-v0.9.18-python-3.12-win_amd64.zip`（53,829,502 bytes / 51.3 MB / sha256 `f0e81bba81d8bb35bdbc1385e53894072decafea0e88d4e8122f059521874d74`；`check_dist` OK / `check_install` OK；Windows 真机/Device Guard 未验证，T14））。老反馈里的三个痛点——证据可信度、超时/诊断失明、`do` 定位不好用——本轮做 **R1 五项 P0 + R2 四项 + R3-a/b**；**R3-c/d、P2、#180 R2–R5、#141 不做**。命令 22 / flags 83→**87** / 断言 11 / 动作 9 / 事件 6 不变，无新依赖/错误码；测试 990 → **1085**（**28** 个测试文件）。

- **R1-1 AUTH_TS 接回 evidence**：`support/auth.ts` 顶部改 `import { test as base, expect, shot } from './evidence'`（删 `@playwright/test` 的 test 导入与单独 shot 导入）→ Node 的 evidence auto fixture 在祖先链上生效；`aria.ts` 的 `./auth` 链自动继承；无 authState 生成物逐字节不变。
- **R1-2 超时/等待可配**：`steps[].waitUntil`（仅 goto：`domcontentloaded|load|networkidle`）与 `steps[].timeout`（毫秒，1–600000，8 个动作）两栈同语义渲染；`runner.options.{timeout,actionTimeout,navigationTimeout}`（**秒**、Node-only、转毫秒写 `playwright.config.ts`；缺省不写、非法 `content.config-bad`）；`run --timeout <秒>`（**Node-only**，只覆盖 test 级，`playwright test --timeout=<ms>`；pytest 栈 `usage.bad-value`）；`--help` 自动追加 `参数：<allowed_flags>` 行。
- **R1-3 error 多行 + triage**：`_error_doc` 在 `Call log:` 出现时 additive `detail`（≤2000）/`callLog`（≤30 行/≤1500 字）；新规则 `test-timeout`(A .4) / `test-timeout-env`(C .3) / `locator-timeout`(A .8)；`timeout-no-network` 的 why 去掉「没有请求记录」；triage 用 `detail` 分类、`errorSignature` 不变。
- **R1-4 auth-state 过期预警**：新 `aatpy/core/auth_expiry.py`（JWT exp 解析、最早到期、24h 阈值）；`login` 的 state.json additive `expiresAt`（不写 token）；`run`/`recon`/`do` 在启动前对过期/临期打 stderr `warning:`（无 exp/坏数据静默；不改 exit code）。
- **R1-5 BOM**：`--from-pages` 页面清单 + `plan.load_plan`/`load_plan_lock`/`config.load_config`/`verify` 读 plan 改 `utf-8-sig`。
- **R2-1 dialog**：无弹窗 → `ok:true, handled:0, dismissed:false, accepted:false`（exit 0，不再 `env.do-failed`）；`do dialog dismiss|accept --all` 循环排空（上限 20 / `truncated`）；被挡错误的 `dialogType`/`dialogMessage` 进 audit/explore；`ACTION_FIELDS` 增 `handled`/`dialogType`/`dialogMessage`。
- **R2-2 截图 url/title + 空白识别**：`EVIDENCE_VERSION` 1→2；shot index additive `url`(脱敏)/`title`/`textLength`/`visibleElements`/`blank`/`warnings:["shot-blank"]`（严格 `textLength==0 && visibleElements==0`；evaluate 失败不标）；`shotIndex` 透传 + scrub；report md 空行后缀，不改 `report --check`。
- **R2-3 SKILL / `--help` 对齐**：SKILL_MD 改 `decide --kind scope --file .aat/scope.json --json`（平铺字段 + rationale≥20 字 + `scope.example.json`）、新 flag/超时/过期/空白说明；`check_drift` 新 token（flags 87）。
- **R2-4 triage traceHint**：`tracing=="off"` 且超时类规则命中 → additive 顶层 `traceHint{code:"trace-off",cases,message}`；render 打印 `提示：…`；其它情况无该键。
- **R3-a/b `do`**：`do click/fill --selector/--nth`（1-based；selector 与文字/标签互斥；其它动作拒）；`do snapshot` 每节点 7 个新字段（href 脱敏）；`do fill` 回读 `actual`/`valueMatched`（只 stdout data，不落 audit/explore）。
- **不做 / residual / follow-up**：R3-c（plan 变量/custom step/凭据 warning）与 R3-d（遮挡快速诊断）留 follow-up（FOLLOWUP-184-A/B）；P2 全不做。test 级超时仅 Node（pytest 用 step 级）；`--timeout` 与子进程 `env.node-timeout` 是两个旋钮；`blank` 判定保守；JWT 仅覆盖三类存储里的标准 JWT；`detail`/`callLog` 已 scrub；dialog 文案只在被挡错误里可得；`fill actual` 只进 stdout（调用方存整个 stdout 需知）；`networkidle` 只对 goto 两种写法豁免。v0.9.18 已发布（2026-12-23）。

## 语义适配层（v0.9.17 / #180 R1）

Mission ATO-2026-019（issue #180 **只做 R1**；R2–R5 / #141 不做）。老系统页面里「看起来能点但没有 role」的 div/span 按钮、下拉项进不了锚点：默认关闭的 `browser.aria` 让页面脚本执行前补上 `role`，`getByRole` 才能定位。**默认不开启时旧 config / facts / 生成物 / 行为逐字节不变；命令 22 / flags 83 / 断言 11 / 动作 9 / 事件 6 不变；无新错误码/依赖；测试 943 → 990 项（当时 27 个文件）；0.9.17 已发布。**

- **配置（opt-in，无新 CLI flag）**：`.aat/config.json` 的 `browser.aria` 精确形状 `{"enabled": true, "presets": ["gwt"]}`；缺省 / `null` / `enabled:false` = 关；`enabled` 只接受 JSON bool；`presets` 当前只支持 `"gwt"`（数组、按首次出现去重；`enabled:true, presets:[]` = 只核心规则）。只要 `browser.aria` 是对象就做结构校验，类型错 / 未知 preset / 未知键 → 既有 `content.config-bad`（exit 1，字段路径，不回显 config）；不写进 `DEFAULTS`；`run`/`verify`/`doctor` 不读，改配置要重跑 `gen`。
- **补丁（自写最小 core + gwt preset）**：`aatpy/templates/aria/core.js` 只给原本没有 role 的可见控件加 `role`（button/listbox/option）与 `data-aat-aria-patched="1"`——**不写 aria-label**、不改文字/class/style/事件/结构，名字一律取现有可访问名（空名不转正）；带共享守卫（已有 role/原生元素/含子交互/aria-hidden/不可见/表格 cursor-only 等跳过）与 MutationObserver childList 重扫；**核心零站点类名**。`presets/gwt.js` 仅 3 条 selector：`.gwt-FilterPopupPanel`→`listbox`、`.gwt-FilterPopupPanel .gwt-Label`→`option`、`.gwt-StackPanelItem`→`button`（参考实现无上游 LICENSE：只借鉴思想、clean-room 自写，来源/许可边界见 docs/14）。
- **recon / gen 同注入**：`aria_init_script(config)` 把 preset(s) 在前、core 在后拼成**一个字符串**（不依赖多次 addInitScript 的未定义顺序），`recon` **一次** `addInitScript` 全帧注入——CLI 在既有 open/auth 成功后注册并再 `goto` 一次（已有 page 也重载；会话持续生效，`do close` 清）；pytest 无 auth 在 `new_page` 后、有 auth 在 context init 后 `goto` 前注入。`gen` 的 Node 生成 `support/aria.ts`（auto fixture，spec 改 import `../support/aria`；与 authState 组合继承 `./auth`）、pytest 生成 `support/aria.py`（autouse fixture + 测试 import `aat_aria_patch`），两栈内嵌**同一字符串**；默认关不新生成文件/不改 import。
- **`semanticSource`**：`COLLECT_JS` 节点多内存布尔 `ariaPatched`（选择器不扩）；仅 recon 本次启用时 anchor 在 `stability` 后写 `semanticSource: "native" | "patched"`（按元素 marker 判定；关闭时 facts 无此键）；`anchor.id`/`anchorDigest` 仍只取 `{id: locator}`，语义来源不进摘要；补丁后 locator 变 → `anchor.stale`/`content.anchor-stale` 照常。
- **边界 / residual**：启发式 opt-in 可能误伤/漏检；无 name 不转正、不补 label（规则 A/C）、不监属性变化/不刷新文案；全帧注入但 `COLLECT_JS` 仍只主文档（无 frame anchor/frameLocator，R4 不做）；CLI 启用多一次导航；页面自带 marker 可能误判 patched；真实 GWT 站点未验收（离线 GWT-style fixture + 合成 DOM 真 Chromium 矩阵；缺环境 skip）；已发布 v0.9.17（tag + GitHub Release + 离线包）。详见 [docs/09](docs/09-USAGE.md) 与 [docs/14](docs/archive/14-ARIA-PATCH-BENCHMARK.md)。

## 资产目录与运行对比（v0.9.13 / #146）

- **资产导出/导入/校验（第 22 命令 `assets`）**：`aatpy assets export --to <dir>` 只导出白名单（`plan.json`、`.aat/config.json`、`.aat/plan.lock.json`、`.aat/decisions/<scope>.json`、可选 `.aat/sources/{cases,manual,index}.json`、`.aat/facts/*.json` + 生成的 `README.md`/`_meta.json`）；**不含登录态（auth-state/login）、runs/logs/explore/questions/evidence/test-report、截图 PNG、tests/support/node_modules**；`browser.authState` 导出时剔除 + warning；允许内容/资产目录出现凭据 → `content.asset-credential`（不回显值）；目标必须不存在或空（无 `--force`、不覆盖/不删）；先完整校验再临时目录落盘 + rename。
- **摘要/绑定**：`sources.columns` 整棵子树合法（`expected`/`steps` 等列名键放行、值仍做凭据扫描）；源 `.aat`/plan/config/lock 符号链接也拒；资产 `.aat/decisions/` 仅允许 `_meta.scopeDecision` 一个文件；`sha256-manifest-v1`（内容文件排除 README/_meta；config 规范 JSON、其余原样字节）；`_meta.sources` 绑定 `.aat/sources/index.json inputs[].sha256`；`_meta.pages` 按 facts 锚点 `{id: locator}` sha256（导出时计算；过滤 facts 按保留锚点）；lock 原样带入、保留 `lockedAt`、不重算/不自动 lock（导出要求已 lock + scope + `lock.hash==plan_hash(plan)`）；`assets verify --from <dir>` 只读校验；`assets import --from <dir> [--into <dir>]` 导入到空目录/不存在目标或仅含 `.aat/logs` 的项目根（保留 logs）；`gen` 对 `.aat/assets-meta.json` 已有页失配/缺失拦截、新页 fresh 允许、旧会话无 meta 不变。
- **`session new --from-assets <dir>`**：先完整校验资产再建会话；`--name` 可省（默认资产目录名去 `.assets`）；`--base-url` 与 `--from-assets` 互斥（baseUrl 来自资产 config）；`--dir`/目标不得位于资产目录内（`content.asset-target-invalid`，mkdir 前拒；`session adopt --from-assets` 不支持）；`session.json` 增 `assetSource{assetDir,assetDigest,importedAt,pages}`；`--from-assets` 错误/资产字段用相对路径（成功 JSON 既有 `path`/`sessionsRoot` 可绝对，兼容例外；`--dir` argv 打码）；**资产不含登录态，仍需按既有流程 `aatpy login`**。
- **来源（provenance）**：`run`（Node/pytest/smoke/pipeline/`--no-log`）写 results additive `provenance{mode:fresh|from-assets|mixed, assetDigest, importedAt, freshReconPages}`；旧 results 无 provenance 不改写、旧报告 md/html/xlsx/standalone/json 逐字节不变；新 run 报告增来源行（`fresh` / `from-assets · 资产 sha256:…` / `mixed · 资产 sha256:… · 新增/变化页：…`；覆盖范围声明，非质量标签），`report --json` 增 `provenance`。
- **运行对比 `report --compare <baseRunId>`**：独立 `test-report/compare.md` + `--json` `comparePath`/`compare`；默认 summary/html/xlsx/standalone 逐字节不变；差异不失败（`--check` 仍只看当前 problems）；缺/坏 run → `content.run-not-found`/`content.run-bad-json`；只输出状态迁移（fixed/regressed/new/removed/unchanged/changed）/汇总/来源/collectError 布尔，不含原始 error/stderr/title/凭据；不传 `--compare` 不写/不删旧 compare.md。
- **rest/延后**：多环境 `--env`、页面指纹、压缩/大产物、截图入资产、稳定派生 anchor ID、compare 进 HTML/xlsx 延后（`ingest`/`gen` 的过期提示与 `assets verify` 自洽文案已由 0.9.15 / #168 补上，见上节）；O4/默认不开窗、#141 prepare-lite 不做；开发时版本保持 0.9.12，随 **v0.9.13** 发布并入（见 CHANGELOG）。

## 探索加速（v0.9.13 / #140）

- **批量 recon（O1）**：`aatpy recon --from-pages pages.json [--only-text "查询,新增"]` 一次串行探查多页（`pages.json` 为数组或 `{"pages":[...]}`，兼容 `smoke --pages` 的 `url`/`title`/`targets`/`needsRecon` 只读字段）；相对 URL 用 `baseUrl`；重名 fail-fast；`needsRecon:false` 跳过；整批一个 `browser.session`、auth 只加载一次；输出 `pages[]`/`summary`/`errors[]`；成功/全跳过 exit 0，任一失败 exit 3 且 `--json` 仍输出 aggregate；失败/跳过不写不覆盖旧 facts；单 `--url` 旧行为/输出/facts 不变。
- **锚点按文案过滤（O2）**：`--only-text`（`,`/`，`；空白归一、拉丁 casefold、CJK 原样、OR）或页面 `targets`（CLI 显式覆盖）；dedupe 后按 anchor `name`（截 40 字）子串匹配，保留原 ID/顺序/空号；facts 增加 `filter{targets,before,kept,dropped,source}` 与必要 `warnings`（0 匹配写 0 锚点 facts + `filter-no-match` + exit 0；>10 只 warning 不截断）；**没有 `--targets` CLI**；targets 脱敏入库、不进 audit/log（`--only-text` argv 打码）。
- **无锚点快路径（O3）**：`url`/`contains`/`notContains`/`minRows`/`custom` 与 `goto`/`waitForResponse` 不需要锚点；只有 case 全部步骤/断言都无锚点时才能 0 次 recon 直接 `plan lint → lock → gen → run`；其余仍需 recon（不会自动跳过；`plan draft` 仍 `draft:true`）；`smoke --pages` 适合无 plan 批量冒烟。
- **pytest `--headed`（O5）**：`run --headed` / `runner.options.headed` / `smoke --headed` 在 `runner.kind=pytest` 下真正传 `--headed`（追加末尾；`--no-ask` 优先）；非 headed pytest 命令逐字节不变；Node/`--workers`/`--trace` 不变；真桌面窗口属 T14。
- **residual**：O4（snapshot 与 recon 合并）/探索默认不开窗、#141 prepare-lite、#146 assets 目录另行排期；不做多页 JS/单次跨页 collect；并行 worker 已由 #238 交付；不改 plan/results/facts 既有契约；详见 [`docs/06-ROADMAP.md`](docs/06-ROADMAP.md)。

## 命令一览（22 个）

| 命令 | 一句话 | 关键参数 | 退出码 |
|---|---|---|---|
| `version` | 版本与已实现命令 | — | 0 |
| `doctor` | 环境自检（按 `runner.kind` × `browser.driver` 的探针矩阵） | — | 3 = 有阻塞项 |
| `ingest` | 解析 Excel 用例与 Word 手册 | `--source <目录\|单个文件>` `--probe` `--out <目录>` | 1 = 一条用例都没解析出来 |
| `plan` | `draft` / `fill` / `lint` / `lock` | 子命令，无 flag | 1 = 有违规 / 缺前置 |
| `gen` | 由 plan + facts 生成用例（pytest 或 Node） | `--dry-run` `--force` | 1 = 缺 plan/facts 或断言不支持 |
| `verify` | 生成物手改检测 + 禁用写法检查 | — | 1 = 有违规 |
| `run` | 执行用例并归一结果 | `--smoke` `--run <run-id>` `--headed` `--no-ask` | 1 = 有用例失败；3 = 环境不满足 |
| `triage` | 失败归因：规则初判 + 合并决策 | `--run <run-id>` `--apply` | 1 = `--apply` 后仍有未定性 |
| `decide` | 落一条决策（唯一写入口） | `--kind` `--file` `--run` | 2 = 决策字段不合法 |
| `report` | 渲染报告 + 交付闸门 + 独立运行对比 | `--html` `--xlsx` `--standalone` `--check` `--run <run-id>` `--compare <baseRunId>` | 1 = `--check` 不过 / compare 缺或坏 run（content 1）；2 = 用法 |
| `pipeline` | 一条命令跑完 gen → verify → run → [triage] → report | `--smoke` `--check` | 1 = 有失败或闸门不过 |
| `recon` | 探查页面，产出锚点事实卡（单 URL 或 `--from-pages` 批量；#238 `.aat/pages.json` 项目清单增量复用 + `--workers` 并行；推荐 `--session <已登录会话>`；CLI 弹窗自动 dismiss+重试；`--only-text`/页面 `targets` 按文案过滤；支持 `--auth-state` / `browser.authState`） | `--url <url>` `--name <page>` `--from-pages <file>` `--only-text <文案,...>` `--workers <n>` `--session <名>` `--auth-state <文件>` `--headed` | 3 = 缺驱动 / 打不开页面 / 登录态缺失 / 批量有失败页；2 = 用法/重名/URL/清单/`--only-text`/`--workers` |
| `log` | 查审计日志 | `list [--session <名\|id>]` / `show <run-id>` / `decisions [--kind k]` | 1 = run-id 不存在 |
| `replay` | 回放某次运行的 trace | `[run-id]` `--case` `--list` `--print` | 1 = 没有 trace |
| `init` | 初始化测试工程 | `--dir <目录>` `--force` `--profile batch-smoke` | 1 = 已有工程；2 = 位置参数 / `--profile` 非法 |
| `session` | 工作目录会话（多会话并行；`--from-assets` 从资产包建；`--profile batch-smoke` 写 tracing off + workers 1） | `new [--name <任务>]` / `adopt --name <任务>` `--dir <sessions 根>` `--base-url` `--from-assets <dir>` `--profile batch-smoke` | 1 = 目录已存在 / 资产错误；2 = 用法/`--base-url` 冲突 / `--profile` 非法 |
| `install` | 装到 skills 目录 | `--dsh` / `--codebuddy` / `--to <目录>` `--name` `--with-venv` `--force` | 1 = 已存在且没 `--force` |
| `do` | 探索动作（9 个动作，跨命令续用浏览器会话） | `goto\|attach\|click\|fill\|press\|shot\|snapshot\|dialog\|close` `--session <名>` `--headed` `--url <url>` | 2 = 用法；3 = 动作/会话失败 |
| `login` | 登录：验证码续跑 / 密码安全 / --save-only | `--url` `--session` `--save` `--password-env`/`--password-stdin`/`--password` `--captcha-selector`/`--captcha-input`/`--submit`/`--captcha` `--save-only` … | 4 = 待验证码 / 登录超时；3 = 会话/CLI 失败 |
| `smoke` | 页面清单 → 生成用例 → 跑 → 报告 | `--pages <json>` `--from-facts <page>` `--name` `--smoke` `--headed` | 1 = 有页面失败；2 = 用法 |
| `status` | 当前进度 + 下一步 + 跑偏警告 | `--json` | 0 |
| `assets` | 用例资产目录：export / import / verify（白名单；不含登录态/运行产物） | `export --to <dir>` / `import --from <dir> [--into <dir>]` / `verify --from <dir>` | 1 = 资产/凭据/摘要/锚点/lock/目标错误；2 = 用法/子命令 |

全局参数：`--json`（stdout 单行 JSON）、`--cwd <dir>`（项目根，默认当前目录）、`--no-log`（不写审计日志）、`--help`（不带命令打印帮助；带命令只打印用法、不执行）。
每个命令**只接受上表列出的参数**：写错或未实现的 flag 会报 `usage.unknown-flag`（exit 2）并列出可用参数，不会静默忽略。
退出码语义：`0` 成功 / `1` 内容不达标（含内部异常）/ `2` 用法错误 / `3` 环境不满足 / `4` 需人工介入（`login` 的 `human.captcha-required` / `human.login-timeout`）。
参数、错误码、每个命令的完整契约见 [`docs/02-CLI-CONTRACT.md`](docs/02-CLI-CONTRACT.md)。

## 一次完整流程

```
session new ─→ doctor ─→ ingest（有 Excel 时）─→ login（需要时）─→ recon ─→ plan draft/fill
   ─→ plan lint/lock ─→ gen ─→ verify ─→ run ─→ triage ─→ decide ─→ report --check
                └────────────── pipeline：上面 gen 之后的部分一条命令跑完 ──────────────┘
```

- 两个「会话」别混：**工作目录会话** = `session new/adopt`（一次任务一个目录）；**浏览器会话** = `--session <名>` / `browser.cliSession`（默认 `default`，`do`/`login`/`recon` 共用；用完 `do close`）
- `plan` 是唯一必须人确认的关：`plan lock` 需要先落一条 `scope` 决策（开工 6 问）
- 会停下来的地方：`doctor`/`run`/`recon` 的退出码 3（环境）、`login` 的退出码 4（读验证码 / 登录超时）、`plan fill` 补不上的锚点（带标注图问人）、`report --check` 不通过
- 失败定性词表：`A` 用例/锚点 · `B` 断言/产品 · `C` 网络/环境 · `未定性`，以 `aatpy/core/triage.py` 为准

每阶段谁决策、跑什么、产物、从哪退回，见 [`docs/01-WORKFLOW.md`](docs/01-WORKFLOW.md)。

## 目录结构

```text
agent-auto-test/
├── aatpy/                    唯一实现
│   ├── __main__.py           入口：python -m aatpy
│   ├── cli/                  main（解析/分发/收口）· args · registry · commands/（22 个命令）
│   ├── core/                 领域逻辑：plan/gen/gen_node/verify/runner/node_runner/report/audit/
│   │                         anchors/clidriver/browser_session/setup_refs/triage…
│   ├── ingest/               xlsx/docx 零依赖解析（zip + XML）
│   └── templates/            evidence.py / evidence.ts（拷进项目的证据层模板）；aria/core.js + aria/presets/gwt.js
├── tests-py/                 30 个测试文件、1132 项 unittest（离线可跑，不需要浏览器）
├── docs/                     00–12 文档（本文末有地图）
├── scaffold/                 可跑的测试工程样例（demo 站点）
├── tools/                    check.py · check_docs.py · check_drift.py · check_labels.py · build_doc.py …
├── test/fixtures/svn-repo/   真实样例：Excel 用例表 + Word 手册
└── pyproject.toml            aatpy 包定义（console_scripts: aatpy）
```

离线（公司 Windows 机、无外网）用 `python3 tools/build-offline-bundle.py --python 3.12` 现场打一个包（含 13 个 Python 栈 win_amd64 wheels 与 `install-python.cmd`；`--no-node` 可不打 Node 但 `check_dist` 仍要求 13 wheels）：解压 → `install.cmd`（建 venv + 离线装 Node 栈 + 自检）→ 需要 Python 执行器时再运行包根 `install-python.cmd` → 用 `aatpy.cmd <命令>` 代替 `python3 -m aatpy`（启动器已设 `PYTHONUTF8=1`，避免 GBK 控制台乱码）。Windows 真机两序、Chrome/greenlet/Device Guard/IT 白名单、包体积尚未在本机验证（T14 手工项）。

## 已知限制

- **默认会话保持打开、不自动清理浏览器进程**：`do` / `login` / `recon` 成功与失败都不隐式关闭（这样出错后下一步能继续）；用完显式 `aatpy do close --session <名>`。
- **密码填表时的本机残余**：`--password-env` / `--password-stdin` 不进 shell 历史与审计 argv，但填表 JS 仍会经 `code` 参数传给 `@playwright/cli` 子进程，本机进程列表可见；`--password` 已弃用并打码。验证码答案同理。
- **`run` / `smoke` 执行期不接实时浏览器会话**：登录态经 `auth-state.json` 交接（Node 执行器用 `support/auth.ts` 恢复 `sessionStorage`）；执行期证据在 `.aat/runs/<runId>/`，不逐动作写 `browser.action`；准备步骤靠 `results.json.setup` 与报告「准备步骤」关联（最近准备步骤引用，不校验本轮 `browser.authState`；不代表本轮实际使用）。
- **`recon --auth-state` 两驱动都生效**：显式 `--auth-state` 优先、失败不回退 `browser.authState`；缺省/`null`/空串/纯空白视为未配置，不自动找默认文件；相对路径按项目根。CLI 复用命名会话（`--session` 仅 CLI）；pytest 自开自闭、不复用 CLI 会话，用 `new_context(storage_state=cookies+localStorage)` + `add_init_script` 恢复 sessionStorage（`--session` 被接受但不参与）。
- **auth-state 校验与错误**：文件缺失 → `env.auth-state-missing`（exit 3，消息/fix 同旧）；存在但非普通文件/不可读/空或非 UTF-8/非法 JSON/顶层非对象/schema 非法/无可注入 → `env.auth-state-bad`（exit 3，只报路径 + 固定安全原因、不写任何 facts（JSON/PNG））；`--auth-state` 无值/空/纯空白 → `usage.bad-value`（exit 2）；`browser.authState` 非字符串 → `content.config-bad`（exit 1）。CLI 驱动下坏文件/坏 flag/坏 config 是显式行为变化：坏文件此前未定义——可能落 `internal.unexpected`、裸崩、目录被误判为 `env.auth-state-missing`，或走到 CLI 注入失败；现统一为 `env.auth-state-bad`（缺失仍保持 `env.auth-state-missing`）；`--auth-state` 无值/空 → `usage.bad-value`；`browser.authState` 非字符串 → `content.config-bad`。有效/缺失/注入失败摘要/keep-open/动作顺序不变。
- **`recon --auth-state` 注入失败摘要**：CLI 的 `addCookies`/`addInitScript` 步骤只给摘要、`open`/`goto` 只留清洗后的 URL/错误、超时只报子命令名；pytest 的 `new_context(storage_state)` 失败给 `env.auth-state-bad` 固定安全摘要（`原文已隐去`）、`add_init_script(sessionStorage)` 失败给 `env.browser-launch` 固定安全摘要，`launch`/`new_page`/`goto`/`collect`/`shot` 用 auth-state 值 + URL 凭据清洗；排障看步骤名、错误码与 `doctor`。**非注入步骤**（`launch`/`new_page`/`goto`/`collect`/`shot`/`close`）的清洗后文本不剥离脚本结构，可能保留静态 JS 关键字（如 `const stores`/`location.origin`）或 URL 形态值的裸路径片段（无已知 auth-state 值/完整 URL 凭据；见 [`docs/06-ROADMAP.md`](docs/06-ROADMAP.md) N9）；注入步骤失败只给固定安全摘要，校验错误只含 `target` + 固定 reason。
- **配置写坏会让所有命令停下**：`.aat/config.json` 不是合法 JSON（或 `browser.cliSession` 不是非空字符串）时，任何命令（含 `version` / `log`）都报 `content.config-bad`（exit 1）——配置在读日志之前加载，所以连日志都没有。修好 JSON 或删掉它用默认值（`--no-log` 能绕过，但不建议）。
- **`--help` 打印命令的 name/summary/usage，并自动追加 `参数：` 行（该命令 `allowed_flags` 全量）**；参数说明以 [`docs/02-CLI-CONTRACT.md`](docs/02-CLI-CONTRACT.md) 为准。
- **离线 Python 栈（可选；T14 未真机）**：离线包随带 13 个 win_amd64 wheels（`wheels/`）与可选 `install-python.cmd`；默认 Node 栈不需要。推荐先 `install.cmd` 再 `install-python.cmd`（反向也支持）；`install-python.cmd` 离线执行 `pip install --no-index --find-links wheels -r requirements-pytest.txt`、用临时 pytest 项目跑 `doctor --json`、整文件重写 `aatpy-mode.cmd`（保留 `AATPY_NODE`）并刷新 skill 注册；`.venv` 优先、不可用时回退 `.deps`；pip 失败 exit 1 / doctor 失败 exit 3 均不改 mode/注册；`install-python.cmd`/`wheels/` 永不进 skill。**Windows 真机两序、Python doctor 7 探针、pytest/Chrome/greenlet/Device Guard/IT 白名单/包体积/版本匹配尚未在本机验证（T14 手工项，不宣称 Windows 已验证）。**
- **只覆盖 Web UI**：接口测试、App、性能压测不在范围内；不支持 `.xls`/`.doc`（97-2003 二进制），请另存为 `.xlsx`/`.docx`。
- **Windows 上未做完整实测**：离线包按 Windows 打的，第一次跑遇到环境问题请把 `doctor` 原文和窗口截图发回来；普通终端请保持 `PYTHONUTF8=1`（`aatpy.cmd` 已内置）。

## 许可与安全

- 许可：[`LICENSE`](LICENSE)（MIT）
- **凭据不进日志、不进证据、不进决策**：URL 的 userinfo（`user:pass@`）一律去掉；query 参数名命中 `token/password/pwd/secret/key/sessionid/cookie/authorization` 时值换成 `***`；字段名命中同一词表整体打码。日志、`support/evidence.py`、`decide` 落盘、`report` 复制 **events**（old-main URL 规则）、summary/HTML 标签与 `evidence/shots/index.jsonl`（N7-A）各洗一遍；`raw/` 原始报告、`test-results/` 附件、`trace.zip`、PNG、源 `shots/index.jsonl`、旧 `results.json`/旧 `.aat`、Node 原始 events 不自动脱敏（N7-B）。**URL 凭据在输出里也打码**：`--json`、stderr、explore `actions.jsonl`（含 `click.text`/`fill.label`/`press.key` 里的绝对 URL）、facts、`question.json`/`state.json`、`report` 的 summary/HTML 以及 doctor/run 的 URL 消息都按 old-main 规则脱敏；**fragment / hash 路由里的 query**（`#/home?token=...`、`#access_token=...`）同样打码；无 scheme 回显片段（`InvalidURL` 的 `secret@host`、`token=...`）由 URL 提取值清洗；非凭据参数（如 `phone=`）保留。**N7-A 已洗**：新 run `results.json` 的 `shotIndex[].label`、`report` 的 summary/HTML 标签、复制后的 `evidence/shots/index.jsonl`（旧 run 再洗；归档 index 只保留 object+字符串 label 行，语法坏行/非对象/label 非字符串或缺失行跳过；当前 run 无源 index 时旧归档 index 不自动清理，外发前重新生成或清理旧 `test-report/`）；**N7-B 保留原文**：源 `shots/index.jsonl`、旧 `results.json`/旧 `.aat`、`raw/` 报告、`test-results/`、`trace.zip`、PNG、Node 原始 events、页面正文/path/`--name`/`--save`/plan·smoke 输入/生成 `tests/` 标签（Owner-Agent 已接受，不构成 R10 豁免）；**N8 ①/③ 为 accepted residual**（old-main：相对 URL/嵌套 next 不自动结构遮罩/不递归）。
- **`auth-state.json` 内容不落日志/输出（已知值与注入步骤）**：`recon --auth-state` / `browser.authState`（CLI + pytest）的**已知** cookie/localStorage/sessionStorage 值、文件原文与注入步骤的 state/JS 不进日志、`--json`、stderr、facts；缺失保持既有消息/fix（`找不到登录态文件：{target}`，无固定 reason）；坏文件只报路径 + 固定安全原因（不含文件内容）；`state-apply` 失败/超时：CLI 的 `addCookies`/`addInitScript` 只返回**步骤摘要**、`open`/`goto` 只留清洗后的 URL/错误、超时只报子命令名；pytest 的 `new_context`/`add_init_script` 只返回固定安全摘要（`原文已隐去`），`launch`/`goto`/`collect`/`shot` 用 auth-state 值 + 完整 URL 凭据清洗；任何失败都不写/不覆盖 `.aat/facts/<page>.json`（facts JSON）；`shot` 已成功而随后 `close` 失败时 `<page>.png` 可能已写入/覆盖（无 `.json`），`shot` 自身失败也可能留下部分 PNG（未实测）；成功才写 `.json + .png`；`--no-log` 同样成立。**边界（O1 / N9）**：非注入步骤（`launch`/`new_page`/`goto`/`collect`/`shot`/`close`）的清洗后错误可能保留静态 JS 关键字或 URL 形态值的裸路径片段（R4/R10 值替换基线不剥离脚本结构；无已知值/完整 URL 凭据）；真实 Playwright 不会把注入脚本/state 传给这些步骤（T14 残差）。
- **默认 page 名 / 文件名不含凭据**：`recon` 不传 `--name` 时 `page` 只取 URL 的 hash 路由 / path 末段（userinfo、query、fragment 内 query 不参与；都没有时取 host[:port]），`do shot` 的 URL 形式名称同理；`.aat/facts` 文件名、audit、`--json` 不出现凭据。
- **登录凭据**：密码三种来源（`--password-env` / `--password-stdin` / `--password`）与验证码答案不写入 `.aat/logs/`、`.aat/explore/`、`.aat/login/question.json`、`.aat/login/state.json`、`.aat/runs/`、`test-report/`；`command.start.argv` 对 `--password*`/`--captcha*` 打码（`--password-stdin` 不误伤后续参数）；`--json` 不回显密码。`login` 的错误文本（CLI 可能回显 `run-code` JS）在写 `browser.action.error` / `--json` / stderr 前会清洗密码、验证码答案与账号（含 JSON/JS 转义形式）；`question.json` 的 `url` 经凭据脱敏。
- **`do fill` 的值**：页面收到的才是真实值；`command.start.argv`、`browser.action.error`、explore `error`、stderr、`--json` 里一律打码为 `***`（标签保留）。
- **凭据文本清洗**：CLI 错误回显 `run-code` JS 时，`login`/`recon`/`do` 的审计、explore、stderr、`--json` 统一清洗已知敏感值与 URL 凭据；`login` 的 `is not open` 判定使用原始 CLI 文本（账号 `open`、密码 `not open` 不会误分类）。
- **仍然不要给密码**：`--user`（账号）、手机号、业务字段按 DECISION-003 默认保留；`ingest` 的 `unmappedValues` 也会把未识别列业务值落进 `.aat/sources/`。开工 6 问里的"怎么登录"只收账号，登录由人在浏览器/环境变量给一次。
- **业务数据仍可能落盘（N7 已收窄 + N7-B 保留；Owner-Agent 已接受，不构成 R10 豁免）**：N7-A 已洗新 run `results.json` 的 `shotIndex[].label`、`report` 的 summary/HTML 标签与复制后的 `test-report/evidence/shots/index.jsonl`（旧 run 再洗；只保留 object+字符串 label 行，语法坏行/非对象/label 非字符串或缺失行跳过；当前 run 无源 index 时旧归档 index 不自动清理，外发前重新生成或清理旧 `test-report/`）。仍保留原文：页面正文、URL path、用户显式 plan/smoke/`--name`/`--save` 与生成 `tests/` 标签、源 `shots/index.jsonl`、旧 `results.json`/旧 `.aat`、`raw/`、`test-results/`、`trace.zip`、PNG、Node 原始 events；`report` 只再洗复制的 events（old-main URL 规则）、summary/HTML、labels/evidence index；不迁移旧 `.aat`。`.aat/` 与 `test-report/` 已进 `.gitignore`，但外发（发群、提工单、共享盘）前必须自己审一遍，或开 `guards.redactLogs: true` 收紧日志。
- **安全扫尾（`docs/06` N8；final fallback：①/③ 降级 accepted residual；②/④/⑤ 保留 accepted residual）**：**① 相对 URL residual（old-main）**：自由文本/相对 URL（`/path?token=...`、`#/route?token=...`、`//u:p@host/...`）不自动结构遮罩；**③ 嵌套 URL residual（old-main）**：`next=`/`redirect=` 不递归，嵌套 scheme-less/裸 userinfo、混合编码内层 path、顶层 percent-encoded userinfo、`goto alice:secret@host/...` username 部分保留（O7）；**R1–R10 old-main 恢复**：fill/结构 known 值（`#secret`、`//secret`、`?secret`、`https://`、`x?secret`、`/p?token=SECRET99` 等）在独立/fill 上下文整段 `***`（R1/R2）；完整/绝对 URL known 整段（R10，含句末/中文标点/`/more`/`.&phone`）；R7 host/phone、R1–R9 保持；② `<3` 短值不全局替换（完整 URL 敏感参数仍结构遮罩）；④ 旧日志/旧 run 不迁移；⑤ `baseUrl` 运行期透传；**不宣称 ①/③ 已修/“任意 URL 形态”/“应洗面 0”**；详见 docs/06 N8。
- `.aat/` 里有登录态线索、验证码截图与页面快照：**不要提交、不要打包外发**；`auth-state.json` 含凭据。

## 文档地图

**受控文档（7 篇，参与每版页脚/计数对账）**

| 文档 | 讲什么 |
|---|---|
| [`docs/00-ARCHITECTURE.md`](docs/00-ARCHITECTURE.md) | 五层实际结构、真实边界（哪里会碰浏览器/网络/子进程）、失败模型 |
| [`docs/01-WORKFLOW.md`](docs/01-WORKFLOW.md) | 从 `session new` 到 `report` 的流水线，每阶段谁决策/产物/退回 |
| [`docs/02-CLI-CONTRACT.md`](docs/02-CLI-CONTRACT.md) | 22 个命令的参数、`--json`、退出码、错误码全表（以 `aatpy/cli/` 为准） |
| [`docs/03-DATA-MODEL.md`](docs/03-DATA-MODEL.md) | `.aat/` 各产物的真实结构、断言词表、证据格式、`setup` / `unmappedValues` |
| [`docs/06-ROADMAP.md`](docs/06-ROADMAP.md) | M0–M4 的真实状态：已做 / 在做 / 不做 |
| [`docs/09-USAGE.md`](docs/09-USAGE.md) | 使用说明：登录/验证码、会话、弹窗、怎么说、会拿到什么 |
| [`docs/13-USER-GUIDE.md`](docs/13-USER-GUIDE.md) | **用户安装与使用指南**：装包、Excel 怎么写、跟 AI 怎么说、报告怎么看、**测试资源（plan/facts/assets）与过期处置** |

**历史档案（9 篇，`docs/archive/`，保留原名与原标题；不再参与每版页脚/计数对账）**

| 文档 | 讲什么 |
|---|---|
| [`docs/archive/04-AUDIT-LOG.md`](docs/archive/04-AUDIT-LOG.md) | 审计事件词表（6 类）、`browser.action` 粒度、脱敏规则、`log` 怎么查 |
| [`docs/archive/05-ADAPTERS.md`](docs/archive/05-ADAPTERS.md) | 执行器与驱动（Node 执行器 / CLI 驱动 / Python 栈）现状与换栈点 |
| [`docs/archive/07-INPUTS.md`](docs/archive/07-INPUTS.md) | SVN 接入、Excel/Word 解析规则、未识别列值保留与单文件 |
| [`docs/archive/08-IMPLEMENTATION.md`](docs/archive/08-IMPLEMENTATION.md) | 真实目录树、模块职责、一次命令的数据流、测试策略、加命令步骤 |
| [`docs/archive/10-PARALLEL.md`](docs/archive/10-PARALLEL.md) | 工作目录会话 vs 浏览器会话；多会话并行 |
| [`docs/archive/11-FIELD-FEEDBACK.md`](docs/archive/11-FIELD-FEEDBACK.md) | 公司机实测反馈与处置状态（v0.9.2 更新） |
| [`docs/archive/12-VCLMOP-SMOKE-CASE.md`](docs/archive/12-VCLMOP-SMOKE-CASE.md) | 用户案例复盘：vclmop 查询类冒烟 8 条全红（2026-12-16，v0.9.3） |
| [`docs/archive/14-ARIA-PATCH-BENCHMARK.md`](docs/archive/14-ARIA-PATCH-BENCHMARK.md) | **对标分析**：另一团队 runtime-aria-patch（aria）的组件/流程/精华，与 aatpy 的融合路线（语义适配层 → recon 之前；证据前移；preset） |
| [`docs/archive/15-ADR-010-CORE-MODEL.md`](docs/archive/15-ADR-010-CORE-MODEL.md) | ADR-010：Target / Query·Op / Wait + 单解析器契约（Accepted） |

**其它**

| 文档 | 讲什么 |
|---|---|
| [`CHANGELOG.md`](CHANGELOG.md) | 版本变更（历史与新栈相关的记录都在这里） |
| [`DELIVERY-PROFILE.md`](DELIVERY-PROFILE.md) | 交付/CI 事实与规则 |

> 最后核对：v0.10.3 · 2026-12-28 · 对应 aatpy 22 命令 / 1132 测试
