# 08 · 实现架构

> 本文是 [`docs/00-ARCHITECTURE.md`](00-ARCHITECTURE.md) 的**落地版**：00 讲"为什么这么分"，本文讲"文件放哪、谁能 import 谁、出错从哪出去"。
> 事实来源是仓库本身；目录树用 `ls aatpy/` 生成，改了代码要同步本文。

## 一句话

`aatpy/cli/main.py` 只做四件事：解析、建日志、调命令、收口退出码。其余全部下沉到 `aatpy/core/`、`aatpy/ingest/`、`aatpy/templates/`。

## 目录与归属（真实树）

```text
agent-auto-test/
├── aatpy/
│   ├── __init__.py            __version__ = "0.9.0"
│   ├── __main__.py            python -m aatpy 入口：Python ≥3.10 闸 + main(sys.argv[1:])
│   ├── cli/
│   │   ├── main.py            解析 → 建 logger → 调命令 → 渲染 → 退出码（全仓唯一出口）
│   │   ├── args.py            argv → {command, sub, positional, flags} + 参数白名单 COMMAND_FLAGS
│   │   ├── registry.py        COMMANDS 表（21 项）+ load() + implemented()
│   │   └── commands/          一命令一文件：version doctor ingest plan gen verify run triage
│   │                          decide report pipeline recon log replay init session install
│   │                          do login smoke status
│   ├── core/
│   │   ├── errors.py          AatError / EXIT / content() usage() env()
│   │   ├── paths.py           project_root / aat_dir / runs_dir / logs_dir / to_rel
│   │   ├── config.py          DEFAULTS + 深合并一层
│   │   ├── audit.py           run-id / JSONL 追加 / 凭据脱敏 / 2KB 截断 / create_logger
│   │   │                      EVENTS（6 类）/ BrowserAudit / redact_argv
│   │   ├── browser_session.py 浏览器会话名解析 / browserSessionId（bs-+sha256[:12]）
│   │   ├── clidriver.py       @playwright/cli 驱动：open/navigate/dialog/current_url/run-code/save_state
│   │   ├── setup_refs.py      准备步骤引用：login/recon runId → results.json.setup
│   │   ├── redact.py          URL 与凭据字段脱敏（日志与证据共用）
│   │   ├── anchors.py         COLLECT_JS / to_anchor / dedupe / page_slug
│   │   ├── annotate.py        候选锚点标注图（生成 HTML，用浏览器截图）
│   │   ├── facts.py           读 .aat/facts/*.json
│   │   ├── vocab.py           断言/动作唯一词表（ASSERTS/ACTIONS/CUSTOM_LANGUAGES）
│   │   ├── plan.py            case_asserts / custom_language / lint() / schema_violations() / plan_hash()
│   │   ├── draft.py           .aat/sources/cases.json → plan 草稿
│   │   ├── match.py           中文步骤 → {action,target,value} → 锚点
│   │   ├── fill.py            草稿 + 源用例 + facts → 可跑清单 + 问题清单
│   │   ├── gen.py             锚点/断言 → pytest 代码；幂等写盘；手改检测
│   │   ├── gen_node.py        锚点/断言 → @playwright/test TS 代码 + config/auth 辅助
│   │   ├── node_runner.py     跑 Node 执行器并把 JSON 报告归一成 run 结构
│   │   ├── runner.py          拼 pytest 命令 / 解析 json-report / 收 trace / 环境指纹
│   │   ├── triage.py          RULES / classify() / triage_run() / apply_decisions()
│   │   ├── decide.py          决策校验与落盘 / load_decisions()
│   │   ├── report.py          summary.md 渲染 + check() 九条闸门
│   │   ├── report_html.py     自包含 HTML 报告
│   │   └── net.py             HEAD 探活（直连，不走系统代理）
│   ├── ingest/
│   │   ├── index.py           扫描 → 解析 → 写 cases/manual/index 三份 JSON
│   │   ├── columns.py         列名同义词 + 归一（唯一可调项）
│   │   ├── xlsx.py            零依赖 xlsx（zip + XML + 共享字符串 + 样式日期）
│   │   ├── docx.py            零依赖 docx（标题/编号/表格/图片/引文）
│   │   ├── zip.py  xml.py     最小 zip / XML 读取
│   │   └── __init__.py
│   └── templates/
│       ├── evidence.py        拷进项目的证据层（shot / _Collector / install）
│       └── evidence.ts        Node 执行器的证据层（shot 等）
├── tests-py/                  26 个测试文件，677 项 unittest（离线可跑）
├── docs/                      00–11 + assets/
├── scaffold/                  可跑的示例工程（本地 demo 站点 + 用例）
├── tools/                     check.py · check_docs.py · check_drift.py · check_labels.py
│                              build_doc.py · render_arch.py · build-offline-bundle.py · make-fixtures.py
├── test/fixtures/svn-repo/    真实样例：Excel 用例表 + Word 手册
├── pyproject.toml             包定义（name=aatpy，console_scripts: aatpy）
├── package.json               只是脚本包装（check/docs/labels 都调 python3），运行不依赖 Node
├── requirements.txt           核心零依赖说明；Python 执行器依赖在 requirements-pytest.txt
└── LICENSE                    MIT
```

