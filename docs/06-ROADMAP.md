# 06 · 路线图与现状

文档先行，实现分级。每一级都写**可执行的验收命令**，验收不过就不算完成——避免"看起来做完了"。

当前版本 **v0.9.0**：21 个命令全部已实现，677 项 unittest 全绿（26 个测试文件），唯一实现是 `aatpy/`（Python 3.10+）。
本文件只写**现在真实的状态**；历史演进（含旧栈时期）看 [`CHANGELOG.md`](../CHANGELOG.md)。

## 分级与状态

| 级别 | 交付 | 状态 | 验收命令 |
|---|---|---|---|
| **M0 骨架** | 入口、参数、错误模型、日志、退出码 | 已实现 | `python3 -m aatpy version` / `python3 -m aatpy log list` |
| **M0.5 输入源** | `ingest`（`--probe`）、cases/manual/index 三份产物、零依赖 zip+XML | 已转正 | `python3 -m aatpy ingest --source test/fixtures/svn-repo --probe` |
| **M1 事实层** | `recon`（锚点事实卡，跨命令会话/登录态）、`login`（验证码续跑/密码安全/--save-only）、`decide`（唯一写入口） | 已实现 | `python3 -m aatpy recon --url <url>`（需要浏览器；默认 CLI 驱动） |
| **M2 生成与执行** | `plan draft/fill/lint/lock`、`gen`（pytest / Node 双渲染器）、`verify`、`run`（pytest / Node 执行器） | 已实现 | `python3 -m aatpy plan lint` → `gen` → `verify` → `run --smoke` |
| **M3 归因与交付** | `triage`、`report`（`--html` / `--check` / 准备步骤 setup） | 已实现 | `python3 -m aatpy report --html --check` |
| **M4 运维** | `session`、`pipeline`、`replay`、`install`、`do`、`smoke`、`status`、`log`、漂移检查、677 项测试 | 已实现（见"不做"） | `python3 tools/check.py` / `python3 -m aatpy pipeline --check` / `python3 tools/check_drift.py` |

## M0 · 骨架

- `aatpy/__main__.py`：Python 版本闸（< 3.10 → `env.python-too-old`，exit 3）
- `aatpy/cli/main.py`：解析 → 建日志 → 调命令 → 渲染 → 收口退出码（全仓唯一出口）
- `aatpy/cli/args.py`：极简 `--flag value` 解析
- `aatpy/cli/registry.py`：21 个命令的懒加载表
- `aatpy/core/errors.py`：`AatError` + `EXIT` + code 前缀映射
- `aatpy/core/audit.py`：run-id、JSONL 追加、凭据脱敏、2KB 截断
- `aatpy/core/config.py` / `paths.py`：配置默认值、项目根（不向上搜索）

验收：

```bash
python3 -m aatpy version             # 21 个命令
python3 -m aatpy log list            # 有日志才说明入口通了
python3 -m aatpy nope                # exit 2 + usage.unknown-command（不许返回 0）
```

## M0.5 · 输入源（已转正）

