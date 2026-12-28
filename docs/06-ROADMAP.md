# 06 · 路线图与现状

文档先行，实现分级。每一级都写**可执行的验收命令**，验收不过就不算完成——避免"看起来做完了"。

当前版本 **v0.10.3**（已发布；含 v0.10.2 已发布全部内容）：22 个命令全部已实现，1132 项 unittest 全绿（30 个测试文件），唯一实现是 `aatpy/`（Python 3.10+）。
本文件只写**现在真实的状态**；历史演进（含旧栈时期）看 [`CHANGELOG.md`](../CHANGELOG.md)。

## 0.10.0 架构收敛 · 阶段 0（冻结，2026-12-23 起 90 天）

Owner 已批准按独立架构师评审（issue #196）执行阶段 0「止血与量尺」，当前基线 v0.9.19。**冻结令**：

- 90 天内**不新增**命令 / flag / 动作 / 断言类型 / 事件 / 错误码；只允许现有维度的组合、删减、别名、bugfix 与安全修复。新增 surface 的改在评审环节拒绝。
- #186、#187、#191–#194 不进实现队列，统一归入 **`Target / Wait / Lifecycle` 主题 backlog**，等 0.10.0 出口后按主题评审；**不单独实现**（#191–#194 不拆成四个 Mission）。
- **Owner 显式例外（#191，2026-12-25）**：Owner 在 #191 单独指定下一项实现；按冻结令零新增 surface 的口径，仅加 additive Node-only plan 字段 `cases[].preSteps` / `cases[].storage`（不改命令/flag/动作/断言/事件/错误码/schemaVersion/plan_hash 算法，pytest 栈明确报错），PR 关联 #191 交人 review；#186/#187/#192–#194 仍留 backlog。
- **Owner 显式例外（#238，2026-12-26）**：Owner 批准 ATO-2026-028 Contract（A+B+C 全部），允许 `recon` 新增 `--workers <n>`（flags 85→86）与项目级探索清单 `.aat/pages.json`；不改命令/动作/断言/事件/错误码/依赖/`plan_hash`/lock/`anchorDigest` 语义；其余冻结令继续有效。
- **#238 残差收口（ATO-2026-029，2026-12-26）**：Owner 批准「全部 R1–R9 收口」；**零新增 surface**（无新命令/flag/动作/断言/事件/错误码/依赖；flags 仍 86；不改 `plan_hash`/lock/`anchorDigest`），仅修 #238 残留的安全/并发/真实 Chrome 验证 + 文档；R10（线上 DOM 改版不可检测）保留为设计边界；**已随 v0.10.3 发布**（2026-12-28）。
- 0.10.0 后续方向：**Target / Query / Wait IR**、**单解析器**（`do` 与 plan 共用一套 Target）、**Node 唯一主栈（pytest 已移除）**、**docs 15 → 7**（已收敛：7 篇受控 + 9 篇历史档案）、**timeout 入口 6 → 3**。
- **执行器支持矩阵**：只有 Node 栈（`runner.kind=playwright-node` + `browser.driver=cli`）。pytest 执行器栈已彻底移除，不再支持；`runner.kind=pytest` / `browser.driver=pytest` 会被拒绝。
- 阶段 1 的模型 ADR 见 [`docs/archive/15-ADR-010-CORE-MODEL.md`](archive/15-ADR-010-CORE-MODEL.md)（Target / Query·Op / Wait + 单解析器契约；Accepted）。
- 文档收敛：docs 现 7 篇受控（00/01/02/03/06/09/13）+ `docs/archive/` 9 篇历史归档（04/05/07/08/10/11/12/14/15，保留原名与原标题），不再参与每版页脚/计数对账；受控编号从 00 起严格递增、不重复，允许缺号。
- 阶段 0 只做量尺与止血：`tools/gen_status.py` 从代码单一来源生成 README 的 status 块并做 `--check` 门禁（历史文档里的计数不再全局对账）；常设 benchmark 见 `tools/bench/vehclaim-8591/`；轻量流程为「行为 CODE-REVIEW 保留 1 轮；DOC-SYNC-REVIEW 仅在公共契约文档实质变化时启用」。
- 评审依据：独立架构师报告（本地分析副本 `.analysis/architecture-review-20261223/ARCHITECT-REPORT.md`，**不入库**）与 issue #196。

## 分级与状态

| 级别 | 交付 | 状态 | 验收命令 |
|---|---|---|---|
| **M0 骨架** | 入口、参数、错误模型、日志、退出码 | 已实现 | `python3 -m aatpy version` / `python3 -m aatpy log list` |
| **M0.5 输入源** | `ingest`（`--probe`）、cases/manual/index 三份产物、零依赖 zip+XML | 已转正 | `python3 -m aatpy ingest --source test/fixtures/svn-repo --probe` |
| **M1 事实层** | `recon`（锚点事实卡，跨命令会话/登录态）、`login`（验证码续跑/密码安全/--save-only）、`decide`（唯一写入口） | 已实现 | `python3 -m aatpy recon --url <url>`（需要浏览器；默认 CLI 驱动） |
| **M2 生成与执行** | `plan draft/fill/lint/lock`、`gen`（pytest / Node 双渲染器）、`verify`、`run`（pytest / Node 执行器） | 已实现 | `python3 -m aatpy plan lint` → `gen` → `verify` → `run --smoke` |
| **M3 归因与交付** | `triage`、`report`（`--html` / `--check` / 准备步骤 setup） | 已实现 | `python3 -m aatpy report --html --check` |
| **M4 运维** | `session`、`pipeline`、`replay`、`install`、`do`、`smoke`、`status`、`log`、`assets`、漂移检查、1132 项测试 | 已实现（见"不做"） | `python3 tools/check.py` / `python3 -m aatpy pipeline --check` / `python3 tools/check_drift.py` |

## M0 · 骨架

- `aatpy/__main__.py`：Python 版本闸（< 3.10 → `env.python-too-old`，exit 3）
- `aatpy/cli/main.py`：解析 → 建日志 → 调命令 → 渲染 → 收口退出码（全仓唯一出口）
- `aatpy/cli/args.py`：极简 `--flag value` 解析
- `aatpy/cli/registry.py`：22 个命令的懒加载表
- `aatpy/core/errors.py`：`AatError` + `EXIT` + code 前缀映射
- `aatpy/core/audit.py`：run-id、JSONL 追加、凭据脱敏、2KB 截断
- `aatpy/core/config.py` / `paths.py`：配置默认值、项目根（不向上搜索）

验收：

```bash
python3 -m aatpy version             # 22 个命令
python3 -m aatpy log list            # 有日志才说明入口通了
python3 -m aatpy nope                # exit 2 + usage.unknown-command（不许返回 0）
```

## M0.5 · 输入源（已转正）

