# 09 · 使用说明

> 这份是**给使用者**的：装它、跑它、看懂它的输出。
> 想知道"为什么这么设计"，看 00–08；想改它，先看 08 的目录与依赖规则。

## 适合谁

- 在 CodeBuddy 里用 AI 写 Web 端到端测试的人（模型按 `docs/09-USAGE.md` 调命令）
- 不想让 AI 猜选择器、也不想让"全绿"掩盖空白的人
- 公司机器上装不上浏览器/依赖，需要离线可跑的那部分

**不适合**：接口测试、移动端、需要跨浏览器矩阵的团队（见 `docs/00` 非目标）。

## 装在哪

这套东西是「一个 Python CLI + 文档」，不需要装成客户端 skill 也能用。

### 有网

```bash
pip install -r requirements.txt
python -m aatpy doctor          # 自检：Python / playwright / 系统 Chrome / pytest
```

### 公司机（无外网、无 Node）

```bash
# 有网的机器上打离线包
python tools/build-offline-bundle.py --python 3.12
# → dist/agent-auto-test-python-3.12-win_amd64.zip
```

目标机：解压 → 双击 `install.cmd` → 用 `aatpy.cmd` 代替下面的 `python -m aatpy`。

浏览器用**系统已装的 Chrome**（`channel=chrome`），不下载浏览器、不联网。

## 5 分钟上手

```bash
# 1) 装依赖（公司机用离线包，见上一节）
pip install -r requirements.txt

# 2) 在一个空目录里建工程
mkdir -p ~/demo && cd ~/demo
mkdir -p .aat
cp <仓库>/test/fixtures/svn-repo/plan.example.json plan.json   # 没有就手写，结构见 docs/03

# 3) 体检
python -m aatpy doctor          # 缺什么会告诉你改哪一行

# 4) 清单：校验 + 冻结
python -m aatpy plan lint
python -m aatpy plan lock

# 5) 生成 + 自查
python -m aatpy gen
python -m aatpy verify

# 6) 跑
python -m aatpy run

# 7) 报告
python -m aatpy report --html --check
```

> `gen` 需要 `.aat/facts/*.json`（锚点）。这一版还没有 `recon`，锚点先按 `docs/03` 手写，
> 或从已有工程拷一份 facts 过来。

## 一条命令闭环

以脚手架自带的演示页为例（`python -m aatpy init` 之后就在工程里）：

```bash
# 起演示页（另一个终端）
node fixtures/app/server.mjs           # http://127.0.0.1:4173

# 1. 看清页面：产出带编号的锚点
python -m aatpy recon --url http://127.0.0.1:4173/index.html

# 2. 写清单：人写 plan.json（结构见 docs/03），脚本逐条挑毛病
python -m aatpy plan lint
python -m aatpy plan lock                          # 冻结：之后改清单 gen 会报错

# 3. 生成与静态检查（模型在这一步没有创作空间）
python -m aatpy gen
python -m aatpy verify

# 4. 执行
python -m aatpy run --smoke                        # 只跑 P0；全量用 python -m aatpy run

# 5. 红了先定性，再出报告
python -m aatpy triage --apply
python -m aatpy report --check                     # 不通过就不出报告
```

产物在 `test-report/summary.md`（三段式：结果 / 失败归因 / 这一轮没测什么）。
加 `--html` 还会出一份网页版 `test-report/report.html`：同一份数据，截图直接显示、事件流可展开、trace 可下载并给出回放命令。
归档时把整个 `test-report/` 目录打包（HTML + `evidence/`），离线可打开，没有外链。

## 命令速查