零依赖解析器：`aatpy/ingest/{zip,xml,xlsx,docx,columns,index}.py`，约 800 行，含 `.xls`/`.doc` 的明确拒绝。
产物结构见 [`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md)，规则与限制见 [`docs/07-INPUTS.md`](07-INPUTS.md)。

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

- `aatpy/cli/commands/session.py`：`session new`（一个会话一个目录，见 [`docs/10-PARALLEL.md`](10-PARALLEL.md)）
- `aatpy/cli/commands/pipeline.py`：gen → verify → run → [triage] → report 一条命令
- `aatpy/cli/commands/replay.py`：`python -m playwright show-trace`
- `aatpy/cli/commands/install.py`：装到 `~/.dsh/skills` / `~/.codebuddy/skills` / `--to <目录>`，复制 requirements / requirements-pytest / USAGE / DATA-MODEL / CLI-CONTRACT 与内嵌技能说明
- `aatpy/cli/commands/status.py`：当前进度 + 下一步 + 跑偏警告
- `tests-py/`：26 个测试文件，677 项 unittest（离线可跑，不需要浏览器/Node）

验收：

```bash
python3 tools/check.py                    # Ran 677 tests … OK
python3 tools/check_docs.py               # 文档 + 漂移检查 0 问题
python3 -m aatpy session new --name 冒烟  # sessions/<时间戳>-冒烟/
python3 -m aatpy pipeline --check         # 有失败或闸门问题 → exit 1
```

## 已知欠账（下一轮该修）

按影响排序，全部是**代码/环境**问题（文档已按现状写）：

| # | 欠账 | 现在什么样 | 建议 |
|---|---|---|---|
| 1 | 多会话并发验证 | 两会话并发 `pipeline` 只有 mock 测试，没有真实并发验证 | 补一条真实并发集成测试 |
| 2 | 真实 CLI / Chrome 端到端 | `@playwright/cli` 的 `dialog-accept`、命名会话跨进程保持、`open`/`goto` 复用、真实 `run`/`smoke` 只在 fake CLI/单测验证 | 在具备环境的机器上补手工/集成验证（见 [`docs/11-FIELD-FEEDBACK.md`](11-FIELD-FEEDBACK.md)） |
| 3 | Windows 实测 | 离线包按 Windows 打包，未做完整真机回归（GBK 控制台、`aatpy.cmd` 真机） | 在目标机跑一遍 `doctor` → `login` → `pipeline` |
| 4 | 参数表三处维护 | `args.py` 的 `COMMAND_FLAGS`、命令文件的 `meta`、`main.py` 的 `SUMMARY` 各有一份 | 加命令时容易漂移；`tools/check_drift.py` 已把命令/参数与文档对账，但 `meta` 仍未消费 |
| 5 | 会话进程清理 | 默认会话 keep-open，不自动清理残留浏览器进程 | 用 `do close` 显式收尾；如需自动清理需单独设计 |
| 6 | 密码填表残余 | `--password-env`/`--password-stdin` 不进日志与 shell 历史，但填表 JS 仍经子进程参数传给 CLI | 在 CLI 支持 stdin/文件传值前，文档明示本机进程列表可见 |
| 7 | 默认 `browser.cli` 依赖 npx | 默认命令 `npx -y @playwright/cli`；随包/离线环境由 `AATPY_NODE` 指向 `node_modules`，`vendored_cli()` 优先用随包 CLI，不会自动改 `browser.cli`；非随包环境才需 Node/npx 或显式 `browser.cli` | 文档与 `SKILL_MD` 已校正（`AATPY_NODE` 优先；不改行为） |

### 已登记延后（owner + trigger；本 Mission 不扩范围）

| ID | 项 | 现状 | Owner | Trigger |
|---|---|---|---|---|
| R3b | 离线 Python 栈 wheels | `requirements-pytest.txt` 已随 install/离线包复制、`check_install`/`check_dist` 已要求，但离线包只带默认 Node 栈的 `node/node_modules`，不含 Python 栈 wheels | DEV-01 + ORCH-01 | 首次出现「必须离线用 Python 执行器」的机器/需求时（构建机下载 win_amd64 wheels 并扩展 `check_dist.REQUIRED_WHEELS`） |
| N7 | 证据边界（页面文本 / path 段 / raw 报告 / test-results / trace / shots index / plan·smoke 输入） | **Owner-Agent 明确接受为 documented evidence-boundary residual（不构成 R10 豁免）；2026-12-15 ATO-2026-006 已收窄输出面（N7-A），N7-B 保留 accepted residual（不整项关闭）**。**N7-A 已修（含 CODE-REVIEW-001 B2/O1）**：新 run `results.json` 的 `cases[].shotIndex[].label` 写盘前经 `redact_label` 清洗（pytest/Node 统一；`fill`/`upload`/`select` 非锚点值→`***`，多行 `完成：` 标签同样结构遮罩；`press` 非标准键→`***`；`goto`/`waitForResponse` 仅洗 URL 凭据、保留 path/host/`phone=`；锚点/标准键/断言/业务标签保留）；`report` 的 `summary.md`/`report.html` 渲染时清洗 labels（旧 dirty results 也覆盖）；`test-report/evidence/shots/index.jsonl` 复制时逐行清洗 label（旧 run 再洗；**JSON 语法坏行、非对象行、`label` 非字符串/缺失行按坏行跳过**；合法 object+字符串 label 行保留其余字段）；PNG/trace 字节不变；源 `.aat/runs/<id>/shots/index.jsonl` 保持 raw、旧 results/旧 `.aat` 不迁移；**当前 run 无源 `shots/index.jsonl` 时上一轮归档 index 不会被清理（既有不批量删除行为）**，外发前重新生成报告或清理旧 `test-report/`。**N7-B 保留原文**：源 shots index、旧 `results.json`、旧 `.aat`、`raw/`、`test-results/`、`trace.zip`、PNG、Node 原始 events、页面正文/snapshot 节点/facts 锚点 `name`/`locator`、`recon --url` path 段、非 URL `--name`/`--save`、plan/smoke 输入及其派生标签、生成 `tests/` 标签；`report` 只复制/清洗 events（URL/凭据）、summary/HTML、labels/evidence index；`.aat/` 与 `test-report/` 外发前必须自审；不宣称 raw/trace/PNG 自动脱敏 | DEV-01 + DISC-01 | 首次需要外发含敏感路径/页面文本/raw/trace/PNG/旧 `.aat`/generated tests 标签的证据时，或 v1.0 前评估 raw/trace/源 index/旧 run 清理策略 |
| N8 | 安全扫尾（① 相对 URL / ③ 嵌套 URL；②④⑤ residual；⑥ 归并；N9 不重开） | 2026-12-15 ATO-2026-006（#104/#105）完成主路径；**CODE-REVIEW-001 B2/O1/O2/O3 + CODE-REVIEW-002 B1-A/B1-B 收口**：**① 已修（有界）**：`redact_text`/`scrub_text`/`redact_record` 与 `templates/evidence.py` 扩到绝对 + 受限相对 URL（`/path?...`、`/path#...`、`?...=`、`#/route?...`、`#key=value`、`//host/...`、裸 `path?...`/`path#...`），仅遮 userinfo/敏感 query/fragment，path/host/`phone=`/非敏感参数/JS 保留；`do` click/fill/press 的 `url_secrets` 去掉 `"://"` 限制。**B1-A/B1-B（已修，CODE-REVIEW-002）**：known 值整段替换回退 old-main——**完整/绝对 URL 已知值整段 `***`**（old main R10：后接句末/中文标点/`:`/`/more`/`.&phone` 等仍整段；敏感参数值后接 token 续写字符时暂缓、由 URL span 兜底）；**结构/片段/前缀相对 known 值**（`/`、`?`、`#`、`//`、`x?`、`?token=`、`#token=`、`/p?token=S`、`?token=S`、`p?token=S`、`#token=S` 等）**不整段替换、不删 `?`/`#`/`//`**，交由 URL span（多参数/短 token/嵌套 next/逗号分隔）；`do fill` e2e 无 `token=AB`/`u:pass`/`INNER88` 泄漏；R10 完整 URL、R7 host/`phone=`、R1–R9 保持；known-value 扩展回退 old-main（Owner 授权 fallback 口径），①/③ URL span 主路径保留；**③ 已修（有界，B1-A/B1-B/O2 收口）**：`redact_url`/`_redact_query`/`_redact_fragment` 对**可识别 URL 形态**的非敏感参数值（含 `://` 任意 scheme、`//`/`/`/`?`/`#` 开头或 `path?`/`path#`；raw/一次 decode）递归脱敏内层 userinfo/敏感项，depth ≤2；保留外层 key/内层非敏感/路径/`phone=`；编码值一次 decode+脱敏+`quote(safe="")` 回写；`url_secrets` 递归（raw/decoded；`<3` 阈值不变）；模板同步。**② 保留 accepted residual**：`<3` 短值不用于已知值/裸片段替换（完整 URL 敏感参数仍结构遮罩，与长度无关）；**④ 保留**：不迁移/不重写旧 `.aat/logs`/旧 run/旧 results/旧 source index，`report`/`log show` 读取/复制再脱敏；**⑤ 保留**：`baseUrl` 仍透传 `--base-url`/生成 `playwright.config.ts`（运行必需），输出/audit/report/doctor 脱敏保持；**⑥ 归并**：shot 标签/shots index → N7-A，raw/test-results/trace/PNG/Node raw events → N7-B，不重复计项；**N9 不重开**（仅回归/描述同步）。**明确 residual（不宣称“任意 URL 形态/全部已洗”）**：嵌套 scheme-less/裸 userinfo（`next=alice:secret@site.example/path?token=...` 整段保留）；混合编码内层 path（`next=https://u:p@h/path%3Ftoken%3D...` 外层 userinfo 去掉、编码 token 留 path）；顶层 percent-encoded userinfo（`https://alice%3Asecret%40h/...` 编码 userinfo 保留、token 遮罩）；`goto alice:secret@host/...` 的 username 部分保留（password/token 遮罩）；depth>2、双重/多重编码、非 URL/opaque 内层、内层 path 秘密、顶层非 http(s) scheme、自由文本裸 `user:pass@host`、空白/引号截断/畸形超长、裸 `token=ab`；`url_secrets` 对 scheme-less `alice:secret@host` 不收集 username（O7；已列 residual）。不改阈值/运行期/CLI/配置/生成物 | DEV-01 + DISC-01（②④）；DEV-01 + ORCH-01（⑤） | ②：v1.0/安全加固需求或业务明确接受短值全局替换误伤时；④：v1.0/首次需要清理旧 run/迁移工具时；⑤：首次出现“运行期也不得暴露 baseUrl 凭据”需求或 v1.0 前评估凭据注入/隐藏方案；①/③ 更深/多重编码/裸 userinfo 等按上列 residual 另立加固需求 |
| N9 | auth-state 非注入步骤错误的静态 JS / 裸片段边界（CODE-REVIEW-001 O1；非凭据泄漏） | 非注入步骤（`launch`/`new_page`/`goto`/`collect`/`shot`/`close`）的通用异常走 `scrub_text(auth_state_secrets + url_secrets)`：已知 auth-state 值与完整 URL（含 006 ①/③ 的受限相对/嵌套）凭据会被清洗，但不剥离脚本结构，可能保留静态 JS 关键字（`const stores`/`location.origin`/`sessionStorage.setItem`/`origin.startsWith`）或 URL 形态值的裸路径片段（如 `COOKIEURLSECRET`/`SSVALUE88`，非完整 URL 时 R4/R10 值替换不覆盖）；注入步骤（`new_context(storage_state)`/`add_init_script`）失败与校验路径只给固定安全摘要 / `target`+固定 reason（不含 state/JS）；真实 Playwright 不会把注入脚本/state 传入非注入步骤（T14）；测试在整份 state+script+脏 URL 回显下断言已知值/完整 URL 凭据 0 次、`phone=` 保留 | DEV-01 + DISC-01 | 下一轮安全加固或 v1.0 前；若要求非注入错误也不保留静态 JS/裸片段，则改为固定安全摘要或脚本清理（会降低排障细节，另立需求） |
| N11 | package-lock 根 `devDependencies` 与 `package.json` 漂移 | lock 根 `devDependencies`（`@playwright/cli ^0.1.26`、`@playwright/test ^1.66.0`、`playwright-core ^1.63.0`）与当前 `package.json` 无依赖字段的既有漂移；本 Mission 只对齐 `package-lock.json` 两处根版本（0.2.0→0.9.0），不修依赖树/不运行 npm，不声称依赖树与 `package.json` 一致 | DEV-01 + ORCH-01 | 首次依赖清理/锁文件维护 Mission，或首次 npm/发布打包变更时 |

### 已关闭（保留记录）

| ID | 项 | 完成记录 |
|---|---|---|
| G5 | `docs/assets/**` 架构图与 `tools/render_arch.py` 过期 | 2026-12-15 ATO-2026-004（#98/#99）完成：重写 `render_arch.py` 并重生成 4 个 assets（v0.9.0 / 21 命令 / 677 测试 / 26 个测试文件）；五层/真实边界、命令数据流、阶段 0 + 八阶段（doctor → ingest → [login 2.5] → recon → plan → gen → run → triage → report，顺序与 `docs/01` 一致）/4 类硬停与 `docs/00/01/02/08` 同源；当前 G5 说明已同步；历史记录（`docs/11`、旧 CHANGELOG）不改；详见 CHANGELOG ATO-2026-004；当前计数随 ATO-2026-006 同步为 677 测试 / 26 文件（G5 记录保留历史完成事实）。 |
| #1 | 指纹键名 | 2026-12-15 ATO-2026-005（#101/#102）完成：`runner.fingerprint()` 新写 `python`（值等于 `sys.version.split()[0]`），新结果不含 `node`；`report` / `report_html` 共用 `python_version(run)` 按 `python → 旧 node → -` 回退读取，旧 run 原样可读；`results.json` / `plan` 的 `schemaVersion` 保持 1；不双写、不迁移；docs/03/05、tests、CHANGELOG 同步。 |
| N6 | 漂移检查的语义覆盖 | 2026-12-15 ATO-2026-005（#101/#102）完成：`tools/check_drift.py` 新增唯一 `INSTALL_ASSET_MAP`（install 7 / SKILL 声称 7 / zip=dist=bundle 9；`check_dist.REQUIRED` 补齐 DATA-MODEL.md / CLI-CONTRACT.md / IT-WHITELIST.md 至 9）；`run --driver` 完整静态契约（`node|pytest`/默认 `runner.kind`/显式覆盖/只选执行器不重新生成/非法或无值 `usage.bad-value`）与 `recon --driver` 合法值/默认/usage 静态绑定（**recon 非法值行为未改、错误码表不承诺**）；N10 旧文案否定；变异测试覆盖。**边界**：不含参数表重构（旧 #5 = 现欠账 #4 保留）、生成图过期检查（004 DECISION-002 仍走 renderer 重跑 + 视觉证据）、重型行为框架。 |
| N2 | `results.json.setup.login` 语义 | 2026-12-15 ATO-2026-005（#101/#102）完成：固化“`setup.login` 取项目最近一次成功 `login`（含 `--save-only`）写入的 `.aat/login/state.json`，不校验本轮 `browser.authState` 或登录态是否仍有效；`setup.recon` 只收被 plan 引用到锚点且有 `runId` 的 facts；是最近准备步骤引用，不代表本轮实际使用”；report/report_html 有 setup 时附说明（无 setup 输出不变）；docs/01/02/03/04/09/README 与测试同步。**行为未改**（仅报告说明）。 |
| N10 | SKILL_MD `browser.cli` / `AATPY_NODE` 文案 | 2026-12-15 ATO-2026-005（#101/#102）完成：`aatpy/cli/commands/install.py:239` 单行替换为 `AATPY_NODE`/`vendored_cli()` 优先、**不会自动改 `browser.cli`**、非随包环境才需 Node/npx 或显式配置（`install.py:448` 不变）；docs/02:102、本表 #7、DELIVERY-PROFILE Unverified 对齐；N6 加旧句否定检查。 |

## 不做（明确放弃）

- `log prune` / `log recurring` / `log reindex`：日志按 run-id 分文件，清理交给使用者
- JSON Schema 目录与 `migrate` 命令：结构变化靠 `schemaVersion` + 重跑 `gen`
- 多 adapter 与"换栈只改配置"：当前单栈实现，换栈按 [`docs/05-ADAPTERS.md`](05-ADAPTERS.md) 改文件
- 用例管理系统（不建库、不做 Web 界面、不做权限）
- 跨浏览器矩阵（公司场景只要本机 Chrome / Edge）

## 文档与实现不一致时的规矩

以代码为准，**回来改文档**；实现中发现文档里的设计不可行，先在文档里说明原因再改代码。
理由：这套东西的可信度建立在"契约稳定"上，代码悄悄漂移比慢一周严重得多。

`python3 -m aatpy version` 输出的 `implemented` 列表是"当前真正可用的命令"的唯一来源——文档里写了、这里没有，就是文档错了。

> 最后核对：v0.9.0 · 2026-12-15 · 对应 aatpy 21 命令 / 677 测试