`docs/`、`scaffold/`、`tests-py/` 属于本仓库，不进安装产物；`install` 复制 `aatpy/`、技能说明（内嵌 `SKILL_MD`）与 `requirements.txt` / `requirements-pytest.txt` / 使用说明（USAGE）——这三项是**必需资产**（缺失即 `content.source-missing`）；数据模型（DATA-MODEL）/ 命令行契约（CLI-CONTRACT）存在时复制。

> 2026-12-15 已重生成：三张图与 `architecture.html` 由 `tools/render_arch.py` 生成（v0.9.0 / 21 命令 / 677 测试 / 26 个测试文件），与 [`docs/00-ARCHITECTURE.md`](00-ARCHITECTURE.md) 同源（G5 关闭，见 [`docs/06-ROADMAP.md`](06-ROADMAP.md) 与 [`CHANGELOG.md`](../CHANGELOG.md)）；阶段顺序与 [`docs/01-WORKFLOW.md`](01-WORKFLOW.md) 一致（阶段 0 建目录 → 八阶段 + 可选 login 2.5 位于 ingest 与 recon 之间）。

## 依赖规则

| 从 \ 到 | `core` | `ingest` | `templates` | `cli` | 标准库 | 第三方 |
|---|---|---|---|---|---|---|
| `core` | ✅ 同层 | ❌ | ❌ | ❌ | ✅ | ❌（`annotate.py` 例外，见下） |
| `ingest` | ✅ 仅 `core.audit`（sha256）与 `core.config`（同义词覆盖） | ✅ | ❌ | ❌ | ✅ | ❌ |
| `cli` | ✅ | ✅ | ✅（读模板文本） | ✅ | ✅ | ❌ |
| `tests-py` | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |

两条硬规则（**当前有一条没做到，如实标注**）：

1. **`core` 里不应该出现 playwright / 网络 / 子进程** —— 现状：`core/annotate.py:58` 直接 `from playwright.sync_api import …` 并 `chromium.launch`；`core/net.py:6-8` 用 `socket` + `urllib`；`core/runner.py:8` 有未使用的 `import subprocess`。这些是已知欠账（修法见 [`docs/05-ADAPTERS.md`](05-ADAPTERS.md)），文档不假装它们不存在
2. **退出码只能从 `main.py` 出** —— 现状：✅。命令通过返回 `{"data","exitCode"}` 或抛 `AatError` 表达结果，没有命令自己 `sys.exit`

## 错误模型

`aatpy/core/errors.py`：

```python
EXIT = {"OK": 0, "CONTENT": 1, "USAGE": 2, "ENV": 3, "HUMAN": 4}

class AatError(Exception):
    def __init__(self, code, message, fix="", detail=None): ...
    @property
    def exit_code(self) -> int:
        prefix = self.code.split(".")[0]
        return {"content": 1, "usage": 2, "env": 3, "human": 4, "internal": 1}.get(prefix, 1)
```

`code` 是"字符串前缀 + 细节"，`exitCode` 由前缀推导，调用方不用记数字：

