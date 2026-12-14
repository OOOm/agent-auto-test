# 06 · 路线图与现状

文档先行，实现分级。每一级都写**可执行的验收命令**，验收不过就不算完成——避免"看起来做完了"。

当前版本 **v0.3.9**：17 个命令全部已实现，251 项 unittest 全绿，唯一实现是 `aatpy/`（Python 3.10+）。
本文件只写**现在真实的状态**；历史演进（含旧栈时期）看 [`CHANGELOG.md`](../CHANGELOG.md)。

## 分级与状态

| 级别 | 交付 | 状态 | 验收命令 |
|---|---|---|---|
| **M0 骨架** | 入口、参数、错误模型、日志、退出码 | 已实现 | `python3 -m aatpy version` / `python3 -m aatpy log list` |
| **M0.5 输入源** | `ingest`（`--probe`）、cases/manual/index 三份产物、零依赖 zip+XML | 已转正 | `python3 -m aatpy ingest --source test/fixtures/svn-repo --probe` |
| **M1 事实层** | `recon`（锚点事实卡）、`decide`（唯一写入口） | 已实现 | `python3 -m aatpy recon --url <url>`（需要 playwright + Chrome） |
| **M2 生成与执行** | `plan draft/fill/lint/lock`、`gen`、`verify`、`run` | 已实现 | `python3 -m aatpy plan lint` → `gen` → `verify` → `run --smoke` |
| **M3 归因与交付** | `triage`、`report`（`--html` / `--check`） | 已实现 | `python3 -m aatpy report --html --check` |
| **M4 运维** | `session`、`pipeline`、`replay`、`install`、209 项测试 | 已实现（见"不做"） | `python3 tools/check.py` / `python3 -m aatpy pipeline --check` |

## M0 · 骨架

- `aatpy/__main__.py`：Python 版本闸（< 3.10 → `env.python-too-old`，exit 3）
- `aatpy/cli/main.py`：解析 → 建日志 → 调命令 → 渲染 → 收口退出码（全仓唯一出口）
- `aatpy/cli/args.py`：极简 `--flag value` 解析
- `aatpy/cli/registry.py`：17 个命令的懒加载表
- `aatpy/core/errors.py`：`AatError` + `EXIT` + code 前缀映射
- `aatpy/core/audit.py`：run-id、JSONL 追加、凭据脱敏、2KB 截断
- `aatpy/core/config.py` / `paths.py`：配置默认值、项目根（不向上搜索）

验收：

```bash
python3 -m aatpy version             # 17 个命令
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
- `aatpy/cli/commands/recon.py`：用系统 Chrome 打开页面 → 锚点 + 截图 → `.aat/facts/<page>.json`
- `aatpy/core/decide.py`：决策校验与落盘（`kind` / `rationale` ≥ 20 / `evidence` 必须存在）

验收（需要 playwright + Chrome）：

```bash
python3 -m aatpy recon --url https://uat.example.com/order/list --json   # anchors / stats
python3 -m aatpy decide --kind scope --file scope.json                  # decisionId + inputsHash
```

## M2 · 生成与执行

- `aatpy/core/plan.py`：`lint()`（结构 + 锚点 + 覆盖 + P0 上限）、`plan_hash()`（JS 等价序列化）
- `aatpy/core/gen.py`：锚点 → Playwright 表达式、断言 → `expect(...)`、幂等写盘、手改检测
- `aatpy/core/runner.py` + `aatpy/cli/commands/run.py`：拼 pytest 命令、解析报告、证据聚合、空跑拦截
- `aatpy/cli/commands/verify.py`：五类规范检查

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
- `aatpy/core/report.py`：`render_markdown()` + `check()` 九条闸门
- `aatpy/core/report_html.py`：自包含 HTML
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
- `aatpy/cli/commands/install.py`：装到 `~/.dsh/skills` / `~/.codebuddy/skills` / `--to <目录>`
- `tests-py/`：16 个测试文件，251 项 unittest（离线可跑，不需要浏览器）

验收：

```bash
python3 tools/check.py                    # Ran 209 tests … OK
python3 tools/check_docs.py               # 文档 0 问题
python3 -m aatpy session new --name 冒烟  # sessions/<时间戳>-冒烟/
python3 -m aatpy pipeline --check         # 有失败或闸门问题 → exit 1
```

## 已知欠账（下一轮该修）

按影响排序，全部是**代码**问题（文档已按现状写）：

| # | 欠账 | 现在什么样 | 建议 |
|---|---|---|---|
| 1 | `install` 不自包含 | 只复制 `aatpy/` 与技能说明，不含 `requirements.txt` 与 `docs/` | 一并复制，或让技能说明列出依赖清单 |
| 2 | 指纹键名 | `results.json` 的 `fingerprint.node` 里装的是 Python 版本 | 改名为 `python`，报告文案同步 |
| 3 | 多会话并发验证 | 两会话并发 `pipeline` 只有 mock 测试，没有真实并发验证 | 补一条真实并发集成测试 |
| 4 | 登录态 | `recon` / `run` 每次开干净上下文，不读写 `storageState`，需要登录的页面探不了 | 加 `storageState` 保存/复用 |
| 5 | Windows 实测 | 离线包按 Windows 打包，未做完整真机回归 | 在目标机跑一遍 `doctor` → `pipeline` |
| 6 | 参数表三处维护 | `args.py` 的 `COMMAND_FLAGS`、命令文件的 `meta`、`main.py` 的 `SUMMARY` 各有一份 | 加命令时容易漂移；让 `registry` 统一读 `meta` |
| 7 | 退出码 4 无产出 | `human.*` 只有映射，没有命令会抛 | 要么实现"需要人工登录"的产出口，要么从文档契约里去掉 |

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

> 最后核对：v0.3.9 · 2026-12-14 · 对应 aatpy 17 命令 / 251 测试