| 命令 | 用途 | 常见退出码 |
|---|---|---|
| `python -m aatpy doctor` | 环境体检（9 项） | 3 = 有阻塞缺件，硬停 |
| `python -m aatpy init` | 拷测试工程模板 | 1 = 目标目录已有工程 |
| `python -m aatpy ingest --source <目录>` | 导入 Excel/Word 用例与手册 | 1 = 一条都没解析出来 |
| `python -m aatpy recon --url <url>` | 探查页面 → `.aat/facts/` | 4 = 需要人工登录 |
| `python -m aatpy decide --kind <k> --file <json>` | 记录一条决策（唯一写入口） | 2 = 字段不全/理由太短/引用不存在 |
| `python -m aatpy plan lint` / `plan lock` | 清单校验 / 冻结 | 1 = 清单不达标 |
| `python -m aatpy gen` | 由清单渲染用例 | 1 = 没冻结/清单变过 |
| `python -m aatpy verify` | 用例规范静态检查 | 1 = 违规（含手改生成物） |
| `python -m aatpy run` | 执行（`--smoke` / `--case` / `--repeat`） | 1 = 有用例失败；3/4 = 硬停 |
| `python -m aatpy triage` / `--apply` | 失败归因 | 1 = 仍有未定性 |
| `python -m aatpy report` / `--check` | 出报告 / 交付闸门 | 1 = 不达交付标准 |
| `python -m aatpy log list/show/decisions` | 审计日志 | 1 = run-id 不存在 |

退出码语义：`0` 成功 · `1` 内容不达标 · `2` 用法错误 · `3` 环境不满足（硬停）· `4` 需人工介入（硬停）。

所有命令都支持 `--json`（单行 JSON 到 stdout，诊断进 stderr）和 `--cwd <目录>`。

## 三种起步场景

### A. 全新项目（没有历史用例）

从 `python -m aatpy init` 开始，按上面的闭环走。清单从 `references/test-design-checklist.md` 的七类开始想，
写不出来就先空着，写在 `plan.json` 的 `notCovered` 里并说明原因——**空着不写，比写个错的强**。

### B. 已有 SVN 里的 Excel 用例 / Word 手册

```bash
cd <svn 工作副本> && svn update      # 由人做，命令不碰凭据
python -m aatpy ingest --source <用例/手册目录> --probe    # 先看它认到了什么
python -m aatpy ingest --source <用例/手册目录>            # 确认后落盘
```

`--probe` 不是可选项：列名认错，后面所有用例都会错位。认不到的列不影响其它列，
要补同义词就改 `.aat/config.json` 的 `sources.columns`，不要改解析器。

### C. 已经有 Playwright 工程

不要 `python -m aatpy init`（会拒绝覆盖）。直接在工程根跑 `python -m aatpy recon` 与 `python -m aatpy plan`，
`python -m aatpy gen` 写进 `tests/`，`python -m aatpy verify` 只检查 `tests/**` 与 `support/**`。
已有 `playwright.config.ts` 的 `testDir` 与 `baseURL` 会被 `python -m aatpy run` 沿用。

## 配置（`.aat/config.json`）

```json
{
  "schemaVersion": 1,
  "baseUrl": "https://uat.example.com",
  "browser": { "driver": "lib", "channel": "chrome", "cli": "" },
  "runner": { "kind": "playwright-test", "testDir": "tests" },
  "report": { "kind": "markdown", "outDir": "test-report" },
  "guards": { "maxP0": 8, "forbidPatterns": ["waitForTimeout", "networkidle"], "redactLogs": false }
}
```

| 键 | 说明 |
|---|---|
| `browser.driver` | `lib`（playwright-core，默认）或 `cli`（@playwright/cli 子进程） |
| `browser.channel` | `chrome` / `msedge`；公司机器没 Chrome 就写 `msedge` |
| `browser.cli` | 仅在 `driver=cli` 时需要，指向 `playwright-cli` 可执行文件 |
| `guards.maxP0` | 冒烟集上限，默认 8 |
| `guards.redactLogs` | 日志打码开关，默认 `false`（测试环境，DECISION-003） |

环境变量优先于文件：`AAT_BASE_URL`、`AAT_BROWSER_CHANNEL`、`AAT_RUNNER_KIND`、`AAT_REDACT_LOGS=1`。

## 产物与版本库

| 路径 | 谁写 | 进版本库 |
|---|---|---|
| `plan.json` | 人写、`plan lock` 冻结 | **是**（"测什么"的唯一真相） |
| `tests/**`、`support/**` | `gen` | 是 |
| `.aat/facts/`、`.aat/decisions/`、`.aat/runs/`、`.aat/logs/` | 命令 | 否（`.aat/` 全忽略） |
| `test-report/` | `report` + runner | 视项目而定 |