零依赖解析器：`aatpy/ingest/{zip,xml,xlsx,docx,columns,index}.py`，约 800 行，含 `.xls`/`.doc` 的明确拒绝。
产物结构见 [`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)，规则与限制见 [`docs/archive/07-INPUTS.md`](archive/07-INPUTS.md)。

验收：

```bash
python3 -m aatpy ingest --source test/fixtures/svn-repo --probe   # 列出 sheet/表头行/认到的列/手册大纲
python3 -m aatpy ingest --source test/fixtures/svn-repo           # 落盘 10 条用例 + 1 份手册
```

## M1 · 事实层

- `aatpy/core/anchors.py`：`COLLECT_JS` 采集 + `to_anchor()` 归一 + `dedupe()` + `page_slug()`
- `aatpy/cli/commands/recon.py`：用系统浏览器（CLI 驱动或 Playwright Python）打开页面 → 锚点 + 截图 → `.aat/facts/<page>.json`；CLI 会话保持打开、可 `--session` 复用；**两驱动都支持 `--auth-state` / `browser.authState`**（pytest 用 `new_context(storage_state)` + `add_init_script` 恢复 sessionStorage，共享校验与 `env.auth-state-bad`；ATO-2026-003 关闭原欠账 #8）
- `aatpy/cli/commands/login.py` + `aatpy/cli/commands/do.py`：验证码续跑、密码来源、弹窗/会话原语；`aatpy/core/browser_session.py` + `clidriver.py` 承载命名会话
- `aatpy/core/decide.py`：决策校验与落盘（`kind` / `rationale` ≥ 20 / `evidence` 必须存在）

验收（需要 playwright + Chrome）：

```bash
python3 -m aatpy recon --url https://uat.example.com/order/list --json   # anchors / stats
python3 -m aatpy decide --kind scope --file scope.json                  # decisionId + inputsHash
```

## M2 · 生成与执行

- `aatpy/core/plan.py`：`lint()`（结构 + 锚点 + 覆盖 + P0 上限）、`plan_hash()`（JS 等价序列化）
- `aatpy/core/gen.py` / `gen_node.py`：锚点 → Playwright 表达式、断言（单对象或数组、contains/notContains、custom language）→ pytest / TS 代码、幂等写盘、手改检测
- `aatpy/core/node_runner.py`：Node 执行器（`@playwright/test`）；`aatpy/core/setup_refs.py`：`results.json.setup` 准备步骤引用
- `aatpy/core/runner.py` + `aatpy/cli/commands/run.py`：按 `runner.kind` 走 pytest / Node、解析报告、证据聚合、空跑拦截、写 `setup`
- `aatpy/cli/commands/verify.py`：五类规范检查（`custom` 空 snippet 按数组逐条）

验收（黄金路径）：

```bash
python3 -m aatpy plan lint --json        # {"violations": [], "cases": n}
python3 -m aatpy plan lock --json        # {"locked": true, "hash": "sha256:…"}
python3 -m aatpy gen --json              # written/skipped
python3 -m aatpy gen --dry-run --json    # 不写盘
python3 -m aatpy verify --json           # {"violations": [], "checked": n}
python3 -m aatpy run --smoke --json      # {"summary": {"total": …, "failed": …}}
```

防退化：

```bash
# 手改生成物后再 verify，必须报 gen.hand-edited
printf '\n# hack\n' >> tests/test_$(ls tests | head -1) && python3 -m aatpy verify --json; echo $?   # 1
```

## M3 · 归因与交付

- `aatpy/core/triage.py`：7 条规则的候选与置信度
- `aatpy/core/report.py`：`render_markdown()`（含「准备步骤」）+ `check()` 九条闸门
- `aatpy/core/report_html.py`：自包含 HTML（含 `<h2>准备步骤</h2>`）
- `aatpy/cli/commands/report.py`：证据归档（截图 / 事件流脱敏复制 / trace 按用例归档）

规则表（与代码同源）：

| 规则 | 命中条件 | 初判 | 置信 |
|---|---|---|---|
| `net-error` | `net::ERR_*` / `ECONNRESET` / `ENOTFOUND` | C | 0.85 |
| `rate-limit` | 429 / 502 / 503 / `rate limit` | C | 0.80 |
| `locator-missing` | `strict mode violation` / `locator … not found` / `resolved to 0 elements` | A | 0.70 |
| `assertion-failed` | `expect(...).to_*` 不通过 | B | 0.55 |
| `api-business-error` | 业务错误码 / `data=null` / `业务异常` | B | 0.60 |
| `timeout-no-network` | `Timeout … exceeded` | C | 0.50 |
| `assertion-value-mismatch` | `Expected string/value` / `toHaveText` 等 | B | 0.60 |

验收：

```bash
python3 -m aatpy triage --json              # 候选与 ruleHits
python3 -m aatpy decide --kind triage --file triage-case-02.json
python3 -m aatpy triage --apply --json      # stillUndetermined 为空才 exit 0
python3 -m aatpy report --html --check --json   # problems 为空才 exit 0
```

## M4 · 运维

- `aatpy/cli/commands/session.py`：`session new`（一个会话一个目录，见 [`docs/archive/10-PARALLEL.md`](archive/10-PARALLEL.md)）
- `aatpy/cli/commands/pipeline.py`：gen → verify → run → [triage] → report 一条命令
- `aatpy/cli/commands/replay.py`：`python -m playwright show-trace`
- `aatpy/cli/commands/install.py`：装到 `~/.dsh/skills` / `~/.codebuddy/skills` / `--to <目录>`，复制 requirements / requirements-pytest / USAGE / DATA-MODEL / CLI-CONTRACT 与内嵌技能说明（**不复制 `install-python.cmd`/`wheels/`**；skill 通过 `--with-venv` 或 `.deps` 获得 Python 环境）
- `aatpy/cli/commands/status.py`：当前进度 + 下一步 + 跑偏警告
- `tests-py/`：30 个测试文件，1132 项 unittest（离线可跑，不需要浏览器/Node）

验收：

```bash
python3 tools/check.py                    # Ran 1132 tests … OK
python3 tools/check_docs.py               # 文档 + 漂移检查 0 问题
python3 -m aatpy session new --name 冒烟  # sessions/<时间戳>-冒烟/
python3 -m aatpy pipeline --check         # 有失败或闸门问题 → exit 1
```

## 已知欠账（下一轮该修）

按影响排序，全部是**代码/环境**问题（文档已按现状写）：

| # | 欠账 | 现在什么样 | 建议 |
|---|---|---|---|
| 1 | 多会话并发验证 | 两会话并发 `pipeline` 只有 mock 测试，没有真实并发验证 | 补一条真实并发集成测试 |
| 2 | 真实 CLI / Chrome 端到端 | `@playwright/cli` 的 `dialog-accept`、命名会话跨进程保持、`open`/`goto` 复用、真实 `run`/`smoke` 只在 fake CLI/单测验证；**ATO-2026-029 已补真实 Chrome 的 recon opt-in 冒烟**（workers=2/auth-state/unchanged 无浏览器/失败隔离；macOS 本机通过）；`run`/`smoke`/`do`/`login` 真实端到端、Windows/Edge、真实公司站点/SSO 仍未验证（T14） | 在具备环境的机器上补手工/集成验证（见 [`docs/archive/11-FIELD-FEEDBACK.md`](archive/11-FIELD-FEEDBACK.md)） |
| 3 | Windows 实测 | 离线包按 Windows 打包，未做完整真机回归（GBK 控制台、`aatpy.cmd` 真机） | 在目标机跑一遍 `doctor` → `login` → `pipeline` |
| 4 | 参数表三处维护 | `args.py` 的 `COMMAND_FLAGS`、命令文件的 `meta`、`main.py` 的 `SUMMARY` 各有一份 | 加命令时容易漂移；`tools/check_drift.py` 已把命令/参数与文档对账，但 `meta` 仍未消费 |
| 5 | 会话进程清理 | 默认会话 keep-open，不自动清理残留浏览器进程 | 用 `do close` 显式收尾；如需自动清理需单独设计 |
| 6 | 密码填表残余 | `--password-env`/`--password-stdin` 不进日志与 shell 历史，但填表 JS 仍经子进程参数传给 CLI | 在 CLI 支持 stdin/文件传值前，文档明示本机进程列表可见 |
| 7 | 默认 `browser.cli` 依赖 npx | 默认命令 `npx -y @playwright/cli`；随包/离线环境由 `AATPY_NODE` 指向 `node_modules`，`vendored_cli()` 优先用随包 CLI，不会自动改 `browser.cli`；非随包环境才需 Node/npx 或显式 `browser.cli` | 文档与 `SKILL_MD` 已校正（`AATPY_NODE` 优先；不改行为） |

### 已登记延后（owner + trigger；本 Mission 不扩范围）

| ID | 项 | 现状 | Owner | Trigger |
|---|---|---|---|---|
| O4 / 默认不开窗 | 探索加速剩余项（#140 明确不做） | snapshot 与 recon 合并（O4）、探索默认不开窗不纳入 #140；recon 默认仍按原行为使用/复用浏览器（`--headed` 只影响窗口显示）；并行 workers 已由 #238 交付（`--from-pages --workers`，默认 1 串行；>1 独立 session/page、失败隔离、顺序稳定、`--workers` 为冻结令中 Owner 批准的例外）；仍不做多页 JS/单次跨页 collect 与 O4 | DEV-01 + ORCH-01 | 另行排期（单独 issue/评审） |
| #141 | prepare-lite | 本次不做 `prepared` 文件/基于 Excel 自动计算 `needsRecon`；#238 已加项目级清单 `.aat/pages.json` 与增量（`needsRecon:false` 跳过 / `true` 强制重探 / 缺失时 unchanged 本地复用）；`--from-pages` 仍不读 plan/prepared、不自动写 prepared | DEV-01 + ORCH-01 | 另行排期（#141） |
| #146-P1a | 多环境 `--env` | 资产/会话按环境区分延后；当前一个项目/资产一套 `baseUrl`/config；跨环境复用需导出多份或导入后改 config | DEV-01 + ORCH-01 | 另行排期（P1；需 Owner 确认范围） |
| #146-P1b | 页面指纹/稳定派生 anchor ID | 当前 anchor `{id: locator}` 摘要绑定（不自动重绑）；页面指纹、稳定派生 anchor ID 延后 | DEV-01 + ORCH-01 | 另行排期（P1/P2） |
| #146-P1c | ingest/gen 过期提示 / 来源过期检测 | **部分关闭（#168 / 0.9.15）**：已做 plan lock 绑被引用锚点摘要（`anchor.stale` / `content.anchor-stale`）、facts `collectedAt` / `anchorDigest`、Excel sha 非阻断过期提示（`ingest` 旧 index vs 当前源文件 → `Excel 已变更，请重新 ingest` / `staleInputs`；`gen` 当前 index vs `.aat/assets-meta.json` sources → `sources-stale` warning）、assets verify 自洽文案 + `freshness:"not-checked"`；**仍未做**：D `--require-fresh` 阻断闸门、页面指纹/稳定锚点（#146-P1b）、读线上页面/源 Excel 判过期（`assets verify` 不读源文件、不判过期） | DEV-01 + ORCH-01 | 部分关闭；剩 D 与 P1b 另行排期（P1） |
| #146-P2a | 压缩/大产物/截图入资产 | 资产只带 JSON/facts；不压缩、不带 PNG/截图/trace/证据；`facts.screenshot` 引用保留 | DEV-01 + ORCH-01 | 另行排期（P2） |
| #146-P2b | compare 进 HTML/xlsx/默认报告 | compare 仅独立 `test-report/compare.md` + `--json`/文本一行；不改默认 summary/html/xlsx/standalone；不并入 HTML/xlsx | DEV-01 + ORCH-01 | 另行排期（P2） |
| N7 | 证据边界（页面文本 / path 段 / raw 报告 / test-results / trace / shots index / plan·smoke 输入） | **Owner-Agent 明确接受为 documented evidence-boundary residual（不构成 R10 豁免）；2026-12-15 ATO-2026-006 final fallback 后：N7-A 已修，N7-B 保留（不整项关闭）**。**N7-A 已修**：新增 `redact_label`（结构策略；`fill`/`upload`/`select` 非锚点→`***`；`press` 白名单/锚点/单字符；`goto`/`waitForResponse`/`click`/`check`/`hover`/断言/业务标签保留；多行 `完成：` 标签同样结构遮罩；幂等不剥 JS），URL/已知凭据清洗遵循 **old-main 语义**（完整/绝对 URL 与 fill/已知值整段 `***`；相对/嵌套 URL 片段按 N8 ①/③ residual）；新 run `results.json` `cases[].shotIndex[].label` 写前清洗（pytest/Node）；`report` `summary.md`/`report.html` 渲染清洗（旧 dirty results）；`test-report/evidence/shots/index.jsonl` 复制时逐行清洗（旧 run 再洗；**JSON 语法坏行/空行/非对象行/`label` 非字符串或缺失行跳过（B2）**；合法行保留其余字段）；PNG/trace 字节不变；源 `.aat/runs/<id>/shots/index.jsonl` 保持 raw；旧 results/旧 `.aat` 不迁移；当前 run 无源 index 时旧归档 index 不自动清理（O3，既有行为）。**N7-B 保留原文**：源 shots index、旧 `results.json`、旧 `.aat`、`raw/`、`test-results/`、`trace.zip`、PNG、Node 原始 events、页面正文/snapshot 节点/facts 锚点 `name`/`locator`、`recon --url` path 段、非 URL `--name`/`--save`、plan/smoke 输入及派生标签、生成 `tests/` 标签；`report` 只再洗复制 events（old-main URL 规则）、summary/HTML、labels/evidence index；`.aat/` 与 `test-report/` 外发前自审；不宣称 raw/trace/PNG 自动脱敏 | DEV-01 + DISC-01 | 首次需要外发含敏感路径/页面文本/raw/trace/PNG/旧 `.aat`/generated tests 标签的证据时，或 v1.0 前评估 raw/trace/源 index/旧 run 清理策略 |
| N8 | 安全扫尾（①/③ 降级 accepted residual；②/④/⑤ residual；⑥ 归并；N9 不重开） | 2026-12-15 ATO-2026-006：**Owner 授权 final fallback（OWNER-ACK-CODE-REVIEW-002/003）**——停止进一步 known-value 扩展；**N8 ①（相对 URL）与 ③（嵌套 redirect）代码修复降级为 accepted residual**（恢复 old-main 行为；不再宣称已修、不宣称“任意 URL 形态”）。**① residual（old-main）**：`redact_text`/`redact_record` 只处理绝对 `https?://`；`do` click/fill/press 仅 `"://"` 时提取 `url_secrets`；自由文本/相对 URL（`/p?token=...`、`?token=...`、`#/route?...`、`//u:p@host/...`、裸 `path?token=...`）中的 token/userinfo 不自动结构遮罩；**③ residual（old-main）**：`redact_url` 不递归非敏感参数内 URL——**外层绝对 URL span 内嵌** `next=`/`redirect=`（如 `https://site/?next=https://u:p@h/x?token=...`）时内层 userinfo/token 保留；**若内层本身是独立绝对 URL span**（如 `do press '/p?next=https://u:p@h/x?token=...'` 或 N7-A `goto /p?next=https://...`），old-main 仍按绝对 URL 规则清洗内层 userinfo/token（`/p?next=` 前缀保留）；嵌套 scheme-less/裸 userinfo、混合编码内层 path、顶层 percent-encoded userinfo 保留；`do goto alice:secret@host/...` username 部分保留（O7）。**② 保留**：`<3` 短值不用于已知值/裸片段替换（完整 URL 敏感参数仍结构遮罩，与长度无关）；**④ 保留**：旧 `.aat/logs`/旧 run 不迁移/不重写（`report`/`log show` 读取/复制再脱敏）；**⑤ 保留**：`baseUrl` 运行期透传（输出/audit/report/doctor 脱敏保持）；**⑥ 归并**：shot 标签/shots index → N7-A，raw/test-results/trace/PNG/Node raw events → N7-B，不重复计项；**N9 不重开**。**final fallback 恢复 old-main R1–R10 语义**：结构/前缀/fill known 值（`#secret`、`//secret`、`?secret`、`https://`、`x?secret`、`/p?token=SECRET99`、`?token=SECRET99`、`#token=SECRET99`、`p?token=SECRET99`、`?`、`/`、`#`、`//`、`x?` 等）在独立/fill 上下文整段 `***`；完整/绝对 URL known 值整段 `***`（含句末/中文标点/`:`/`/more`/`.&phone`）；R7 host/`phone=`、R1–R9 保持；不宣称 ①/③ 已修/“任意 URL 形态”/“应洗面 0”；不宣称 raw/trace 自动脱敏。不改阈值/运行期/CLI/配置/生成物/旧 `.aat` | DEV-01 + DISC-01 | ①/③：v1.0/后续安全加固需求或业务明确要求相对/嵌套 URL 脱敏时另立；②：v1.0/安全加固需求或业务接受短值全局替换误伤；④：v1.0/首次需要清理旧 run/迁移工具；⑤：首次出现“运行期也不得暴露 baseUrl 凭据”需求或 v1.0 前评估凭据注入/隐藏 |
| N9 | auth-state 非注入步骤错误的静态 JS / 裸片段边界（CODE-REVIEW-001 O1；非凭据泄漏） | 非注入步骤（`launch`/`new_page`/`goto`/`collect`/`shot`/`close`）的通用异常走 `scrub_text(auth_state_secrets + url_secrets)`：已知 auth-state 值与完整 URL 凭据会被清洗，但不剥离脚本结构，可能保留静态 JS 关键字（`const stores`/`location.origin`/`sessionStorage.setItem`/`origin.startsWith`）或 URL 形态值的裸路径片段（如 `COOKIEURLSECRET`/`SSVALUE88`，非完整 URL 时 R4/R10 值替换不覆盖）；注入步骤（`new_context(storage_state)`/`add_init_script`）失败与校验路径只给固定安全摘要 / `target`+固定 reason（不含 state/JS）；真实 Playwright 不会把注入脚本/state 传入非注入步骤（T14）；测试在整份 state+script+脏 URL 回显下断言已知值/完整 URL 凭据 0 次、`phone=` 保留 | DEV-01 + DISC-01 | 下一轮安全加固或 v1.0 前；若要求非注入错误也不保留静态 JS/裸片段，则改为固定安全摘要或脚本清理（会降低排障细节，另立需求） |
| N11 | package-lock 根 `devDependencies` 与 `package.json` 漂移 | lock 根 `devDependencies`（`@playwright/cli ^0.1.26`、`@playwright/test ^1.66.0`、`playwright-core ^1.63.0`）与当前 `package.json` 无依赖字段的既有漂移；本 Mission 只对齐 `package-lock.json` 两处根版本（0.2.0→0.9.0），不修依赖树/不运行 npm，不声称依赖树与 `package.json` 一致 | DEV-01 + ORCH-01 | 首次依赖清理/锁文件维护 Mission，或首次 npm/发布打包变更时 |
| #184 | VEHCLAIM-8591 实测反馈：证据可信度 + 超时/诊断 + do 定位 | **v0.9.18 已发布（2026-12-23）**：ATO-2026-020。**R1 五项 P0**：AUTH_TS 改从 `./evidence` 取 test（auto fixture 祖先链）；`steps[].waitUntil`（仅 goto）与 `steps[].timeout`（毫秒）两栈渲染 + `runner.options.{timeout,actionTimeout,navigationTimeout}`（秒、Node-only、转毫秒写 `playwright.config.ts`）+ `run --timeout <秒>`（Node-only）+ `--help` 自动参数行；`_error_doc` 有 `Call log:` 时 additive `detail`(≤2000)/`callLog`(≤30 行/≤1500 字) + triage 新规则 `test-timeout`(A .4)/`test-timeout-env`(C .3)/`locator-timeout`(A .8)、detail 分类、why 修正；auth-state JWT exp 解析新模块 + `login` state.json additive `expiresAt` + run/recon/do 启动前 stderr 预警（24h 阈值、无 exp 静默）；pages/plan/config/verify UTF-8 BOM（utf-8-sig）。**R2 四项**：dialog 无弹窗 no-op（handled:0，exit 0）+ `--all`（上限 20/truncated）+ `handled`/`dialogType`/`dialogMessage`；截图 index `EVIDENCE_VERSION=2` + url/title/textLength/visibleElements/blank/warnings（严格 0/0；report md 「疑似空白」后缀，不改 report --check）；SKILL/--help/check_drift 对齐（flags 83→87）；`triage_run(..., tracing=)` → `traceHint`。**R3-a/b**：`do --selector/--nth`；snapshot 7 字段 + href 脱敏；fill 回读 `actual`/`valueMatched`（仅 stdout data）。**R3-c/d 不做**（FOLLOWUP-184-A/B）；P2 一律不做；#180 R2–R5 / #141 不做。测试 990 → 1085（28 文件）；命令 22 / flags 87 / 断言 11 / 动作 9 / 事件 6；无新依赖/错误码；不 commit/push/发版 | DEV-20 + REV-20 | REV-20 CODE-REVIEW + Owner 收口（PR/CI/发布另批） |
| #189 | 0.9.17 OCR 切换实测反馈收口 | **v0.9.19 已发布（2026-12-23）**：ATO-2026-021。**R1-1** 新工程默认安全档（`init`/`session new` 模板写 `runner.options.tracing="off"` + `workers=1`；`DEFAULTS`/`config_ts` 不动；`run` 命中 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` / `Tearing down … exceeded` → results+data additive `hints` + render `提示：`；`triage.teardown-timeout.why` 补修法；`doctor` 不探测）；**R1-2** `steps[].nth`/`asserts[].nth`（1-based；6 动作 + visible/hidden/text/value；count/rowCount 不收；两栈 `.nth(n-1)`；anchor.id/digest 不变）；**R1-3** `inputValueContains`（无锚点、整页 input/textarea/select 的 `.value` 任一 includes、5s；Node `expect.poll` / pytest `wait_for_function`；断言 11→12）；**R1-4** `cases[].timeoutMs`（Node `test.setTimeout` 在 try 前；pytest 校验+warning）；**R2** docs：custom 能力（`require('fs')`/`page.request`/`test.setTimeout`/`force:true`/`shot` 102+）+ 深链 warm-up 提示；**不做** P1-6/P1-7、P1-5 代码（preSteps/storage）、plan selector、matchCount、P2、#180/#141/#186/#187；测试 1085 → 1126（28 文件）；命令 22 / flags 87 / 断言 12 / 动作 9 / 事件 6；无新依赖/错误码；不 commit/push/发版 | DEV-21 + REV-21 | 待 CODE-REVIEW / DOC-SYNC（候选未发布） |

### 已关闭（保留记录）

| ID | 项 | 完成记录 |
|---|---|---|
| #238 残差 | 探索提速 v2 安全/并发/真实 Chrome 残差收口（ATO-2026-029，R1–R12） | 2026-12-26 ATO-2026-029（#238 残差，Mission issue #240）全部收口：**R1** 增量指纹纳入 auth 文件内容 sha256 + 过期状态（ok/expiring/expired/unreadable）+ base session 名；auth 内容变化/增删/session 变化必重探，`expired`/`unreadable` 永不复用，`expiring` 可复用；预登录会话登录/登出在浏览器外不可观测 → 仅 session 名入指纹（文档化边界）。**R2** 指纹改项目密钥 HMAC-SHA256（`.aat/pages.key` 32B/0600，不进清单/资产；旧 `sha256:` 指纹/缺 key 一次重探）。**R3** 清单/密钥/锁 0600、原子写（临时文件+`os.replace`）、symlink 清单/密钥/锁拒绝、残留 `.pages-*.tmp` 清理、`.aat/pages.lock` 跨进程锁（POSIX flock/Windows msvcrt）串行化读→合并→写回。**R4** 疑似凭据 URL/targets 行不落清单（写回移除同名旧行；stderr 警告不回显值；项目清单凭据行强制运行并移除；仍运行）。**R5** worker 会话名 `base-aat-wN`（worker0=base）、长名校验随新后缀、fix 按来源提示 `--session`/`browser.cliSession`。**R6** `browser.cli` 参数数组也注入 `-s=<session>`（e2e `browser.cli` list + workers=2 独立会话）。**R7/R8** 新增 opt-in `RealChromeReconSmokeTest`（`AAT_REAL_CHROME_SMOKE=1`，默认/CI skip），本机 macOS + 系统 Chrome + `@playwright/cli 0.1.26` 真跑 **2 tests 43.818s OK（skipped=0）**（workers=2 双会话/顺序——真实 daemon 出现 `default.session` 与 `default-aat-w2.session` 且逐页 title 来自真实页面、`--auth-state` 双 worker 注入、unchanged 第二次仅 command.start/end 无 `browser.session`、auth 内容变化与过期 JWT 重探、挂起页 `env.cli-timeout` 真实超时隔离 exit 3）；真跑发现并修复 **R12**：`CliDriver` 子进程 cwd=项目根（recon/do/login），对齐 `.playwright/cli.config.json`/workspace hash。**REV-29 首轮 REVISE → 修复（Loop 4 返工）**：**M1** 项目清单输入的读取移入 `.aat/pages.lock` 内（锁外旧快照不再覆盖并发追加行；跨进程回归）；**m1** 项目清单凭据行即使 `needsRecon:false` 也强制运行并移除；**m2** 凭据行按最终生效行判定（旧凭据行→同名干净行不误删/不误警告）；**m3** 保留既有更严 mode（0400）；**m4** `.aat` 目录 symlink 拒绝；**m5** `.aat/pages.lock` 非普通文件 → `content.pages-missing`；**m6** 配置已含 `-s=`/`--session` 不重复注入；**m7** 真实测试加 daemon 双 session/逐页 title/严格 `env.cli-timeout`；n1/n3/n4 证据命令+平台语义+措辞修正。**R9** docs/00/01/02/03/06/09/13 + README + CHANGELOG + SKILL_MD + DELIVERY-PROFILE + DOC-SYNC。**R10 不修**：`unchanged` 不检测线上 DOM/JS 改版（保留 `needsRecon:true` 强制重探 + 文档口径）。**R11** 已随 v0.10.3 发布（2026-12-28；flags 86 不变；无新命令/flag/动作/断言/事件/错误码/依赖；不改 `plan_hash`/lock/`anchorDigest`）。**验证**：新测试 +28（`ReconResidualsTest` 10 + `ReconManifestHardeningTest` 11 + `ParallelReconTest` +3 + `CliDriverSessionTest` +2 + `RealChromeReconSmokeTest` 2；含 REV-29 返工 +10 与二轮收尾 +2）；check.py Ran **1132** tests OK（skipped=22）；REV-29 Round 2/3/4 **APPROVE**（M1 以旧快照回归失败验证闭合；非阻塞收尾：只读 `.aat`/EROFS → `content.pages-missing`、`_stricter_mode` 不保留 0000、文档收窄 `.aat` symlink 范围）；真实 Chrome 证据；单 PR + REV-29 复审 APPROVE + DOC-SYNC + PR/main CI 绿 + main 回归 + MISSION-EVIDENCE。**残差（已文档化）**：`.aat` symlink 拒绝仅覆盖 `--from-pages` 的 pages 状态文件（清单/密钥/锁）；默认 `.aat/logs/` 与单 URL `recon`/`do`/`login` 仍沿用既有 `.aat` 行为（不随手拒 `.aat` symlink）；只读 `.aat`/锁不可写（含 EROFS）映射 `content.pages-missing`；非权限 OSError（EMFILE/ENOSPC/EIO）当前也归 `content.pages-missing`（未按 errno 白名单收紧，已登记残差）；项目清单输入的读取在锁内（普通/稀疏 pages 文件预检在取锁前）。**T14 仍余**：Windows/Edge（含 0600 ACL/`msvcrt` 锁/`npx.cmd`）、真实公司站点/SSO/验证码、真实多账号权限差异、真桌面 `--headed`、`run`/`smoke`/`do`/`login` 真实端到端。详见 `missions/ATO-2026-029/evidence/EVIDENCE-001.md` |
| #238 | 探索提速 v2：项目级探索清单复用 + 增量 recon + 并行 workers（不改 plan 确认门） | 2026-12-26 ATO-2026-028（#238）A+B+C 全部：**A** `.aat/pages.json` 沉淀 `name/url/targets/needsRecon` + 用户额外字段；任意 `--from-pages <file>` 按 name upsert（已有行保序、新行追加、稀疏文件只更新/运行列出行）；下次直接 `--from-pages .aat/pages.json`；CLI `--only-text`/auth 不进清单；普通 pages 文件输出/facts/审计不变；坏/目录/空清单沿既有 content.pages-missing/no-pages 且不覆盖。**B** 仅项目清单输入默认增量：行指纹（解析后 URL/有效 targets+source/aria/采集器）+ facts `collectedAt`/脱敏 URL/`anchorDigest` 三方校验通过 → `status:skipped, reason:"unchanged"` + `reusedFrom/anchors/anchorDigest/collectedAt`，不启浏览器/不校验或注入 auth/无 browser.session（既有 auth 过期预警仍可能读取现有文件）；url/targets/CLI only-text/aria 变化、facts 缺失/旧字段/篡改摘要、`needsRecon:true` 必重探；`needsRecon:false` 跳过；`summary.anchors` 计入 unchanged 复用锚点；边界=本地清单+摘要自洽（非线上 DOM 改版检测），`needsRecon:true` 强制重探；无 `filtered` 原因。**C** `recon --from-pages --workers <n>`（默认 1；仅 `--from-pages`，非法/单 URL 配 workers → usage.bad-value）：workers=1 与串行输出/facts/CLI 调用一致；>1 有效 worker=min(n,可执行页)，轮询分页，worker0 复用 base、其余 base-wN，独立 CLI session/page 与 BrowserAudit，失败隔离，pages/errors 按输入顺序，exit/summary 同义，Logger 加锁 seq 连续；auth 整批加载一次、每 worker 注入；项目清单增量+并行组合通过；单可执行页退回 base 串行。**验证**：新测试 25（ReconPagesManifestTest 8 + ReconIncrementalTest 7 + ParallelReconTest 10；含 REV-28-B1 同 slot 串行回归、workers=3、长 session 名、空清单、auth 失败不写回）；check.py Ran 1104 tests OK（skipped=20）；check_docs 0；check_drift/flags 86；check_labels OK（20 标签）；docs 01/02/03/06/09 + README + CHANGELOG + SKILL_MD + DOC-SYNC；单 PR；无新依赖/命令/动作/断言/事件/错误码；不改 plan_hash/lock/anchorDigest；已随 v0.10.3 发布（2026-12-28）。residual（已由上行 ATO-2026-029 收口）：并行真实 Chrome/多登录态未真跑（fake CLI/离线单测）；本地 homebrew node simdjson 动态库损坏，用 nvm node20 跑 check；不改 login/do/smoke/run 并行；`.aat/pages.json` 镜像用户页面 URL/targets 原文，不含 auth/CLI only-text，别把凭据写进清单（外发前自审）。详见 `missions/ATO-2026-028/evidence/EVIDENCE-001.md` |
| #180 R1 | 语义适配层（ARIA 补丁 opt-in）：`browser.aria` + 最小 gwt preset + recon/gen 双栈同注入 + `semanticSource` | 2026-12-17 ATO-2026-019（**#180 仅 R1**）完成（**v0.9.17 已发布**）：`browser.aria` 精确形状 `{"enabled":true,"presets":["gwt"]}`（缺省/`null`/`enabled:false`=关；对象即严格校验，非法 `content.config-bad`；不进 DEFAULTS、无新 CLI flag）；核心 `aatpy/templates/aria/core.js`（只加 role + `data-aat-aria-patched="1"`，不写 aria-label、不改文字/class/style/事件/结构；共享守卫 + 通用伪按钮 + MutationObserver childList 重扫；核心零站点类名）+ `presets/gwt.js` 仅 3 条 selector（`.gwt-FilterPopupPanel`→listbox、其 `.gwt-Label`→option、`.gwt-StackPanelItem`→button；来源/许可边界写 docs/14）。recon 以 `aria_init_script(config)` 单一组合脚本（preset(s) 前 core 后，一次 addInitScript、全帧）：CLI 在既有 open/auth 成功后注册并再 goto 一次（已有 page 也重载）；pytest 无 auth 在 `new_page` 后 / 有 auth 在 context init 后、`goto` 前注入（与 auth 脚本无先后依赖）；gen 的 Node `support/aria.ts`（auto fixture + spec import）与 pytest `support/aria.py`（autouse fixture + 测试 import）内嵌同一字符串。`COLLECT_JS` 节点多内存 `ariaPatched`、仍收 `[role]`（选择器不扩）；仅 recon 启用时 anchor 在 stability 后写 `semanticSource: native|patched`；`anchor.id`/`anchorDigest`/lock 算法不变，locator 变 `anchor.stale`/`content.anchor-stale` 照常。默认关：旧 config/facts/生成物/import/行为逐字节不变。assets config 白名单仅放行 `browser.aria` 两个子键；docs 01/02/03/06/09/13/14 + SKILL_MD/README/CHANGELOG + 版本 0.9.17 + docs/assets 重生成；命令 22 / flags 83 / 断言 11 / 动作 9 / 事件 6 不变、无新错误码/依赖；测试 943 → 990 项（当时 27 个文件）。**只做 R1**：R2（证据前移）/R3（vue/jsp preset/playbook）/R4（frame anchor/frameLocator）/R5（retries/flaky）/#141 均不做。边界/residual：启发式可能误伤/漏检、无 name 不转正、不监属性变化/不刷新文案、不补 label（规则 A/C）；全帧注入但 COLLECT_JS 仍只主文档；CLI 启用多一次导航且 init script 对该会话持续生效（`do close` 清）；页面自带 marker 可能误判 patched；真实 GWT 站点未验收（离线 GWT-style fixture + 合成 DOM 真 Chromium 矩阵）；v0.9.17 已于 2026-12-22 发布（tag/Release/离线包） |
| #176 | 截图证据与判定一致：成功用例断言后截图 + minRows 排除空态占位行 + draft 默认空态防护 + 文档 | 2026-12-17 ATO-2026-018（#176）完成（**v0.9.16 已并入 v0.9.17 发布**）：**A** 两渲染器在全部断言通过后补 `shot(..., 101, "断言后：全部断言通过")`（`try` 内、断言后；99=断言前 / 100=失败不变；通过用例恰一次；失败无 101；动作抛错只有 100）；`vocab.SHOT_STEP_{BEFORE,FAILURE,AFTER}=99/100/101`、`gen.SHOT_AFTER_LABEL` 单一来源；`report.shot_step_label`（99→断言前、101→断言后、100 仍第 100 步）+ md/html/standalone 共用、xlsx 仍 step+label、按 `shotIndex` 顺序；`report --check` 不加规则（旧 run 兼容）；旧生成物重跑 `gen` 即得 101（不改 plan/不重 lock）；`shot()`/results/shotIndex 形状不变。**B** `MIN_ROWS_SELECTOR` 两渲染器共用：`table tbody tr:not(.ant-table-placeholder):not(.ant-table-measure-row):not(.el-table__empty-row):not(.v-data-table__empty-wrapper):not(:has(td[colspan]:only-child))`；`.nth(N-1)` 作用于过滤后数据行；`rowCount` 不变；真实 Chromium 合成 DOM 矩阵 + 静态测试。**C** 仅 `draft.py`：抽到 `minRows` 且原文没提「暂无数据」→ 紧跟补 `notContains "暂无数据"`（原文提到不补/不重复；`至少 0 条` 不补；仍 `draft:true`）；不做 lint warnings、不改 `plan fill`、`plan.py`/命令层未改。**D** docs/01/02/03/06/09/13 + README/CHANGELOG/SKILL_MD + 0.9.16 + 页脚 16 处/计数 + `docs/assets` 重生成（两次 sha 相等）+ `DELIVERY-PROFILE` + WORK-INDEX；命令 22 / flags 83 / 断言 11 / 动作 9 / 事件 6 不变；无新 lint 规则/错误码/warning/依赖；测试 908 → 943（26 文件，+35）；已合并 PR #177 → ee1c267，并随 v0.9.17 发布；residual：不判定 CASE-03/13 最终态、不重跑真实环境、旧 run 不补 101、未知组件多格空态、单格 colspan 合法行、`rowCount` 不改、`plan fill` 不改、`report --check` 不要求 101。 |
| #168 | 测试资源新鲜度：plan lock 绑 facts 锚点摘要 + facts collectedAt/anchorDigest + Excel sha 提示 + assets verify 自洽文案 | 2026-12-17 ATO-2026-017（#168）完成（v0.9.15 已发布）：**A** `plan lock` 增 `anchorDigest`/`anchorCount`（被引用锚点 `{id:locator}` 去重摘要，同 `anchor_digest` 算法；`hash` 仍只算 plan）；`plan lint` 新 plan 级规则 `anchor.stale`（`caseId=null`；`anchor.unknown` 优先、`lock.hash!=plan_hash` 不判、旧/畸形 lock 跳过、旧 facts 照常现算）；`gen` 新错误 `content.anchor-stale`（写生成物前拦、`--dry-run` 同样、不写 `tests/` 与 `.aat/gen.json`）；`plan lock` 可重新 lock 刷新摘要（不被这条卡死）；`assert_lock_matches` 返回 lock dict。**B** facts 唯一写入口 `_write_facts` 增 `collectedAt`（ISO8601 带本地偏移、秒精度）+ `anchorDigest`（写入 anchors 的摘要，过滤/0 锚点也写；`--no-log` 也写；旧 facts 可缺）；A 不读 `facts.anchorDigest`。**C** `ingest` 非 probe 覆盖旧 index 前对比旧 `inputs[].sha256` 与当前磁盘源文件（相对 root 解析、含 `..`；缺文件/坏 index 静默）→ stderr `Excel 已变更，请重新 ingest` + JSON `staleInputs` + render 一行（非阻断）；`gen` 对比当前 index 与 `.aat/assets-meta.json` 的 `sources` → stderr/render + JSON `warnings:[{code:"sources-stale",paths}]`（非阻断、`--dry-run` 同样、无 meta 不提示）。**E** `assets verify` JSON additive `freshness:"not-checked"` + 文本「仅自洽校验…不对比线上页面、不读取源 Excel、不检测过期」+ README 边界；export/import 不加。新增 lint 规则 `anchor.stale` / 错误码 `content.anchor-stale` / warning `sources-stale`、additive `anchorDigest`/`anchorCount`/`collectedAt`/`staleInputs`/`freshness`；命令 22 / flags 83 / 断言 11 / 动作 9 / 事件 6 不变；测试 871 → 908（26 文件，+37）；无新依赖；不发版/无 tag/Release/dist；D `--require-fresh` 不做；residual：旧 lock 不迁移、页面指纹/稳定锚点不做、`anchor.stale` 为 plan 级不定位 case、C2 只在有 assets-meta 的会话提示、`collectedAt` 不参与判定。 |
| #163 | 0.9.13 实测三坑：批量 recon 弹窗/会话 + assets 源路径 `..` + batch-smoke profile | 2026-12-17 ATO-2026-016（#163）完成（v0.9.14 → v0.9.15 已发布）：**F1** CLI 驱动 `dialog_blocked()`/`_retry_after_dialog()`/`_run_dialog_safe()`；`run_code(..., dialog_retry=False)` opt-in（`do` 显式弹窗语义不变）；`current_url`/`is_open`、state-apply 的 addCookies/addInitScript/goto、`navigate` goto、`_recon_cli` 的 collect/title 被 alert 挡 → `dialog-dismiss` 一次 + 重试一次（最多 1 次；不新增动作/事件/字段；pytest 驱动不动）；`apply_storage_state` 未开改走 `open()`；docs/SKILL `--from-pages` 示例带 `--session <已登录会话>`。**F2** `_source_path_allowed()` 三处共用：允许相对 `..`（`../../x.xlsx` 等；来源元数据、绑定靠 sha256、不归一/不改写 index），仍拒绝对路径 `/…`/`C:…`/UNC（收紧旧漏网 UNC/单反斜杠根）。**F3** `--profile batch-smoke`（`init` / `session new`）：写 `runner.options.tracing="off"` + `workers=1`（仅 merge 两键、可与 `--base-url` 同用、不给时 config 逐字节不变）；非法/缺值 → `usage.bad-value`（mkdir 前）；`--from-assets`/`adopt` 冲突 → `usage.bad-value`；`args` 白名单 +`profile`（非 bool）。flags 81→83、测试 845→871（26 文件）、G5 0.9.14/22/871/26、15 页脚；无新命令/错误码/事件/动作/断言/依赖；不发版/无 tag/Release/dist；T14：真实 Chrome alert 时序/dismiss 后 reload 竞态、Windows、pytest 弹窗不做、跨盘符 ingest 绝对回退仍拒。 |
| #146 | 用例资产目录 assets MVP（命令面 A + 白名单/凭据 + 摘要/锚点/lock + provenance + compare） | 2026-12-16 ATO-2026-009（#146 / #153 / #154）完成：第 22 命令 `assets export --to` / `assets import --from [--into]` / `assets verify --from`；`session new --from-assets`；`report --compare <baseRunId>`；flags 76→81（to/from/into/from-assets/compare 非 bool）；资产布局严格白名单（README/_meta/plan/config/lock/scope/可选 sources cases/manual/index/facts JSON；不含 login/auth-state/runs/logs/explore/questions/evidence/test-report/PNG/tests/support/node_modules）；正常登录/运行产物仅跳过 + warning；允许内容/白名单目录/资产目录凭据硬拒 `content.asset-credential`（URL userinfo/敏感 query、凭据键、cookies+origins、凭据文件名/symlink/越界；误报负例放行）；`browser.authState` 剔除 + warning、资产内仍含则拒；config 白名单 + 规范 JSON；`sha256-manifest-v1` 确定性 digest；`_meta.sources` 绑定 `sources/index.json inputs[].sha256`；anchor `{id:locator}` 摘要导出时计算（不改 recon/008；过滤 facts 按保留锚点、字节不变）、verify/import/from-assets/gen 失配/缺/多拦（gen 新页 fresh 允许、旧会话无 meta 不变）；lock 原样带入保留 lockedAt、不重算/不自动 lock、导出需 lock+scope+plan hash；export 目标不存在/空 + 临时目录 rename、import root 仅 `.aat/logs` 特例、session 先校验后建目录/失败清理；`session.json.assetSource` + `.aat/assets-meta.json`；results additive `provenance{fresh|from-assets|mixed, assetDigest, importedAt, freshReconPages}`（Node/pytest/smoke/pipeline/`--no-log`、失败/collectError 仍写）；旧 results 无 provenance 不改写、旧报告 md/html/xlsx/standalone/json 逐字节不变；新来源行 md/html/xlsx 汇总行/standalone/json 同源；`report --compare` 独立 compare.md + `--json` compare/comparePath、默认文件零变化、差异不失败、缺/坏 run 用 content 1、无值 usage 2、不含原始 error/stderr/title/凭据；新错误 `content.asset-{missing,invalid,credential,digest-mismatch,anchor-mismatch,lock-mismatch,target-invalid,target-not-empty}` + `content.run-bad-json` 入 docs/02 错误表；`assets` 路径 argv 与 `session --from-assets` 打码；无新依赖/事件/动作/断言/测试文件/redact 核心改动；22 命令 / 81 flags / 11 断言 / 9 动作 / 6 事件；787→845 tests（26 文件，+58）；G5 0.9.13/22/845/26；15 页脚；docs/02/03/04/06/07/08/09/README/SKILL/CHANGELOG/profile；002/004/008 DECISION-002/T14；并入 v0.9.13（开发时 0.9.12）；无 tag/Release/dist；单 PR；**CODE-REVIEW-001 B1–B3 修复**（sources.columns 子树放行/无 false warning、session --from-assets 重叠 mkdir 前拒、from-assets 相对错误 + `--dir` argv 打码 + JSON 兼容例外文档化；O1 源根 symlink 拒、O2 Node provenance 同键序、O3 profile 009 2 runs、O5 边界/extra decisions/adopt 拒、O4 import 无 scaffold 边界）。 |
| #140 | 探索加速（O1 批量 recon / O2 锚点文案过滤 / O3 无锚点快路径 / O5 pytest --headed） | 2026-12-16 ATO-2026-008（#140 / #150 / #151）完成：**O1** `recon` 保留 `--url` + 新增 `--from-pages`（list 或 `{"pages":[...]}`；`url`/`href`；相对 URL 按 `baseUrl`；显式 `name` > URL 末段 > `page-NN`，`title` 不参与；重名 fail-fast；仅显式 `needsRecon:false` 跳过；`--url`/`--from-pages` 互斥、`--name` 仅单页；恒批量形状 `pages[]`/`summary{total,ok,failed,skipped,anchors,warnings}`/`errors[]`；逐页捕获 `AatError` 继续；成功写 facts、失败/跳过不写不覆盖旧 facts；成功/全跳过 exit 0、任一失败 exit 3 且 `--json` 仍 aggregate；共享预检/auth 目标错沿 2/1/3；有执行页时整批一次 `browser.session`、auth 加载一次；CLI 每页 state-apply keep-open、pytest 自开自闭；全跳过无 session/auth/浏览器 + `all-pages-skipped`；`--no-log`/脱敏；21 命令/11 断言/9 动作/6 事件不变）；**O2** `--only-text`（`,`/`，`；空白归一/拉丁 casefold/CJK 原样/OR；空 `usage.bad-value`；**无 `--targets` CLI**；页面 `targets` 只读、CLI 显式覆盖不并集；dedupe 后按 anchor `name` 截 40 字子串匹配；保留 ID/顺序/空号；`stats.nodes` 不变、`stats.anchors`=保留数；仅过滤时 additive `filter{targets,before,kept,dropped,source}` + 非空 `warnings`；未过滤 facts 逐字节不变；0 锚点写 0 facts + `filter-no-match` + stderr/render + exit 0（不 0 节点重试）；>10 仅 `filter-over-target` 不截断；targets 脱敏入库、不进 audit/log（`redact_argv` 打码 `--only-text`）；`schemaVersion 1`；消费者只见保留锚点、旧 plan 引用被过滤锚点 `anchor.unknown`）；**O3** 仅文档/SKILL/README：无锚点断言 `url/contains/notContains/minRows/custom` 与动作 `goto/waitForResponse`、仅全无锚点 case 可 0 次 recon、`smoke --pages` 示例、`plan draft` 仍 `draft:true`（不写自动跳过）；**O5** `runner.build_command(..., headed=False)` 末尾条件追加 `--headed`、`run.py` 传 `headed`；非 headed pytest 命令逐字节不变；Node/`--workers`/`--trace`/默认/`--no-ask`/TTY/login/do/recon 不变；`smoke --headed` 透传；docs/02 pytest 行 `[--headed]`；测试 756→787（26 文件，+31）；flags 74→76；G5 统一 v0.9.12/787（修复 assets v0.9.0/660 与 docs/00:27/08:75/06:162 v0.9.2/756 基线漂移并保留历史）；15 页脚；profile Next review；002 矩阵（无 redact 核心变更；仅审计/过滤边界）；004 清单；T14（真桌面窗口/真 Chrome+pytest headed/性能收益口径/Win 等）不伪造；并入 v0.9.13（开发时 0.9.12）；无 tag/Release/dist；单 PR。 |
| G5 | `docs/assets/**` 架构图与 `tools/render_arch.py` 过期 | 2026-12-15 ATO-2026-004（#98/#99）完成：重写 `render_arch.py` 并重生成 4 个 assets（v0.9.0 / 21 命令 / 26 个文件；004 当时 649 项）；五层/真实边界、命令数据流、阶段 0 + 八阶段（doctor → ingest → [login 2.5] → recon → plan → gen → run → triage → report，顺序与 `docs/01` 一致）/4 类硬停与 `docs/00/01/02/08` 同源。**2026-12-16 ATO-2026-008（#140）**统一基线：修复 assets（v0.9.0/660）与 docs/00:27/08:75/06:162（v0.9.2/756）不一致，重生成 4 assets 为 **v0.9.12 / 21 命令 / 26 文件 / 测试 787 项**（008 历史基线）。**2026-12-16 ATO-2026-009（#146）**：重跑 `render_arch.py` 两次（4 assets sha 全等），统一为 **v0.9.13 / 22 命令 / 845 项 / 26 个文件**（CODE-REVIEW-001 修复后计数）（XML 3/3、HTML 自包含/3 图链/无外链、阶段顺序、旧词 0、视觉见 009 证据）；docs/00:27、docs/08、docs/06 G5 同步；历史保留（004 当时 649 项、0.9.2 时 756 项、008 0.9.12/21/26 文件/测试 787 项），旧 CHANGELOG/docs/11 不改写。**2026-12-17 ATO-2026-016（#163）**：重跑 `render_arch.py`（4 assets sha 全等），统一为 **v0.9.14 / 22 命令 / 871 项 / 26 个文件**（docs/00:27、docs/08、docs/06 G5 同步；保留 009 的 845 项与 008 787、004 649 历史）。**2026-12-17 ATO-2026-017（#168）**：重跑 `render_arch.py`（两次 4 assets sha 全等），统一为 **v0.9.15 / 22 命令 / 908 项 / 26 个文件**（docs/00:27、docs/08、docs/06 G5 同步；保留 016 的 871 项与 009/008/004 历史）。**2026-12-17 ATO-2026-018（#176）**：重跑 `render_arch.py`（两次 4 assets sha 全等），统一为 **v0.9.16 / 22 命令 / 943 项 / 26 个文件**（docs/00、docs/08、docs/06 G5 同步；保留 017 的 908 项与 016/009/008/004 历史）。 **2026-12-17 ATO-2026-019（#180 R1）**：重跑 `render_arch.py`（两次 4 assets sha 全等），统一为 **v0.9.17 / 22 命令 / 990 项 / 27 个文件**（docs/00、docs/08、docs/06 G5 同步；保留 018 的 943 项/26 个文件与 017/016/009/004 历史）。 **2026-12-23 ATO-2026-020（#184）**：重跑 `render_arch.py`（两次 4 assets sha 全等），统一为 **v0.9.18 / 22 命令 / 1085 项 / 28 个文件**（docs/00、docs/08、docs/06 G5 同步；保留 019 的 990 项/27 个文件与 018 的 943 项/26 个文件等历史）。 **2026-12-23 ATO-2026-021（#189）**：重跑 `render_arch.py`（两次 4 assets sha 全等），统一为 **v0.9.19 / 22 命令 / 1126 测试 / 28 个测试文件**（docs/00、docs/08、docs/06 G5 同步；保留 020 的 1085 项/28 文件与更早历史）。 |
| R3b | 离线 Python 栈 wheels | 2026-12-15 ATO-2026-007（#107/#108）完成：`tools/build-offline-bundle.py` 对 `requirements-pytest.txt` 按目标 platform/python 下载 13 包闭包 wheels（含显式 `WINDOWS_ONLY` colorama，不受空 requirements 门控）；空 `requirements.txt` 跳过 pip；包根生成可选 `install-python.cmd`（`--no-index --find-links wheels`、`.venv` 优先/`.deps` 回退、临时 pytest 项目 `doctor --json`、整文件重写 `aatpy-mode.cmd`、客户端存在时 `install --force` 刷新注册；pip 失败 exit 1/doctor 失败 exit 3 不改 mode/注册）；默认 `install.cmd` Node 逻辑/token 不变；`check_dist`/`check_install` `REQUIRED` 10 + `REQUIRED_WHEELS` 13 复用 + `--no-node` 仅 `check_dist` + skill 不含 install-python/wheels；`INSTALL_ASSET_MAP` install 7/skill 7/zip=dist=bundle 10；README/docs/02/05/08/09/SKILL/IT/README-offline 同步；真实 `--no-node` 构建 + `check_dist`（zip 42.85 MB / 13 wheels / sha256 见 EVIDENCE，构建后已清理 dist/.cache）；**T14 residual（未真机，不写 Windows 已验证）**：full（含 Node）构建、`check_install` 真 full zip、Windows 10/11 默认 install.cmd、install-python 两序、Python doctor 7 探针、pytest run/smoke、Chrome/Edge、greenlet/Device Guard/IT 白名单、`.deps` 回退、包体积/版本匹配、baseUrl+pytest、GBK 控制台、失败路径；owner Human Owner/DEV-01，trigger 有 Windows 目标机或可用 Node 构建机时；版本 0.9.0；无 tag/Release。 |
| #1 | 指纹键名 | 2026-12-15 ATO-2026-005（#101/#102）完成：`runner.fingerprint()` 新写 `python`（值等于 `sys.version.split()[0]`），新结果不含 `node`；`report` / `report_html` 共用 `python_version(run)` 按 `python → 旧 node → -` 回退读取，旧 run 原样可读；`results.json` / `plan` 的 `schemaVersion` 保持 1；不双写、不迁移；docs/03/05、tests、CHANGELOG 同步。 |
| N6 | 漂移检查的语义覆盖 | 2026-12-15 ATO-2026-005（#101/#102）完成：`tools/check_drift.py` 新增唯一 `INSTALL_ASSET_MAP`（install 7 / SKILL 声称 7 / zip=dist=bundle 9；`check_dist.REQUIRED` 补齐 DATA-MODEL.md / CLI-CONTRACT.md / IT-WHITELIST.md 至 9）；**2026-12-15 ATO-2026-007 更新：`install-python.cmd` 仅入 zip/dist/bundle → zip=dist=bundle 10，install/skill 保持 7；`check_dist`/`check_install` `REQUIRED` 10（+install-python.cmd）且 `check_install` 复用 `REQUIRED_WHEELS` 13 包；build AST 含 `install-python.cmd` 字面量**；`run --driver` 完整静态契约（`node|pytest`/默认 `runner.kind`/显式覆盖/只选执行器不重新生成/非法或无值 `usage.bad-value`）与 `recon --driver` 合法值/默认/usage 静态绑定（**recon 非法值行为未改、错误码表不承诺**）；N10 旧文案否定；变异测试覆盖。**边界**：不含参数表重构（旧 #5 = 现欠账 #4 保留）、生成图过期检查（004 DECISION-002 仍走 renderer 重跑 + 视觉证据）、重型行为框架。 |
| N2 | `results.json.setup.login` 语义 | 2026-12-15 ATO-2026-005（#101/#102）完成：固化“`setup.login` 取项目最近一次成功 `login`（含 `--save-only`）写入的 `.aat/login/state.json`，不校验本轮 `browser.authState` 或登录态是否仍有效；`setup.recon` 只收被 plan 引用到锚点且有 `runId` 的 facts；是最近准备步骤引用，不代表本轮实际使用”；report/report_html 有 setup 时附说明（无 setup 输出不变）；docs/01/02/03/04/09/README 与测试同步。**行为未改**（仅报告说明）。 |
| N10 | SKILL_MD `browser.cli` / `AATPY_NODE` 文案 | 2026-12-15 ATO-2026-005（#101/#102）完成：`aatpy/cli/commands/install.py:239` 单行替换为 `AATPY_NODE`/`vendored_cli()` 优先、**不会自动改 `browser.cli`**、非随包环境才需 Node/npx 或显式配置（`install.py:448` 不变）；docs/02:102、本表 #7、DELIVERY-PROFILE Unverified 对齐；N6 加旧句否定检查。 |

## 不做（明确放弃）

- `log prune` / `log recurring` / `log reindex`：日志按 run-id 分文件，清理交给使用者
- JSON Schema 目录与 `migrate` 命令：结构变化靠 `schemaVersion` + 重跑 `gen`
- 多 adapter 与"换栈只改配置"：当前单栈实现，换栈按 [`docs/archive/05-ADAPTERS.md`](archive/05-ADAPTERS.md) 改文件
- 用例管理系统（不建库、不做 Web 界面、不做权限）
- 跨浏览器矩阵（公司场景只要本机 Chrome / Edge）

## 文档与实现不一致时的规矩

以代码为准，**回来改文档**；实现中发现文档里的设计不可行，先在文档里说明原因再改代码。
理由：这套东西的可信度建立在"契约稳定"上，代码悄悄漂移比慢一周严重得多。

`python3 -m aatpy version` 输出的 `implemented` 列表是"当前真正可用的命令"的唯一来源——文档里写了、这里没有，就是文档错了。

> 最后核对：v0.10.3 · 2026-12-28 · 对应 aatpy 22 命令 / 1132 测试
