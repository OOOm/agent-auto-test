# 05 · 换栈边界（适配器）

## 现状：只有一种实现，没有 `adapters/` 目录

仓库里**没有** `aatpy/adapters/`，也**没有** JSON Schema 目录。当前实现是单栈的：

| 能力 | 实现 | 依赖 |
|---|---|---|
| 浏览器驱动 | Playwright Python 同步 API（用系统已装的 Chrome / Edge，不下载浏览器） | `playwright` |
| 测试执行 | pytest + `pytest-playwright` + `pytest-json-report` | `pytest` / `pytest-playwright` / `pytest-json-report` |
| 证据采集 | `support/evidence.py`（gen 从 `aatpy/templates/evidence.py` 拷贝）+ pytest 自动 fixture | 无（用 Playwright 的 `page`） |
| 报告渲染 | markdown（`summary.md`）+ 自包含 HTML（`report.html`） | 无（标准库 + 手写字符串） |
| 输入解析 | 零依赖 zip + XML 解 `.xlsx` / `.docx` | 无（`zipfile` + `xml.etree`） |

所以本文不是"adapter 接口文档"，而是**换栈时要动哪些文件、动完怎么验收**。

## 哪些模块与栈无关（换栈时不要碰）

`aatpy/core/plan.py`（lint / hash）、`facts.py`（读事实卡）、`match.py`、`fill.py`、`draft.py`、`triage.py`、`decide.py`、`audit.py`、`redact.py`、`config.py`、`paths.py`、`errors.py`、`report.py` 的 `check()` 闸门、`report_html.py` 的骨架、`aatpy/ingest/`。
它们只吃 JSON 结构，与"用什么跑测试"无关。

## 换栈清单（按能力分）

### 1. 换测试执行器（离开 pytest）

| 文件 | 要改什么 |
|---|---|
| `aatpy/core/runner.py` | `build_command()` 拼命令；`parse_report()` / `parse_parts()` 把原生报告归一成 `results.json`；`STATUS` 映射；`fingerprint()` 里的 `runner` 字符串；`collect_traces()` 的 trace 定位规则 |
| `aatpy/cli/commands/run.py` | `subprocess.run(...)` 的调用与环境变量（`AAT_SHOTS_DIR` / `AAT_EVIDENCE_DIR`）；`_collect_error()` / `_no_tests_error()` 的退出码语义；`_evidence()` 的证据聚合；`_case_key()` 的用例名归一 |
| `aatpy/core/gen.py` | `render_case()` / `step_code()` / `assert_code()` / 头部 import 与 `plan_files()` 的产物清单（现在生成的是 pytest 函数 + `expect` 断言） |
| `aatpy/cli/commands/init.py` | `PYTEST_INI`、`CONFTEST`、`EXAMPLE_TEST` 三段内联模板（`pytest.ini` 的 `--tracing`、`smoke` marker、`page` fixture 都在这里） |
| `aatpy/templates/evidence.py` | 证据层：`shot()`、`_Collector`、`install(pytest_module)`（`install` 直接依赖 pytest fixture 机制） |
| `aatpy/cli/commands/verify.py` | `FORBIDDEN` 里是本栈的禁用写法（`wait_for_timeout` / `networkidle` / `.catch(`），`EXPECT_RE` 匹配 `expect(`，`guards.forbidPatterns` 是项目自定义禁用词 |
| `aatpy/cli/commands/replay.py` | 现在是 `python -m playwright show-trace <trace.zip>` |
| `tests-py/test_runner.py` `test_gen.py` `test_evidence.py` | 断言里写死了 pytest 的 nodeid、报告结构、截图命名 |

### 2. 换浏览器驱动（比如 CDP 直连 / MCP）

| 文件 | 要改什么 |
|---|---|
| `aatpy/cli/commands/recon.py` | `sync_playwright()` + `chromium.launch(channel=…)` + `page.evaluate` + `page.screenshot` |
| `aatpy/core/anchors.py` | `COLLECT_JS`（DOM 采集脚本）与 `to_anchor()` 的 role/stability 推断——换驱动时这块可以原样复用，只要还能执行 JS |
| `aatpy/core/annotate.py` | `render()` 用 Playwright 开本地 HTML 截图（`plan fill` 的标注图）；失败只返回 `False`，不阻断流程 |
| `aatpy/cli/commands/doctor.py` | `probe_playwright()` 与 `probe_browser()` 的探测方式、`_candidates()` 的浏览器路径表 |

### 3. 换报告格式（junit / allure / 企业平台）

| 文件 | 要改什么 |
|---|---|
| `aatpy/core/report.py` | `render_markdown()` 的模板；`check()` 的九条闸门（闸门逻辑与格式无关，别一起改） |
| `aatpy/core/report_html.py` | `render()` 与 `CSS`（自包含、零外链；改动时保持这条） |
| `aatpy/cli/commands/report.py` | `out_dir`、`summary.md` / `report.html` 的写盘与 `data["path"]`；证据复制的 `_archive_traces()` |

### 4. 换输入解析（pandoc / 文档中台 / LLM 抽取）

| 文件 | 要改什么 |
|---|---|
| `aatpy/ingest/xlsx.py` `docx.py` | 解析实现 |
| `aatpy/ingest/index.py` | 编排与三份产物的组装（`cases.json` / `manual.json` / `index.json`） |
| `aatpy/ingest/columns.py` | 列名同义词表与优先级归一 |

替换输入解析时必须守住三件事：

1. **产物结构不变**（[`docs/03-DATA-MODEL.md`](03-DATA-MODEL.md) 的 sources 一节）
2. **sha256 与 mtime 照旧写进 `index.json`**——这是"解析的是哪一版"的唯一凭据
3. **未识别的东西必须进 `warnings`，不许静默丢弃**

## 换栈后的验收

没有 adapter 契约测试。改完按这个顺序验：

```bash
python3 tools/check.py          # 251 项 unittest（改到哪个模块就同步改它的测试）
python3 -m aatpy version        # 17 个命令仍然齐全
cd <一个临时工程>
python3 -m aatpy gen --dry-run  # 生成清单还对不对
python3 -m aatpy run --smoke    # 冒烟能跑通
python3 -m aatpy report --check # 闸门仍然拦得住
```

`scaffold/` 里的示例工程（本地 demo 站点 + 用例）是不依赖公司内网的靶子，换栈时用它做端到端验证。

## 能力降级原则（目标，不是现状）

单栈实现下"降级"就是直接报错，这一点目前是达标的：没有的依赖会走 `env.*`（exit 3）并给出 `fix`，不静默假装成功。以后真拆 adapter 时要守住：

- 不支持 → 命令报错（`usage.*` 或 `env.*`）并给可选项，**不许静默忽略参数**
- 部分支持 → 在产物与报告里标出"降级项"，让人看得见

静默降级是审计的天敌：日志与产物里看不出差别，结论就没法信。

> 最后核对：v0.3.3 · 2026-12-14 · 对应 aatpy 17 命令 / 251 测试