| code 前缀 | exitCode | 典型 |
|---|---|---|
| `usage.*` | 2 | 未知命令/子命令、缺参数、决策字段不合法 |
| `content.*` | 1 | lint 不过、用例失败、没跑成、闸门问题 |
| `env.*` | 3 | 没 playwright、没 pytest、没浏览器、站点连不上、schema 太新 |
| `human.*` | 4 | `login` 的 `human.captcha-required` / `human.login-timeout`（需人工介入） |
| `internal.*` | 1 | 未预期异常（`fix` = "这是 bug，请附 `.aat/logs/` 里的日志提 issue"）；与 `content.*` 同为 1，靠 `code` 区分 |

`fix` 必须是**一句可执行的话**，不许写"请检查环境"。

## 一次命令的数据流

```text
argv
 └─ cli/args.parse                → {command, sub, positional, flags}
     └─ cli/main.main
         ├─ project_root(--cwd)    → Path（不向上搜索）
         ├─ 未知命令？             → usage.unknown-command（exit 2，无日志）
         ├─ 未知参数？             → usage.unknown-flag（exit 2，无日志）
         ├─ registry.load(cmd)     → 命令模块
         ├─ load_config(root)      → config（坏 JSON → content.config-bad，无日志）
         ├─ create_logger(...)     → .aat/logs/<run-id>.jsonl 的 command.start
         ├─ commands/<cmd>.run(ctx)→ 读产物 / 调 core / 写产物
         │    ├─ 正常：{"data":…, "exitCode": 0|1|3}
         │    └─ 异常：raise AatError(...)（或未预期异常 → internal.unexpected）
         ├─ flags["json"] ? 单行 JSON : render(data)（或 indent=2 的 JSON）
         ├─ logger.end(code, {durationMs[, error]})
         └─ return code
```

`--json` 时**先输出再收口**：`render` 抛异常也还会走异常分支写 `command.end`，不会出现"一次调用两条 `command.end`"。

## 命令模块契约

一个命令文件长这样（`aatpy/cli/commands/<name>.py`）：

```python
meta = {"name": "verify", "summary": "检查生成物与规范", "usage": "aatpy verify [--json]"}

def run(ctx) -> dict:          # 必须
    return {"data": {...}, "exitCode": 0}

def render(data) -> str:       # 可选；没有就退回 indent=2 的 JSON
    return "…"
```

- `ctx` = `{flags, sub, positional, root, command, log?}`；`log` 是 `Logger`（`--no-log` 时不存在）
- 抛 `AatError` 表达错误，返回 `exitCode` 表达"内容不达标"
- 文件顶部的 `meta` 目前**没有消费方**（帮助文案在 `cli/main.py` 的 `SUMMARY`，命令表在 `registry.py` 的 `COMMANDS`）——加命令要改这三处

## 本地脚本（不依赖第三方）

| 脚本 | 作用 |
|---|---|
| `tools/check.py` | 全仓 `compileall` + `unittest discover -s tests-py` |
| `tools/check_docs.py` | 文档编号连续、首行 `# NN · 标题`、链接与正文引用存在、过时说法、口径一致、测试计数；并调用 `tools/check_drift.py` |
| `tools/check_drift.py` | 代码 vs 契约文档/README/SKILL 的漂移：命令/参数/布尔集/词表/事件/章节词/SKILL token/计数/版本 |
| `tools/check_labels.py` | `.github/labels.yml` 与远端标签比对（`gh` 未登录时跳过） |
| `tools/build_doc.py` | 把 `docs/*.md` 合成单文件 HTML（`docs/agent-auto-test-设计文档.html`，gitignore） |
| `tools/render_arch.py` | 生成 `docs/assets/arch-*.svg` 与 `architecture.html` |
| `tools/build-offline-bundle.py` | 打 Windows 离线包（venv + 随包 `node/` + `requirements-pytest.txt` + `install.cmd`/`aatpy.cmd`；默认 Node 栈，文案与 IT 白名单对齐 Node 栈） |
| `tools/make-fixtures.py` | 生成 `test/fixtures/svn-repo` 的样例 Excel/Word |

