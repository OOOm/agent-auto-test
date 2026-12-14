# 02 · CLI 契约

`aat` 是一组幂等命令。**命令名与参数一旦发布就视为契约**，改要升 `schemaVersion` 并写迁移说明。

## 调用方式

```bash
# 已加 PATH
aat <command> [options]

# 没加 PATH（公司机器常见）——永远可用，推荐写全
node "$HOME/.codebuddy/skills/agent-auto-test/bin/aat.mjs" <command> [options]
```

Windows PowerShell 里 `$HOME` 可用；`cmd.exe` 用 `%USERPROFILE%`。SKILL.md 里统一写 `node <skill>/bin/aat.mjs`，避免依赖 PATH。

## 全局约定

| 项 | 约定 |
|---|---|
| 输出 | 默认人读表格；`--json` 输出单行对象到 stdout。**诊断信息一律 stderr**，避免污染 JSON |
| 退出码 | `0` 成功 / `1` 内容不达标或内部错误 / `2` 用法错误 / `3` 环境不满足 / `4` 需人工介入。`code` 前缀 `internal.*` 与 `content.*` 同为 1，靠 `code` 区分（见 `08-IMPLEMENTATION.md` 错误模型） |
| 工作目录 | 默认 `process.cwd()`，可用 `--cwd` 指定项目根 |
| 幂等 | 同输入重复执行 = 产物相同 + 日志多一条；`init/gen` 用 `--force` 才覆盖已存在文件 |
| 干跑 | `--dry-run` 只打印将要做的动作与文件清单，不写盘 |
| 日志 | 每条命令自动写 `.aat/logs/<run-id>.jsonl`，字段见 `04-AUDIT-LOG.md`；`--no-log` 仅用于测试 |
| 配置 | `.aat/config.json`（项目级）+ 环境变量覆盖；缺省值见下 |

`.aat/config.json` 最小形态：

```json
{
  "schemaVersion": 1,
  "baseUrl": "https://uat.example.com",
  "browser": { "channel": "chrome", "cli": "D:\\tools\\playwright-cli-portable\\playwright-cli.cmd" },
  "runner": {
    "kind": "playwright-test",
    "testDir": "tests",
    "options": {}
  },
  "report": { "kind": "markdown", "outDir": "test-report" },
  "guards": { "maxP0": 8, "forbidPatterns": ["waitForTimeout", "networkidle", ".catch(() => {})"] }
}
```

`runner.options` 两项要点：

- **`trace`**：不写就完全跟随项目 `playwright.config` 的 `trace`；写了才覆盖（`on` / `retain-on-failure` / `off`）
- **`reporter`**：不写时由 aat 把项目的 reporter 按**名字**合并成 `json,<你的 reporter>`——`json` 一定带上（否则读不到结果），
  但**reporter 的 options 会丢**（例如 html 的 `outputFolder` 会退回默认的 `playwright-report/`）。
  要完全自控就写 `reporter`，此时 aat 只传你写的值

## 命令清单

| 命令 | 一句话 | 退出码语义 | 状态 |
|---|---|---|---|
| `doctor` | 环境自检，逐项 probe（含 `session` / `target` 提示） | 3 = 有阻塞缺件 | **已实现** |
| `ingest` | 解析 SVN 工作副本里的 Excel/Word | 1 = 一条用例都没解析出来 | **已实现** |
| `init` | 把 scaffold 拷进项目 | 1 = 目标目录已有测试工程 | **已实现** |
| `recon` | 探查页面，产出事实卡 | 4 = 需人工登录 | **已实现** |
| `decide` | 落一条决策（唯一写入口） | 2 = 决策字段不全 | **已实现** |
| `plan` | `plan lint` / `plan lock` | 1 = 清单不达标 | **已实现** |
| `gen` | 由 plan + facts 渲染用例 | 1 = 渲染前置缺失 | **已实现** |
| `verify` | 用例规范检查（禁模式、断言数、标签） | 1 = 违规 | **已实现** |
| `run` | 调 runner 执行 | 1 = 有用例失败、3 = 环境、4 = 人工 | **已实现** |
| `triage` | 规则初判失败原因 | 1 = 存在未定性 | **已实现** |
| `report` | 渲染交付物（`--html` 出网页版）+ `--check` | 1 = 交付物不达交付标准 | **已实现** |
| `log` | 查审计日志 | 1 = run-id 不存在 | **已实现** |
| `pipeline` | 一条命令跑完 gen → verify → run → [triage] → report | 1 = 有失败或闸门不过 | **已实现** |
| `session` | `session new --name <任务>` 建会话目录（多会话并行） | 1 = 目录已存在；2 = 用法 | **已实现** |
| `version` | 打印版本与已实现命令（辅助） | 0 | **已实现** |
| `install` | 把 skill 装到 CodeBuddy / DSH（辅助） | 1 = 已存在且没 `--force` | **已实现** |
| `replay` | 回放某次运行的 trace（辅助） | 1 = 没有 trace / run-id 不存在 | **已实现** |

