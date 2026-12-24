# 08 · 实现架构

> 本文是 [`docs/00-ARCHITECTURE.md`](../00-ARCHITECTURE.md) 的**落地版**：00 讲"为什么这么分"，本文讲"文件放哪、谁能 import 谁、出错从哪出去"。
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
│   │   ├── registry.py        COMMANDS 表（22 项）+ load() + implemented()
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
├── tests-py/                  28 个测试文件，1126 项 unittest（离线可跑）
├── docs/                      00–12 + assets/
├── scaffold/                  可跑的示例工程（本地 demo 站点 + 用例）
├── tools/                     check.py · check_docs.py · check_drift.py · check_labels.py
│                              build_doc.py · render_arch.py · build-offline-bundle.py · make-fixtures.py
├── test/fixtures/svn-repo/    真实样例：Excel 用例表 + Word 手册
├── pyproject.toml             包定义（name=aatpy，console_scripts: aatpy）
├── package.json               只是脚本包装（check/docs/labels 都调 python3），运行不依赖 Node
├── requirements.txt           核心零依赖说明；Python 执行器依赖在 requirements-pytest.txt
└── LICENSE                    MIT
```

`docs/`、`scaffold/`、`tests-py/` 属于本仓库，不进安装产物；`install` 复制 `aatpy/`、技能说明（内嵌 `SKILL_MD`）与 `requirements.txt` / `requirements-pytest.txt` / 使用说明（USAGE）——这三项是**必需资产**（缺失即 `content.source-missing`）；数据模型（DATA-MODEL）/ 命令行契约（CLI-CONTRACT）存在时复制。**`install-python.cmd` 与 `wheels/` 只留在离线包根，不进 install/skill**（N6 映射 install 7 / skill 7 / zip=dist=bundle 10；skill 通过 `--with-venv` 或自动复制 `.deps` 获得 Python 环境）。

> 2026-12-23 已重生成：三张图与 `architecture.html` 由 `tools/render_arch.py` 生成（v0.9.19 / 22 命令 / 1126 测试 / 28 个测试文件），与 [`docs/00-ARCHITECTURE.md`](../00-ARCHITECTURE.md) 同源（G5 关闭，见 [`docs/06-ROADMAP.md`](../06-ROADMAP.md) 与 [`CHANGELOG.md`](../../CHANGELOG.md)）；阶段顺序与 [`docs/01-WORKFLOW.md`](../01-WORKFLOW.md) 一致（阶段 0 建目录 → 八阶段 + 可选 login 2.5 位于 ingest 与 recon 之间）。

## 依赖规则

| 从 \ 到 | `core` | `ingest` | `templates` | `cli` | 标准库 | 第三方 |
|---|---|---|---|---|---|---|
| `core` | ✅ 同层 | ❌ | ❌ | ❌ | ✅ | ❌（`annotate.py` 例外，见下） |
| `ingest` | ✅ 仅 `core.audit`（sha256）与 `core.config`（同义词覆盖） | ✅ | ❌ | ❌ | ✅ | ❌ |
| `cli` | ✅ | ✅ | ✅（读模板文本） | ✅ | ✅ | ❌ |
| `tests-py` | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |

两条硬规则（**当前有一条没做到，如实标注**）：

1. **`core` 里不应该出现 playwright / 网络 / 子进程** —— 现状：`core/annotate.py:58` 直接 `from playwright.sync_api import …` 并 `chromium.launch`；`core/net.py:6-8` 用 `socket` + `urllib`；`core/runner.py:8` 有未使用的 `import subprocess`。这些是已知欠账（修法见 [`docs/archive/05-ADAPTERS.md`](05-ADAPTERS.md)），文档不假装它们不存在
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
| `tools/build-offline-bundle.py` | 打 Windows 离线包（venv + 随包 `node/` + `requirements-pytest.txt` + 13 包 Python 栈 win_amd64 wheels + `install.cmd`/`install-python.cmd`/`aatpy.cmd`；默认 Node 栈；空 `requirements.txt` 跳过 pip、`WINDOWS_ONLY` 显式下载；README-offline/IT 动态；`--no-node` 仍下载 wheels/生成 install-python/过 `check_dist`；真实 `--no-node` 构建与 T14 边界见 docs/06 R3b） |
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

## 资产目录 / provenance / compare（#146，v0.9.13）

- `aatpy/core/assets.py`：白名单收集（`plan.json`/`.aat/config.json`/`.aat/plan.lock.json`/`.aat/decisions/<scope>.json`/`.aat/sources/{cases,manual,index}.json`/`.aat/facts/*.json`）、凭据扫描（JSON 键/auth-state 结构/URL userinfo+敏感参数/文件名）、config 白名单 + 规范 JSON、`browser.authState` 剔除+warning、`sha256-manifest-v1`、source sha256、anchor `{id:locator}` 摘要、lock 校验与原样带入、目标/原子性、`export/import/verify`、`compute_provenance`、`asset_overlay`、`check_gen_asset_meta`；`aatpy/cli/commands/assets.py` 为第 22 命令。
- `aatpy/core/compare.py`：`build_compare`（summary/cases 迁移/provenance/collectError/warnings）与固定 `test-report/compare.md` 模板；`aatpy/cli/commands/report.py` 的 `--compare` 仅写独立 compare.md 并回 `comparePath`/`compare`；默认报告零变化。
- `session.py --from-assets`：先完整校验资产再建目录；scaffold + overlay + `.aat/assets-meta.json` + `session.json.assetSource` 最后写；失败清理新目录；`--base-url` 互斥。
- `run.py`：执行前 `compute_provenance`（meta 坏/缺/不一致 content 1，不写结果）；Node/pytest 结果均写 additive `provenance`（含 collectError 路径）；`gen.py` 在写生成物前做 meta 已有页摘要校验；`report` 在 md/html/xlsx/standalone/json 仅在 run 有 provenance 时追加来源；旧结果路径逐字节不变。
- `audit.py`：`assets --to/--from/--into` 与 `session --from-assets` 的 argv 值打码；无新事件/动作；`redact.py` 未改（006/007 矩阵 N/A）。

## 测试策略

| 文件 | 测什么 | 需要浏览器 |
|---|---|---|
| `test_audit.py` | 日志字段、run-id、脱敏、`--json` 与 `--no-log` | 否 |
| `test_redact.py` | URL userinfo / 凭据参数 / 文本内 URL；R1 错误文本清洗；R4 `auth_state_secrets`；R7 `url_secrets`；**R10 URL 形态/URL 内已知敏感值替换顺序与 R7 host 诊断保留**；R8 fragment/hash query + evidence 模板；G8 `main` 输出统一脱敏；report 写盘前兜底；**ATO-2026-006（final fallback）**：`LabelPolicyTest`（N7-A 标签策略/幂等）、`N7EvidenceCopyTest`（旧 run 再洗/源 raw/PNG+trace 字节/坏 JSON 行）、`MultilineLabelBoundaryTest`（O1 多行）、`ShotsIndexBadRowTest`（B2 非对象/坏 label 行 + O3 stale）、`OldMainFallbackRegressionTest`（old-main R1–R2 结构/fill known 整段 + R10 标点/中文 + R7 host/phone）、`ResidualBoundaryTest`（④旧文件/⑤baseUrl）、`ShortValueBoundaryTest`（②）、`NestedResidualBoundaryTest`（①/③ residual old-main 行为：相对 URL/嵌套 next/编码/userinfo）；`test_browser_commands.FallbackFillRegressionTest`（R1/R2 fill 结构值一律 `***`，含 label URL/成功/失败/`--no-log`） | 否 |
| `test_plan.py` | lint 规则、lock、坏 JSON、schema 过新、草稿映射与分类推断 | 否 |
| `test_gen.py` | **#146** `.aat/assets-meta.json` 已有页失配/缺页拦、新页 fresh 允许、旧会话无 meta 不变、过滤 facts 摘要、lock 守卫不变； 代码生成、幂等、dry-run、manifest | 否 |
| `test_verify.py` | 五类违规、无清单报错、`forbidPatterns` | 否 |
| `test_runner.py` | 拼命令、解析报告、trace 归档、指纹；**#140 O5** `build_command(headed)` 末尾追加/非 headed 逐元素不变 | 否 |
| `test_run.py` | 空跑拦截、pytest 退出码、证据聚合；**#146** provenance fresh/from-assets/mixed/新页/改页/smoke/--no-log/collectError/meta 坏与 digest 不一致；**O2** Node provenance 同键序（summary→provenance→cases）；G2 `--driver` 双向覆盖与非法值；**R7** 真实 `site-unreachable`/`collectError.stderr`/`cases[].error`/Node results 清洗；**#140 O5** pytest `--headed`/options/`--no-ask`/smoke/`--trace`/`--workers` 组合与非 headed 前缀一致 | 否（pytest 用假进程） |
| `test_triage.py` | 规则命中、apply 只认本轮、决策落盘 | 否 |
| `test_report.py` | **#146** 来源行 md/html/xlsx/standalone/json 与旧 run 不变、`--compare` schema/迁移/默认文件逐字节不变/缺坏 run/usage/无原始错误； 九条闸门、markdown 渲染、HTML、证据复制 | 否 |
| `test_evidence.py` | 截图索引、事件脱敏、caseId 归一 | 否 |
| `test_ingest.py` | probe/落盘、坏文件、警告码、CLI 退出码 | 否 |
| `test_session.py` | **#146** `session new --from-assets`（overlay/assetSource/assets-meta/缺省名/--dir/--base-url 冲突/目标存在/三次一致/gen 可用/无资产不变）；**CODE-REVIEW-001** B2 重叠 mkdir 前拒（--dir 资产/资产 sessions）、B3 相对错误/JSON 例外/`--dir` argv 打码、adopt `--from-assets` 拒（O5）； 建目录、命名归一、已存在、提示 | 否 |
| `test_commands.py` | init/install/log/replay 等命令级行为；**#146** `assets` 用法/白名单导出/目标/原子/凭据 canary 与误报负例/digest/anchor/lock/verify/import/root 仅 logs/argv 打码；**CODE-REVIEW-001** `sources.columns.*` 子树 e2e（B1）/源根 symlink 拒（O1）/extra decisions 拒/凭据文件名·键边界负例（O5）；R3 install 复制 `requirements-pytest.txt`、资产清单、`render` 文案；**R3b** `INSTALL_PYTHON_CMD` 静态流程（解释器探测/.venv 优先/.deps 回退/离线 pip/临时 doctor/mode 重写/刷新注册/失败码）、install 不复制 install-python/wheels、SKILL 不声称；**#140 O5** `smoke --headed` 透传 run | 否 |
| `test_browser_session.py` | resolve_session / browserSessionId / BrowserAudit / redact_argv（含 `do fill` 位置值打码）/ --no-log | 否 |
| `test_browser_commands.py` | 假 CLI/假 Playwright 端到端：会话/弹窗/登录续跑/审计链/setup/报告；**#140 O1/O2** `--from-pages` 批量（页文件/相对 URL/页名冲突/needsRecon/部分失败隔离/全跳过/一 session/auth/CLI pytest 两驱动/脱敏）、`--only-text`/页面 targets（语义/ID/顺序/0 匹配/>10/覆盖/脱敏/消费）；R1/R2/N3；R4 auth-state 超时/回显 JS（含 `--no-log`）；R5 原始文本分类；G8 URL 凭据脱敏；**R6** 默认 page 名矩阵；**R7** 4 命令 × 2 种无 scheme 片段 × 日志/`--no-log` 矩阵；**R8** fragment/hash query；**R9** explore 文本与 `do shot` URL 名；**R10** URL 形态敏感值回显零泄漏；**ATO-2026-003** recon pytest auth-state 成功/失败矩阵（FakePwEnv 捕获 `new_context(storage_state)`/`add_init_script` 顺序、cookies/localStorage/sessionStorage parity、优先级/路径、审计顺序、坏文件/缺失/不可读/目录/断链、flag/config 校验、`--no-log`、零泄漏） | 否 |
| `test_asserts_multi.py` | 断言数组、contains/notContains、custom language、双渲染器、闸门、旧 plan hash | 否 |
| `test_doctor_matrix.py` | runner.kind × browser.driver 矩阵、缺件、未知值、真实探针行为；R3 fix 文案；G8 `probe_target` URL 脱敏；**R7** 真实 `InvalidURL`（`secret@host`）在 `probe_target` 与 `doctor --json` 中零泄漏 | 否 |
| `test_drift.py` | 漂移检查 0 错误（22 命令 / 83 参数 / 11 断言 / 9 动作 / 6 事件） + 9 类文档变异拦截 + check_docs 集成；**R3b** N6 映射 7/7/10/10/10、install-python 缺于 zip/dist/bundle 与 install 多出变异 | 否 |
| `test_clidriver.py` | CLI 驱动原语（current_url/is_open/navigate/dialog/storageState）；R4 超时安全摘要（不拼 JS/URL） | 否（mock 子进程） |
| `test_node_mode.py` | Node 渲染器、custom js、报告归一 | 否 |
| `test_match.py` / `test_net.py` | 步骤匹配、探活；R7 真实 `InvalidURL` 的 `why` 不含 userinfo 片段 | 否（net 用本地假服务器） |
| `test_p1b.py` | 错误路径专项：错误码/退出码/参数白名单/坏配置与坏事实卡/decide 脱敏 | 否 |
| `test_dist.py` | 离线包结构检查（无 zip 时跳过）；R3 `requirements-pytest.txt` 必备；G4 打包文案对齐 Node 栈；**R3b** 13 包闭包/显式 colorama、`REQUIRED` 10、缺 install-python/缺 token、check_install 复用与 skill 边界、`--no-node` 不通过 check_install、空 requirements 不调用 pip、`WINDOWS_ONLY` 显式下载、build 桩生成 13 wheels + install-python/动态文案 | 否 |

**泄漏回归矩阵（DECISION-002）**：006 的安全/证据矩阵由 Delivery 在 Code Review 前产出、并在 CODE-REVIEW-001/002/003 后按 final fallback 重出（`/tmp/ato-evidence/ato-2026-006/leak-matrix.md` 与 PR/EVIDENCE）；**ATO-2026-008（#140）**：`/tmp/ato-evidence/ato-2026-008/leak-matrix.md`（O1/O2/O5；无 redact 核心改动，006/007 矩阵 N/A；覆盖批量 URL/错误/audit、only-text argv 打码、页面 targets 脱敏/不进日志、pytest open target 脱敏）；(a)–(e) + N7-A/N7-B/N8 ①–⑥ 行、应洗面 vs accepted raw/residual 例外、成功/失败/`--no-log`、`.aat/**`/`--json`/stderr/report/explore/facts 扫描、canary、baseline R1–R10/N9；`docs/08:225` 语义按 final fallback 更新：N7-A 已修（含 B2 坏行/O1 多行标签，URL 清洗 old-main）/N7-B 保留；**N8 ①/③ accepted residual（old-main 行为，不宣称已修）**；②④⑤ residual；R1–R10 old-main 恢复；N9 不重开。**ATO-2026-007 R3b**：002 泄漏矩阵 N/A（无浏览器/凭据/URL/日志/证据行为变更）；真实 `--no-node` 构建 + `check_dist` 证据在 `/tmp/ato-evidence/ato-2026-007/`；full 构建/`check_install` 真 full zip/Windows 真机/doctor/pytest/Chrome/greenlet/Device Guard/IT/包体积为 T14 手工项（见 docs/06 R3b；不写 Windows 已验证）。003 的 auth-state 泄漏回归（32 类 × cli/pytest，内容含 secret/JS/URL 片段）与 006 新增回归：`recon` auth-state 的坏文件矩阵（32 类 × cli/pytest，内

**离线可跑是硬约束**：`python3 tools/check.py` 不许依赖网络、浏览器、Node 或第三方依赖；R3b 新增的 build/check/install-python 测试用桩（不联网、不 npm、不 Windows 真机）；真实 `--no-node` 构建 + `check_dist` 证据在 `/tmp/ato-evidence/ato-2026-007/`（full 构建/`check_install`/Windows 真机等为 T14 手工项，不在 CI）；浏览器命令用 `tests-py/fake_cli.py`（独立进程、状态落 JSON）模拟 `@playwright/cli`，doctor 探针全部可注入。真实 `@playwright/cli` + Chrome、真实 `run`/`smoke` 与 Windows 真机没有自动化覆盖——见 [`docs/06-ROADMAP.md`](../06-ROADMAP.md) 的欠账表与 [`docs/archive/11-FIELD-FEEDBACK.md`](11-FIELD-FEEDBACK.md)。

## 加一个命令要改哪

1. `aatpy/cli/commands/<name>.py`：`run(ctx)` + 可选 `render(data)` + `meta`
2. `aatpy/cli/registry.py`：`COMMANDS` 加一行
3. `aatpy/cli/main.py`：`SUMMARY` 加一行（帮助文案）
4. `aatpy/cli/args.py`：`COMMAND_FLAGS` 加一行白名单（否则任何 `--x` 都会被当成未知参数）
5. `tests-py/test_commands.py`（或新文件）：至少一条命令级行为测试
6. [`docs/02-CLI-CONTRACT.md`](../02-CLI-CONTRACT.md) 与 [`README.md`](../../README.md) 的命令表
7. `README.md` 与本文里的"22 个命令 / 1126 测试 / 28 个测试文件"数字（`tools/check_docs.py` 会报错对账）
8. 跑 `python3 tools/check_docs.py` 与 `python3 tools/check_drift.py`：命令表/参数白名单/词表/事件/关键章节词/版本页脚必须与代码一致
9. 加断言/动作/事件/参数时，同步 `docs/02`（参数白名单与章节）、`docs/03`（断言/动作表）、`docs/04`（事件表）与内嵌 `SKILL_MD`

> 最后核对：v0.9.19 · 2026-12-23 · 对应 aatpy 22 命令 / 1126 测试