`package.json` 里的 `npm run check` 只是串起前三个脚本，脚本体全是 `python3 …`。

## 产物与路径

| 路径 | 谁写 | 进版本库 |
|---|---|---|
| `plan.json` | 人 / 模型（`plan fill` 也会写） | **是**（"测什么"的唯一真相） |
| `plan.draft.json` | `plan draft` | 可选 |
| `.aat/config.json` | `init` / `session` / 人 | 否 |
| `.aat/session.json` | `session new` | 否 |
| `.aat/sources/*.json` | `ingest` | 否 |
| `.aat/facts/*.json`、`*.png` | `recon` | 否 |
| `.aat/questions/*` | `plan fill` | 否 |
| `.aat/plan.lock.json` | `plan lock` | 否（建议随 plan 一起评审） |
| `.aat/gen.json` | `gen` | 否 |
| `tests/**`、`support/**` | `gen`（`support/evidence.py` 也由 `init`/`session` 写） | **是** |
| `.aat/runs/<run-id>/` | `run` | 否（截图与 trace 体积大） |
| `.aat/decisions/*.json` | `decide` | 导出后可选留存 |
| `.aat/triage.json` | `triage --apply` | 否 |
| `.aat/login/*` | `login`（`question.json` / `state.json` / `captcha.png`） | 否（含登录态线索） |
| `.aat/explore/<ts>/` | `do` 的截图/快照/`actions.jsonl` | 否 |
| `.aat/logs/*.jsonl` | 所有命令 | 否 |
| `test-report/**` | `report` | 视项目而定 |

路径规则：一律相对项目根、正斜杠；跨盘符时退回绝对路径（`session._rel` / `ingest.index._rel` 各有一份，行为一致）。

## 测试策略

