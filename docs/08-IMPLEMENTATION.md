# 08 · 实现架构

> 本文是 [`docs/00-ARCHITECTURE.md`](00-ARCHITECTURE.md) 的**落地版**：00 讲"为什么这么分"，本文讲"文件放哪、谁能 import 谁、出错从哪出去"。
> 事实来源是仓库本身；目录树用 `ls aatpy/` 生成，改了代码要同步本文。

## 一句话

`aatpy/cli/main.py` 只做四件事：解析、建日志、调命令、收口退出码。其余全部下沉到 `aatpy/core/`、`aatpy/ingest/`、`aatpy/templates/`。

## 目录与归属（真实树）

```text
agent-auto-test/
├── aatpy/
│   ├── __init__.py            __version__ = "0.3.0"
│   ├── __main__.py            python -m aatpy 入口：Python ≥3.10 闸 + main(sys.argv[1:])
│   ├── cli/
│   │   ├── main.py            解析 → 建 logger → 调命令 → 渲染 → 退出码（全仓唯一出口）
│   │   ├── args.py            argv → {command, sub, positional, flags} + 参数白名单 COMMAND_FLAGS
│   │   ├── registry.py        COMMANDS 表（17 项）+ load() + implemented()
│   │   └── commands/          一命令一文件：version doctor ingest plan gen verify run triage
│   │                          decide report pipeline recon log replay init session install
│   ├── core/
│   │   ├── errors.py          AatError / EXIT / content() usage() env()
│   │   ├── paths.py           project_root / aat_dir / runs_dir / logs_dir / to_rel
│   │   ├── config.py          DEFAULTS + 深合并一层
│   │   ├── audit.py           run-id / JSONL 追加 / 凭据脱敏 / 2KB 截断 / create_logger
│   │   ├── redact.py          URL 与凭据字段脱敏（日志与证据共用）
│   │   ├── anchors.py         COLLECT_JS / to_anchor / dedupe / page_slug
│   │   ├── annotate.py        候选锚点标注图（生成 HTML，用浏览器截图）
│   │   ├── facts.py           读 .aat/facts/*.json
│   │   ├── plan.py            ASSERT_TYPES / lint() / schema_violations() / plan_hash()
│   │   ├── draft.py           .aat/sources/cases.json → plan 草稿
│   │   ├── match.py           中文步骤 → {action,target,value} → 锚点
│   │   ├── fill.py            草稿 + 源用例 + facts → 可跑清单 + 问题清单
│   │   ├── gen.py             锚点/断言 → pytest 代码；幂等写盘；手改检测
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
│       └── evidence.py        拷进项目的证据层（shot / _Collector / install）
├── tests-py/                  16 个测试文件，209 项 unittest（离线可跑）
├── docs/                      00–10 + assets/
├── scaffold/                  可跑的示例工程（本地 demo 站点 + 用例）
├── tools/                     check.py · check_docs.py · check_labels.py
│                              build_doc.py · render_arch.py · build-offline-bundle.py · make-fixtures.py
├── test/fixtures/svn-repo/    真实样例：Excel 用例表 + Word 手册
├── pyproject.toml             包定义（name=aatpy，console_scripts: aatpy）
├── package.json               只是脚本包装（check/docs/labels 都调 python3），运行不依赖 Node
├── requirements.txt           playwright / pytest / pytest-playwright / pytest-json-report
└── LICENSE                    MIT
```

`docs/`、`scaffold/`、`tests-py/` 属于本仓库，不进安装产物；`install` 只复制 `aatpy/` 与一份技能说明。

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
| `human.*` | 4 | 已定义，**当前无命令产出** |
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
| `tools/check_docs.py` | 文档编号连续、首行 `# NN · 标题`、链接与正文引用存在、过时说法、口径一致 |
| `tools/check_labels.py` | `.github/labels.yml` 与远端标签比对（`gh` 未登录时跳过） |
| `tools/build_doc.py` | 把 `docs/*.md` 合成单文件 HTML（`docs/agent-auto-test-设计文档.html`，gitignore） |
| `tools/render_arch.py` | 生成 `docs/assets/arch-*.svg` 与 `architecture.html` |
| `tools/build-offline-bundle.py` | 打 Windows 离线包（venv + wheels + `install.cmd`/`aatpy.cmd`） |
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
| `.aat/logs/*.jsonl` | 所有命令 | 否 |
| `test-report/**` | `report` | 视项目而定 |

路径规则：一律相对项目根、正斜杠；跨盘符时退回绝对路径（`session._rel` / `ingest.index._rel` 各有一份，行为一致）。

## 测试策略

| 文件 | 测什么 | 需要浏览器 |
|---|---|---|
| `test_audit.py` | 日志字段、run-id、脱敏、`--json` 与 `--no-log` | 否 |
| `test_redact.py` | URL userinfo / 凭据参数 / 文本内 URL | 否 |
| `test_plan.py` | lint 规则、lock、坏 JSON、schema 过新、草稿映射与分类推断 | 否 |
| `test_gen.py` | 代码生成、幂等、dry-run、manifest | 否 |
| `test_verify.py` | 五类违规、无清单报错、`forbidPatterns` | 否 |
| `test_runner.py` | 拼命令、解析报告、trace 归档、指纹 | 否 |
| `test_run.py` | 空跑拦截、pytest 退出码、证据聚合 | 否（pytest 用假进程） |
| `test_triage.py` | 规则命中、apply 只认本轮、决策落盘 | 否 |
| `test_report.py` | 九条闸门、markdown 渲染、HTML、证据复制 | 否 |
| `test_evidence.py` | 截图索引、事件脱敏、caseId 归一 | 否 |
| `test_ingest.py` | probe/落盘、坏文件、警告码、CLI 退出码 | 否 |
| `test_session.py` | 建目录、命名归一、已存在、提示 | 否 |
| `test_commands.py` | init/install/log/replay 等命令级行为 | 否 |
| `test_match.py` / `test_net.py` | 步骤匹配、探活 | 否（net 用本地假服务器） |
| `test_p1b.py` | 错误路径专项：错误码/退出码/参数白名单/坏配置与坏事实卡/decide 脱敏 | 否 |

**离线可跑是硬约束**：`python3 tools/check.py` 不许依赖网络与浏览器。需要真浏览器/真 pytest 的场景（`recon`、真实 `run`）没有自动化覆盖——这是已知缺口，见 [`docs/06-ROADMAP.md`](06-ROADMAP.md) 的欠账表。

## 加一个命令要改哪

1. `aatpy/cli/commands/<name>.py`：`run(ctx)` + 可选 `render(data)` + `meta`
2. `aatpy/cli/registry.py`：`COMMANDS` 加一行
3. `aatpy/cli/main.py`：`SUMMARY` 加一行（帮助文案）
4. `aatpy/cli/args.py`：`COMMAND_FLAGS` 加一行白名单（否则任何 `--x` 都会被当成未知参数）
5. `tests-py/test_commands.py`（或新文件）：至少一条命令级行为测试
6. [`docs/02-CLI-CONTRACT.md`](02-CLI-CONTRACT.md) 与 [`README.md`](../README.md) 的命令表
7. `README.md` 与本文里的"17 个命令 / 209 测试"数字

> 最后核对：v0.3.0 · 2026-12-14 · 对应 aatpy 17 命令 / 209 测试