---

## ingest

```bash
aat ingest --source <目录> [--probe] [--out .aat/sources] [--json]
```

`--source` 是 SVN 工作副本下的用例/手册目录（**由人 `svn update`，命令不碰凭据**）。递归扫描 `.xlsx`/`.docx`，跳过 `.svn`、`node_modules`、`~$` 锁文件。

- `--probe`：只探测不落盘，输出每个 sheet 的表头行/认到的列/未识别列，以及手册的章节大纲和"引号文案候选"。**这是流程要求的一步**，列认错则后面全错。
- 落盘：`.aat/sources/{cases,manual,index}.json`，`index.json` 记每个输入的 sha256 与 mtime。
- 退出码 `1` 只用于"一个用例都没解析出来"；部分 sheet 失败只记 warning，仍退出 0。
- `.xls`/`.doc`（97-2003 二进制）不解析，记入 `skipped` 并提示"另存为 .xlsx/.docx"，**退出码 0**；只有整轮输入一条用例都没解析出来（例如目录里只有旧格式文件）才退出码 `1`。

解析规则与已知限制见 `07-INPUTS.md`。

## doctor

```bash
aat doctor [--json]
```

**探测项**（每项独立，互不阻塞）：node 版本、npm 可用性、`@playwright/test` 版本、浏览器可用性（chrome/msedge）、`playwright-cli` 或便携包路径、基地址连通性、HTTPS 证书、写权限、磁盘。

输出要点：

```json
{ "ok": false, "blocking": ["browser"], "probes": [
  { "name": "browser", "ok": false, "detail": "chrome 未找到；msedge 可用",
    "fix": "把 .aat/config.json 的 browser.channel 改为 msedge" } ] }
```

规则：`fix` 必须是**可执行的一句话**，不许写"请检查环境"。`blocking` 非空 → 退出码 3。

## init

```bash
aat init [--dir .] [--force] [--json]
```

拷 `assets/scaffold/` 到目标目录，跳过已存在文件（`--force` 覆盖）。跳过项要列出来。检测到已有 `playwright.config.*` 时默认拒绝并给 `--merge` 提示，不擅自改别人工程。

## recon

```bash
aat recon --url <url> [--pages pages.json] [--resume] [--depth 4] [--json]
```

`--depth` 是快照的 a11y 树深度（默认 4），透传给 `Browser.snapshot({ depth })`，不是爬取深度。

按 `pages.json` 里每个页面：`open → snapshot → 抽取 anchors → generate-locator → 记录 requests → state-save`。
产出 `.aat/facts/<page>.json`，并在 stdout 给 `completeness` 分（有 locator 的 anchor 数 / 交互元素数）。`completeness < 0.8` 时命令仍退出 0，但 `next` 字段提示"再探一轮"。

## decide

```bash
aat decide --kind <scope|case|triage|patch|stop> --file <json> [--json]
```

**模型唯一的写入口。** 决策是**事件**（append-only），同输入再跑一次会多一条记录，不承诺幂等——历史不删，`supersedes` 负责覆盖关系。

校验：必填字段齐、引用可解析（`anchorId` 存在于 facts、`caseId` 存在于 plan、`evidence[]` 指向的文件真实存在）、`rationale` 非空且 ≥ 20 字符。通过则写入 `.aat/decisions/<kind>-<id>.json`，返回 `decisionId` 与 `inputsHash`。

拒绝的典型：`rationale: "看起来没问题"`（太短、无信息）、`evidence: []`（无证据定性）。

## plan

```bash
aat plan lint [--json]        # 规则校验，见 01-WORKFLOW 阶段 2
aat plan lock [--json]        # 生成 sha256，冻结基线
```