| 文件 | 测什么 | 需要浏览器 |
|---|---|---|
| `test_audit.py` | 日志字段、run-id、脱敏、`--json` 与 `--no-log` | 否 |
| `test_redact.py` | URL userinfo / 凭据参数 / 文本内 URL；R1 错误文本清洗；R4 `auth_state_secrets`；R7 `url_secrets`；**R10 URL 形态/URL 内已知敏感值替换顺序与 R7 host 诊断保留**；R8 fragment/hash query + evidence 模板；G8 `main` 输出统一脱敏；report 写盘前兜底；**ATO-2026-006**：`LabelPolicyTest`（N7-A 标签策略/幂等/模板 parity）、`RelativeUrlTest`（N8 ① 受限相对 URL + 边界）、`NestedUrlTest`（N8 ③ 可识别 URL 形态/编码/depth≤2/递归 `url_secrets`）、`ShortValueBoundaryTest`（②）、`ResidualBoundaryTest`（④旧文件/⑤baseUrl 运行期）、`N7EvidenceCopyTest`（旧 run 再洗/源 raw/PNG+trace 字节/坏行）；**CODE-REVIEW-001 修复**：`KnownUrlBoundaryTest`（B1 结构/片段/前缀 known 值 + R10/R7 保持）、`NestedResidualBoundaryTest`（O2/O7 明列 residual）、`MultilineLabelBoundaryTest`（O1 多行标签）、`ShotsIndexBadRowTest`（B2 非对象/坏 label 行跳过 + O3 stale evidence index）；`test_browser_commands.KnownValueUrlBoundaryTest`（B1 `do fill` e2e 成功/失败/`--no-log` 结构/前缀 known 值）；**CODE-REVIEW-002 修复**：`R10KnownUrlRegressionTest`（B1-A 完整 URL 后接句末/中文标点/`:`/`/more`/`.&phone` old-main R10；B1-B 多参数/短 token/嵌套 next/逗号/结构 known 值 + URL span）5、`KnownValueMultiParamTest`（B1-A/B `do fill` e2e 多参数/短 token/嵌套 next/标点）3 | 否 |
| `test_plan.py` | lint 规则、lock、坏 JSON、schema 过新、草稿映射与分类推断 | 否 |
| `test_gen.py` | 代码生成、幂等、dry-run、manifest | 否 |
| `test_verify.py` | 五类违规、无清单报错、`forbidPatterns` | 否 |
| `test_runner.py` | 拼命令、解析报告、trace 归档、指纹 | 否 |
| `test_run.py` | 空跑拦截、pytest 退出码、证据聚合；G2 `--driver` 双向覆盖与非法值；**R7** 真实 `site-unreachable`/`collectError.stderr`/`cases[].error`/Node results 清洗 | 否（pytest 用假进程） |
| `test_triage.py` | 规则命中、apply 只认本轮、决策落盘 | 否 |
| `test_report.py` | 九条闸门、markdown 渲染、HTML、证据复制 | 否 |
| `test_evidence.py` | 截图索引、事件脱敏、caseId 归一 | 否 |
| `test_ingest.py` | probe/落盘、坏文件、警告码、CLI 退出码 | 否 |
| `test_session.py` | 建目录、命名归一、已存在、提示 | 否 |
| `test_commands.py` | init/install/log/replay 等命令级行为；R3 install 复制 `requirements-pytest.txt`、资产清单、`render` 文案 | 否 |
| `test_browser_session.py` | resolve_session / browserSessionId / BrowserAudit / redact_argv（含 `do fill` 位置值打码）/ --no-log | 否 |
| `test_browser_commands.py` | 假 CLI/假 Playwright 端到端：会话/弹窗/登录续跑/审计链/setup/报告；R1/R2/N3；R4 auth-state 超时/回显 JS（含 `--no-log`）；R5 原始文本分类；G8 URL 凭据脱敏；**R6** 默认 page 名矩阵；**R7** 4 命令 × 2 种无 scheme 片段 × 日志/`--no-log` 矩阵；**R8** fragment/hash query；**R9** explore 文本与 `do shot` URL 名；**R10** URL 形态敏感值回显零泄漏；**ATO-2026-003** recon pytest auth-state 成功/失败矩阵（FakePwEnv 捕获 `new_context(storage_state)`/`add_init_script` 顺序、cookies/localStorage/sessionStorage parity、优先级/路径、审计顺序、坏文件/缺失/不可读/目录/断链、flag/config 校验、`--no-log`、零泄漏） | 否 |
| `test_asserts_multi.py` | 断言数组、contains/notContains、custom language、双渲染器、闸门、旧 plan hash | 否 |
| `test_doctor_matrix.py` | runner.kind × browser.driver 矩阵、缺件、未知值、真实探针行为；R3 fix 文案；G8 `probe_target` URL 脱敏；**R7** 真实 `InvalidURL`（`secret@host`）在 `probe_target` 与 `doctor --json` 中零泄漏 | 否 |
| `test_drift.py` | 漂移检查 0 错误 + 9 类文档变异拦截 + check_docs 集成 | 否 |
| `test_clidriver.py` | CLI 驱动原语（current_url/is_open/navigate/dialog/storageState）；R4 超时安全摘要（不拼 JS/URL） | 否（mock 子进程） |
| `test_node_mode.py` | Node 渲染器、custom js、报告归一 | 否 |
| `test_match.py` / `test_net.py` | 步骤匹配、探活；R7 真实 `InvalidURL` 的 `why` 不含 userinfo 片段 | 否（net 用本地假服务器） |
| `test_p1b.py` | 错误路径专项：错误码/退出码/参数白名单/坏配置与坏事实卡/decide 脱敏 | 否 |
| `test_dist.py` | 离线包结构检查（无 zip 时跳过）；R3 `requirements-pytest.txt` 必备；G4 打包文案对齐 Node 栈 | 否 |

