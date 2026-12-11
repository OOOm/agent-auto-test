# 09 · 使用说明

> 这份是**给使用者**的：装它、跑它、看懂它的输出。
> 想知道"为什么这么设计"，看 00–08；想改它，先看 08 的目录与依赖规则。

## 适合谁

- 在 CodeBuddy 里用 AI 写 Web 端到端测试的人（模型按 `SKILL.md` 调命令）
- 不想让 AI 猜选择器、也不想让"全绿"掩盖空白的人
- 公司机器上装不上浏览器/依赖，需要离线可跑的那部分

**不适合**：接口测试、移动端、需要跨浏览器矩阵的团队（见 `docs/00` 非目标）。

## 装到哪个客户端

这套东西是「一个 CLI + 一份 SKILL.md」，凡能读 skill 的客户端都能用：

**不发布到 npm**：仓库是私有的，`package.json` 里 `private: true` + `prepublishOnly` 守卫，
误跑 `npm publish` 会直接失败。装 skill 只有两种方式：仓库脚本，或包内 `aat install`。

### 用包内命令（不用记路径）

```bash
node agent-auto-test/bin/aat.mjs install --dsh        # 装进 DSH
node agent-auto-test/bin/aat.mjs install --codebuddy  # 装进 CodeBuddy
node agent-auto-test/bin/aat.mjs install --to <目录>  # 装进任意 skills 目录
node agent-auto-test/bin/aat.mjs install --dsh --force  # 覆盖旧版
```

已经装过、想升级：重新 clone（或 `git pull`）后加 `--force` 再装一次。

### 用仓库脚本

| 客户端 | 装到哪 | 命令 |
|---|---|---|
| **CodeBuddy** | `~/.codebuddy/skills/` | `bash ./install.sh`（Windows：`.\install.ps1`） |
| **DSH（DeepSeek Harness）** | `~/.dsh/skills/` | `bash ./install.sh --dsh`（Windows：`.\install.ps1 -Dsh`） |
| 任意客户端 | 你指定的目录 | `bash ./install.sh --skills-dir <目录>` |
| 只给某个项目用 | `<项目>/.codebuddy/skills/` 或 `<项目>/.dsh/skills/` | `--project <目录>` / `--skills-dir <目录>/.dsh/skills` |

装完**重开一个会话**——客户端只在启动时扫描 skill 目录。之后在对话里直接说需求即可：

> 用 agent-auto-test 给采购订单列表页写一套 E2E，先跑冒烟

它会先跑 `aat doctor`，然后走「定范围 → 探查 → 清单 → 生成 → 执行 → 归因 → 交付」，
每个判断都落 `aat decide`。**你也可以不经过模型，自己敲命令**——两者用的是同一条 CLI。

## 5 分钟上手

```bash
# 1) 装 skill（用户级，所有项目可用）
bash ./install.sh --dsh                    # 或 --codebuddy；也可用 aat install --dsh
node tools/verify-skill.mjs                # 自检：0 error / 0 warn（在仓库里跑）

# 2) 在一个空目录里起工程
mkdir -p ~/demo && cd ~/demo
node ~/.codebuddy/skills/agent-auto-test/bin/aat.mjs init

# 3) 装依赖（公司机器走内网源；离线时见"常见问题"）
npm i

# 4) 填账号（脚手架自带的登录用例靠它；演示页默认 tester / Test@1234）
cp .env.example .env            # 然后按需改 E2E_USER / E2E_PASS / E2E_CHANNEL

# 5) 体检
aat doctor                       # 缺什么会告诉你改哪一行配置
```

> `aat` 没进 PATH 时，一律用 `node ~/.codebuddy/skills/agent-auto-test/bin/aat.mjs <命令>`；
> Windows 下 `~` 换成 `%USERPROFILE%`。

## 一条命令闭环

以脚手架自带的演示页为例（`aat init` 之后就在工程里）：

```bash
# 起演示页（另一个终端）
node fixtures/app/server.mjs           # http://127.0.0.1:4173

# 1. 看清页面：产出带编号的锚点
aat recon --url http://127.0.0.1:4173/index.html

# 2. 写清单：人写 plan.json（结构见 docs/03），脚本逐条挑毛病
aat plan lint
aat plan lock                          # 冻结：之后改清单 gen 会报错

# 3. 生成与静态检查（模型在这一步没有创作空间）
aat gen
aat verify

# 4. 执行
aat run --smoke                        # 只跑 P0；全量用 aat run

# 5. 红了先定性，再出报告
aat triage --apply
aat report --check                     # 不通过就不出报告
```

产物在 `test-report/summary.md`（三段式：结果 / 失败归因 / 这一轮没测什么）。
加 `--html` 还会出一份网页版 `test-report/report.html`：同一份数据，截图直接显示、事件流可展开、trace 可下载并给出回放命令。
归档时把整个 `test-report/` 目录打包（HTML + `evidence/`），离线可打开，没有外链。

## 命令速查

| 命令 | 用途 | 常见退出码 |
|---|---|---|
| `aat doctor` | 环境体检（9 项） | 3 = 有阻塞缺件，硬停 |
| `aat init` | 拷测试工程模板 | 1 = 目标目录已有工程 |
| `aat ingest --source <目录>` | 导入 Excel/Word 用例与手册 | 1 = 一条都没解析出来 |
| `aat recon --url <url>` | 探查页面 → `.aat/facts/` | 4 = 需要人工登录 |
| `aat decide --kind <k> --file <json>` | 记录一条决策（唯一写入口） | 2 = 字段不全/理由太短/引用不存在 |
| `aat plan lint` / `plan lock` | 清单校验 / 冻结 | 1 = 清单不达标 |
| `aat gen` | 由清单渲染用例 | 1 = 没冻结/清单变过 |
| `aat verify` | 用例规范静态检查 | 1 = 违规（含手改生成物） |
| `aat run` | 执行（`--smoke` / `--case` / `--repeat`） | 1 = 有用例失败；3/4 = 硬停 |
| `aat triage` / `--apply` | 失败归因 | 1 = 仍有未定性 |
| `aat report` / `--check` | 出报告 / 交付闸门 | 1 = 不达交付标准 |
| `aat log list/show/decisions` | 审计日志 | 1 = run-id 不存在 |