`.aat/` 里有页面快照、trace、日志（默认不脱敏）。**贴给外人前过一眼**。

## 回放（trace）

trace **不再由 aat 强制开启**（`python -m aatpy run` 只加 `--reporter`，不覆盖你 `playwright.config` 的 `trace`）。
要让 `python -m aatpy replay` 有东西可放，在 `.aat/config.json` 里写：

```json
{ "runner": { "options": { "trace": "on" } } }
```

或直接沿用项目 config 里的 `trace: 'retain-on-failure'`（只留失败用例的）。
trace 里是完整的可回放记录：每一步动作的 DOM 快照、网络请求与响应、控制台输出、失败截图。

```bash
python -m aatpy replay                      # 最近一轮，打开第一条
python -m aatpy replay <run-id>             # 指定轮次
python -m aatpy replay --case CASE-02       # 指定用例
python -m aatpy replay --list               # 只列清单
python -m aatpy replay --print              # 只在终端打印命令（CI / 无桌面环境）
```

等价的手工命令：

```bash
npx playwright show-trace <trace.zip 路径>
```

trace 在 `.aat/runs/<run-id>/test-results/<用例>-<标题>/trace.zip`，`results.json` 里每个用例的 `artifacts.trace` 指向它（run-local）。
嫌体积大就设 `retain-on-failure`；不设则完全跟随项目 `playwright.config`。

## 常见问题

**`python -m aatpy run` 报"缺少环境变量 E2E_USER"？**
工程里没有 `.env`。`cp .env.example .env` 并填账号——登录态由 `tests/auth.setup.ts` 产生，缺它所有用例都会在 setup 阶段失败。

**`python -m aatpy doctor` 说缺 `@playwright/test`？**
在项目里 `npm i -D @playwright/test`。公司机器走内网源；完全离线时，把 `driver` 改成 `lib` 仍需这个包，`run` 也用不了——先找 IT 要内网镜像。

**说要登录 / exit 4？**
这是设计好的硬停。人工登录一次，把 storageState 存成 `.aat/state.json`，再跑 `python -m aatpy recon --resume`。
不要把登录页当目标页——`recon` 会拒绝把重定向后的登录页写成事实卡。

**`browser.driver=cli` 起不来？**
v0.1 在开发机沙箱里 `playwright-cli` 的 daemon 会 `Target crashed`（DECISION-005）。
改 `.aat/config.json` 的 `driver` 为 `lib` 即可；命令行形态保留给能在目标机跑通的环境。

**`report --check` 被拦？**
它只拦两件事：有失败没定性、`notCovered` 为空。前者去 `python -m aatpy decide --kind triage`，
后者把"这轮没测什么"写进 `plan.json`——**这是故意不让空报告过关的**。

**`verify` 说生成物被手改？**
`gen` 出来的 spec 不要手改，改 `plan.json` 后重新 `python -m aatpy gen`；手改会被下次生成覆盖，且 sha256 对不上。

**日志里没有敏感信息打码？**
默认不脱敏（测试环境）。接非测试环境前，把 `guards.redactLogs` 打开或加 `--redact`。

## 接到 CI

离线部分（不需要浏览器）适合放进任何 CI：

```bash
npm test && node tools/verify-skill.mjs && node tools/check-docs.mjs && node tools/check-layers.mjs
```

需要浏览器的用 `AAT_E2E=1 node --test "test/integration/*.test.mjs"`，并确保机器上有 Chrome/Edge。
`python -m aatpy run --json` 的输出可以直接给流水线：退出码 1 表示有用例失败，`results.json` 是统一结构。

## 边界

- 只覆盖 Web UI（Playwright），接口测试与移动端不在范围内
- 不做用例管理系统、不做 Web 界面、不做权限
- 不追求跨浏览器矩阵（要矩阵时加 Playwright project，不改这套结构）
- 契约测试、换栈演练（pytest）、日志运维在 v0.2