**泄漏回归矩阵（DECISION-002）**：006 的安全/证据矩阵由 Delivery 在 Code Review 前产出、并在 CODE-REVIEW-001（B1/B2/O1/O2/O3）与 CODE-REVIEW-002（B1-A/B1-B）修复后重出（`/tmp/ato-evidence/ato-2026-006/leak-matrix.md` 与 PR/EVIDENCE）：(a)–(e) + N7-A/N7-B/N8 ①–⑥ 行、应洗面 vs accepted raw 例外、成功/失败/`--no-log`、`.aat/**`/`--json`/stderr/report/explore/facts 扫描、canary、baseline R1–R10；`docs/08:225` 语义按 006 + CODE-REVIEW-001/002 更新：N7-A 已修（含 B2 坏行/O1 多行标签）/N7-B 保留；①/③ 有界修复（B1-A/B1-B 完整 URL old-main R10 + 结构/片段/前缀走 URL span / O2 明确 residual）；②④⑤ residual；N9 不重开。003 的 auth-state 泄漏回归（32 类 × cli/pytest，内容含 secret/JS/URL 片段）与 006 新增回归：`recon` auth-state 的坏文件矩阵（32 类 × cli/pytest，内容含 secret/JS/URL 片段）、缺文件、flag/config 校验、目录/不可读/断链 symlink、成功三值/URL-shaped state、以及 fake Playwright 在 launch/`new_context`/`add_init_script`/`new_page`/`goto`/`collect`/`shot`/`close` 各步回显 state/JS/脏 URL 的**已知值/完整 URL 凭据零泄漏**与 `--no-log` 变体（注入步骤无 state/JS；非注入步骤静态 JS 关键字/裸片段边界见 [`docs/06-ROADMAP.md`](06-ROADMAP.md) N9）均在 `test_browser_commands` 的 `ReconPytestAuthSuccessTest`/`ReconAuthStateValidationTest`/`ReconPytestAuthFailureTest`；R1–R10 既有回归保持在 `test_redact`/`test_browser_commands`/`test_net`/`test_doctor_matrix`/`test_run`；R10 的 URL 形态敏感值直测在 `test_redact.R10ScrubOrderingTest`、端到端在 `test_browser_commands.R10UrlShapedSecretsTest`；R6/R7/R8/R9 的阻断用例分别在 `test_browser_commands`（默认 page 名、无 scheme 回显、fragment、explore 文本）、`test_redact`（`url_secrets`/fragment/evidence/report/main）、`test_net`/`test_doctor_matrix`（真实 `InvalidURL`）、`test_run`（results 错误字段）覆盖；`assert_no_secret` 同时扫描 `.aat/facts`，文件名用 `assert_no_secret_paths` 单独扫描。

**离线可跑是硬约束**：`python3 tools/check.py` 不许依赖网络、浏览器、Node 或第三方依赖；浏览器命令用 `tests-py/fake_cli.py`（独立进程、状态落 JSON）模拟 `@playwright/cli`，doctor 探针全部可注入。真实 `@playwright/cli` + Chrome、真实 `run`/`smoke` 与 Windows 真机没有自动化覆盖——见 [`docs/06-ROADMAP.md`](06-ROADMAP.md) 的欠账表与 [`docs/11-FIELD-FEEDBACK.md`](11-FIELD-FEEDBACK.md)。

## 加一个命令要改哪

1. `aatpy/cli/commands/<name>.py`：`run(ctx)` + 可选 `render(data)` + `meta`
2. `aatpy/cli/registry.py`：`COMMANDS` 加一行
3. `aatpy/cli/main.py`：`SUMMARY` 加一行（帮助文案）
4. `aatpy/cli/args.py`：`COMMAND_FLAGS` 加一行白名单（否则任何 `--x` 都会被当成未知参数）
5. `tests-py/test_commands.py`（或新文件）：至少一条命令级行为测试
6. [`docs/02-CLI-CONTRACT.md`](02-CLI-CONTRACT.md) 与 [`README.md`](../README.md) 的命令表
7. `README.md` 与本文里的"21 个命令 / 677 测试 / 26 个测试文件"数字（`tools/check_docs.py` 会报错对账）
8. 跑 `python3 tools/check_docs.py` 与 `python3 tools/check_drift.py`：命令表/参数白名单/词表/事件/关键章节词/版本页脚必须与代码一致
9. 加断言/动作/事件/参数时，同步 `docs/02`（参数白名单与章节）、`docs/03`（断言/动作表）、`docs/04`（事件表）与内嵌 `SKILL_MD`

> 最后核对：v0.9.0 · 2026-12-15 · 对应 aatpy 21 命令 / 677 测试