退出码语义：`0` 成功 · `1` 内容不达标 · `2` 用法错误 · `3` 环境不满足（硬停）· `4` 需人工介入（硬停）。

所有命令都支持 `--json`（单行 JSON 到 stdout，诊断进 stderr）和 `--cwd <目录>`。

## 三种起步场景

### A. 全新项目（没有历史用例）

从 `aat init` 开始，按上面的闭环走。清单从 `references/test-design-checklist.md` 的七类开始想，
写不出来就先空着，写在 `plan.json` 的 `notCovered` 里并说明原因——**空着不写，比写个错的强**。

### B. 已有 SVN 里的 Excel 用例 / Word 手册

```bash
cd <svn 工作副本> && svn update      # 由人做，命令不碰凭据
aat ingest --source <用例/手册目录> --probe    # 先看它认到了什么
aat ingest --source <用例/手册目录>            # 确认后落盘
```

`--probe` 不是可选项：列名认错，后面所有用例都会错位。认不到的列不影响其它列，
要补同义词就改 `.aat/config.json` 的 `sources.columns`，不要改解析器。

### C. 已经有 Playwright 工程

不要 `aat init`（会拒绝覆盖）。直接在工程根跑 `aat recon` 与 `aat plan`，
`aat gen` 写进 `tests/`，`aat verify` 只检查 `tests/**` 与 `support/**`。
已有 `playwright.config.ts` 的 `testDir` 与 `baseURL` 会被 `aat run` 沿用。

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

trace **不再由 aat 强制开启**（`aat run` 只加 `--reporter`，不覆盖你 `playwright.config` 的 `trace`）。
要让 `aat replay` 有东西可放，在 `.aat/config.json` 里写：

```json
{ "runner": { "options": { "trace": "on" } } }
```

或直接沿用项目 config 里的 `trace: 'retain-on-failure'`（只留失败用例的）。
trace 里是完整的可回放记录：每一步动作的 DOM 快照、网络请求与响应、控制台输出、失败截图。

```bash
aat replay                      # 最近一轮，打开第一条
aat replay <run-id>             # 指定轮次
aat replay --case CASE-02       # 指定用例
aat replay --list               # 只列清单
aat replay --print              # 只在终端打印命令（CI / 无桌面环境）
```

等价的手工命令：

```bash
npx playwright show-trace <trace.zip 路径>
```

trace 在 `.aat/runs/<run-id>/test-results/<用例>-<标题>/trace.zip`，`results.json` 里每个用例的 `artifacts.trace` 指向它（run-local）。
嫌体积大就设 `retain-on-failure`；不设则完全跟随项目 `playwright.config`。

## 常见问题

**`aat run` 报"缺少环境变量 E2E_USER"？**
工程里没有 `.env`。`cp .env.example .env` 并填账号——登录态由 `tests/auth.setup.ts` 产生，缺它所有用例都会在 setup 阶段失败。

**`aat doctor` 说缺 `@playwright/test`？**
在项目里 `npm i -D @playwright/test`。公司机器走内网源；完全离线时，把 `driver` 改成 `lib` 仍需这个包，`run` 也用不了——先找 IT 要内网镜像。

**说要登录 / exit 4？**
这是设计好的硬停。人工登录一次，把 storageState 存成 `.aat/state.json`，再跑 `aat recon --resume`。
不要把登录页当目标页——`recon` 会拒绝把重定向后的登录页写成事实卡。

**`browser.driver=cli` 起不来？**
v0.1 在开发机沙箱里 `playwright-cli` 的 daemon 会 `Target crashed`（DECISION-005）。
改 `.aat/config.json` 的 `driver` 为 `lib` 即可；命令行形态保留给能在目标机跑通的环境。

**`report --check` 被拦？**
它只拦两件事：有失败没定性、`notCovered` 为空。前者去 `aat decide --kind triage`，
后者把"这轮没测什么"写进 `plan.json`——**这是故意不让空报告过关的**。

**`verify` 说生成物被手改？**
`gen` 出来的 spec 不要手改，改 `plan.json` 后重新 `aat gen`；手改会被下次生成覆盖，且 sha256 对不上。

**日志里没有敏感信息打码？**
默认不脱敏（测试环境）。接非测试环境前，把 `guards.redactLogs` 打开或加 `--redact`。

## 接到 CI

离线部分（不需要浏览器）适合放进任何 CI：

```bash
npm test && node tools/verify-skill.mjs && node tools/check-docs.mjs && node tools/check-layers.mjs
```

需要浏览器的用 `AAT_E2E=1 node --test "test/integration/*.test.mjs"`，并确保机器上有 Chrome/Edge。
`aat run --json` 的输出可以直接给流水线：退出码 1 表示有用例失败，`results.json` 是统一结构。

## 边界

- 只覆盖 Web UI（Playwright），接口测试与移动端不在范围内
- 不做用例管理系统、不做 Web 界面、不做权限
- 不追求跨浏览器矩阵（要矩阵时加 Playwright project，不改这套结构）
- 契约测试、换栈演练（pytest）、日志运维在 v0.2