`lint` 每条违规输出 `{rule, caseId, message, fixHint}`；`fixHint` 要能直接照着改。`lock` 之后任何 `gen` 都校验 hash 一致，防止"清单改了但没重新确认"。

## gen

```bash
aat gen [--out tests] [--force] [--json]
```

只读 `plan.json`（已 lock）+ `facts/*.json`，渲染 spec/setup/page-object。写入清单（路径 + sha256）进日志。`--dry-run` 可看将写哪些文件。

## verify

```bash
aat verify [--dir tests] [--json]
```

静态检查（**不需要浏览器，离线可跑**）：禁模式（`guards.forbidPatterns`）、每条 test 至少 1 个 `expect`、P0 必须有 `@smoke` 标签、`test.skip` 必须带原因、`.auth/` 是否被 gitignore、`gen` 产物是否被手改（sha256 与 plan 记录不符）。

## run

```bash
aat run [--smoke] [--tag <tag>] [--case <id>] [--repeat <n>] [--workers <n>] [--json]
```

调 runner adapter；把结果归一化成统一 `results.json`（不暴露 Playwright 的 JSON 格式）；生成 `run-id`（`<yyyymmdd-HHmmss>-<4hex>`）；记录环境指纹。

## triage

```bash
aat triage [--run <run-id>] [--json]         # 出候选与规则初判
aat triage --apply [--json]                   # 合并模型 decide 结果，产出 .aat/triage.json
```

候选字段：`caseId / title / errorSignature / candidates[]（含置信度） / evidence[]`。`--apply` 后仍有 `class=未定性` → 退出码 1。

## report

```bash
aat report [--run <run-id>] [--json]
aat report --html [--check] [--json]
```

`--html` 额外产出 `test-report/report.html`（自包含、零外链，证据目录整体归档）：
闸门不过也照出，页面显著标注；`--json` 时多一个 `htmlPath`，stdout 仍是单行 JSON。

`--check` 校验交付标准：每条失败有定性、`notCovered` 非空、报告含环境指纹与 run-id、无 `自定义` 未审查项。任一项不过 → 退出码 1 并列出缺什么。

## log

```bash
aat log list [--json]
aat log show <run-id> [--follow] [--json]
aat log decisions [--kind triage] [--json]
```

审计入口。`show` 用时间序还原一次完整流程（哪条命令、什么输入、什么产出、模型做了什么决策）。

## Python 版（`aatpy`）

公司机装不了 Node 时用这一版：同一份命令契约、同一份 `plan.json`、同一套退出码。

```
python -m aatpy <command> [options]
```

| 命令 | 说明 |
|---|---|
| `version` | 版本与已实现命令 |
| `doctor` | 探针：Python 版本、playwright 可导入、系统 Chrome（→ Edge）、pytest |
| `ingest` | Excel/Word → `.aat/sources/*.json`（`--probe` 只报结构） |
| `plan lint` / `plan lock` | 规则与旧实现**逐条一致**；lock 哈希同算法 |
| `gen` / `verify` | plan+facts → pytest 用例；手改/禁用写法检查 |
| `run` | pytest 执行，产物落 `.aat/runs/<run-id>/`（含截图、事件流、trace） |
| `triage` / `decide` | 规则候选 + 唯一写入口；只认本轮 runId |
| `recon` | 用系统浏览器取锚点 → `.aat/facts/<page>.json` |
| `replay` | 回放某轮 trace（`--list` / `--print`） |
| `pipeline` | 一条命令跑完 gen → verify → run → report |
| `session` | `session new --name <任务>` 建会话目录 |
| `log` | `list` / `show <run-id>` / `decisions` |
| `init` / `install` | 初始化 Python 工程 / 装到 skills 目录 |
| `report` | markdown + `--html` + `--check` 六项闸门 |

约定：

- 退出码：0 成功 / 1 内容 / 2 用法 / 3 环境 / 4 需人工
- 要求 Python 3.10+；更低版本入口处 `env.python-too-old`（exit 3）
- 浏览器用系统已装的 Chrome（`channel=chrome`），Edge 兜底，**不下载浏览器**
- 依赖可离线安装（`pip install --no-index --find-links wheels`）

历史实现的等价性以 `v0.2.0` tag 为参照（`git show v0.2.0:<path>`）；Node 版代码已从 main 移除。
