# 03 · 数据模型

四个核心结构：`facts`（机器产出）、`plan`（模型决策）、`run`（归一化结果）、`triage`（归因）。
加上贯穿所有结构的 `decision` 与 `log` 记录。

所有 schema 放 `schemas/*.schema.json`，**JSON Schema 是跨语言真相来源**——将来 CLI 换成 Python/Go，只要仍读写这些结构，`docs/` 和既有产物都不作废。

公共约定：

- 顶层必有 `schemaVersion`（整数，从 1 起）与 `generatedAt`（ISO 8601 带时区）
- `id` 用稳定可读格式：`<page>-<n>` / `CASE-<nn>` / `RUN-<id>`
- 所有路径相对项目根，正斜杠（Windows 上也写 `/`）
- 时间一律 `Asia/Shanghai` 渲染，存储用 ISO 带偏移

## sources（`.aat/sources/`）

三个文件，由 `aat ingest` 产出，是"既有资产"的结构化转录。**模型可引用、不可修改**（`index.json` 带 sha256，改了就是另一个输入版本）。

### cases.json（用例池）

```json
{
  "schemaVersion": 1,
  "generatedAt": "2026-12-11T09:56:01+08:00",
  "source": "svn/cases",
  "totals": { "files": 1, "sheets": 4, "caseSheets": 3, "cases": 10 },
  "cases": [
    {
      "rowId": 4,
      "key": "订单列表#4",
      "id": "TC-ORD-001",
      "title": "订单列表首屏加载",
      "module": "订单列表",
      "precondition": "已登录，账号有订单查看权限",
      "steps": ["进入「采购管理 → 订单列表」"],
      "expected": "列表显示 10 行，分页显示「第 1 / 5 页」",
      "priority": "P0",
      "type": "功能",
      "date": "2026-11-20",
      "author": "",
      "warnings": [],
      "sourceFile": "cases/采购订单-测试用例.xlsx",
      "sourceSheet": "订单列表"
    }
  ],
  "sheets": [
    { "file": "cases/采购订单-测试用例.xlsx", "name": "订单列表", "ok": true,
      "headerRow": 3, "fields": ["id", "title", "..."], "rowCount": 5, "unmapped": [] }
  ]
}
```

`rowId` + `sourceSheet` + `sourceFile` 是回溯锚：报告里写"CASE-07 来自订单列表第 8 行"时人能在 Excel 里一眼找到。

### manual.json（手册结构）

```json
{
  "schemaVersion": 1,
  "totals": { "files": 1, "sections": 8, "steps": 6, "tables": 2, "quotedTexts": 6 },
  "manuals": [
    {
      "file": "manual/采购订单-操作手册.docx",
      "title": "采购订单操作手册",
      "outline": [{ "level": 2, "heading": "1.1 查询订单",
                    "path": ["采购订单操作手册", "一、订单列表", "1.1 查询订单"] }],
      "sections": [
        { "level": 2, "heading": "1.1 查询订单", "path": ["…"],
          "paragraphs": ["…"],
          "steps": [{ "marker": "1.", "text": "在顶部搜索区输入订单号或选择状态", "source": "style" }],
          "tables": [], "images": [] }
      ],
      "tables": [{ "section": "1.2 字段说明", "header": ["字段", "说明", "是否必填", "格式"],
                   "rows": [["订单号", "采购订单唯一编号", "是", "DD + 8 位数字"]],
                   "columnCount": 4, "hasImages": false }],
      "images": [{ "relId": "rId7", "path": "word/media/image1.png", "bytes": 118, "embedded": true }],
      "quotedTexts": [{ "text": "订单号不能为空", "sections": ["2.2 校验规则"] }],
      "stats": { "sections": 8, "steps": 6, "tables": 2, "images": 1, "quotedTexts": 6 },
      "warnings": []
    }
  ]
}
```

`quotedTexts` 是**断言期望值候选**：手册里 `「…」` 包住的多半就是页面文案，比模型自己编的期望值可靠。
`steps[].source` ∈ `paragraph` / `style` / `literal`，标出这条步骤的编号从哪来——样式编号在少数文档里可能不归 1，有这个字段才能解释。

### index.json（输入清单）

```json
{
  "schemaVersion": 1,
  "inputs": [{ "path": "cases/采购订单-测试用例.xlsx", "bytes": 9116,
               "sha256": "13085c8e…", "mtime": "2026-12-11T09:40:00.000Z", "kind": "cases" }],
  "skipped": [{ "path": "cases/旧用例.xls", "ext": ".xls", "reason": "旧版二进制格式（97-2003），请另存为 .xlsx/.docx" }],
  "warnings": [{ "file": "…", "code": "sheet.no-header", "sheet": "说明", "message": "…" }]
}
```

警告码（受控词表）：`sheet.no-header` · `sheet.unreadable` · `header.unmatched` · `row.incomplete` · `parse.failed` · `docx.empty`。

## facts（`.aat/facts/<page>.json`）

```json
{
  "schemaVersion": 1,
  "generatedAt": "2026-12-11T09:40:00+08:00",
  "page": "order-list",
  "url": "https://uat.example.com/order/list",
  "title": "采购订单",
  "anchors": [
    {
      "id": "anchor-7",
      "locator": "getByRole('button', { name: '新建订单' })",
      "role": "button",
      "name": "新建订单",
      "source": "snapshot r12 / page-2026-12-11T09-38-11.yml",
      "stability": "high",
      "note": ""
    }
  ],
  "unstable": [
    { "what": ".el-table__row", "why": "类名随组件库升级变化", "source": "snapshot r12" }
  ],
  "async": [
    { "after": "点击查询", "changes": "表格行", "until": "row count 稳定 300ms" }
  ],
  "texts": { "empty": "暂无数据", "loading": "加载中" },
  "requests": [{ "method": "POST", "url": "/api/order/list", "trigger": "点击查询" }],
  "completeness": 0.86
}
```

约束：`anchors[].id` 全局唯一且不复用；`locator` 必须由 `generate-locator` 产生（日志里有对应记录），不接受手写。

## plan（项目根 `plan.json`，人可读）

```json
{
  "schemaVersion": 1,
  "feature": "采购订单",
  "baseUrl": "https://uat.example.com",
  "notCovered": [
    { "what": "审批流（需审批人手机确认）", "reason": "依赖人工，本轮不自动化" }
  ],
  "cases": [
    {
      "id": "CASE-01",
      "title": "新建订单：必填项为空时拦住提交",
      "priority": "P0",
      "tags": ["@smoke"],
      "category": "validation",
      "page": "order-form",
      "precondition": ["已登录", "进入新建订单页"],
      "steps": [
        { "action": "fill", "anchorId": "anchor-3", "value": "" },
        { "action": "click", "anchorId": "anchor-9" }
      ],
      "assert": { "type": "text", "anchorId": "anchor-12", "expected": "订单号不能为空" },
      "externalObservable": "页面出现错误提示且 URL 仍在 form 页",
      "needsHumanReview": false
    }
  ]
}
```

`assert.type` 词表（**唯一允许的断言自由度**，由 `gen` 渲染成对应 matcher）：

| type | 字段 | 渲染为 |
|---|---|---|
| `text` | `anchorId, expected` | `expect(loc).toHaveText(expected)` |
| `visible` | `anchorId` | `expect(loc).toBeVisible()` |
| `count` | `anchorId, expected` | `expect(loc).toHaveCount(expected)` |
| `rowCount` | `expected`（含表头） | `expect(page.getByRole('row')).toHaveCount(n)` |
| `url` | `pattern` | `gen` 编译成 `RegExp` 后交给 `toHaveURL`。`pattern` 三种写法：glob（`*` 不吃斜杠、`**` 跨段）、`re:` 前缀正则、`^` 开头的正则。相对路径（`/login.html`）会自动允许任意 origin；字符串会被 Playwright 当字面量，不能直接传 |
| `value` | `anchorId, expected` | `expect(loc).toHaveValue(expected)` |
| `api` | `urlPattern, path, expected` | `waitForResponse` + 取字段断言 |
| `poll` | `fn, expected, timeout` | `expect.poll(...)` |
| `custom` | `code`（必带 `needsHumanReview: true`） | 原样插入，`verify` 单独告警 |

`steps[].action` 词表：`goto|fill|click|select|check|press|upload|waitForResponse|hover`。词表外的一律 `custom`。

## run（`.aat/runs/<run-id>/results.json`）

归一化后不暴露任何 runner 专有字段：

```json
{
  "schemaVersion": 1,
  "runId": "20261211-094000-a3f1",
  "startedAt": "2026-12-11T09:40:00+08:00",
  "durationMs": 12700,
  "command": "aat run --smoke",
  "exitCode": 0,
  "fingerprint": {
    "node": "24.21.0", "runner": "@playwright/test@1.66.0", "browser": "chrome/141",
    "gitCommit": "9baf0b1", "gitDirty": false, "baseUrlHash": "sha256:6f2a…", "os": "darwin-arm64"
  },
  "summary": { "total": 7, "passed": 7, "failed": 0, "skipped": 0, "flaky": 0 },
  "cases": [
    { "id": "CASE-01", "title": "…", "status": "passed", "durationMs": 2200,
      "retries": 0, "file": "tests/order.spec.ts", "line": 42,
      "artifacts": { "trace": null, "failureShot": null, "shots": [], "events": null } }
  ]
}
```

失败用例额外带 `error: { message, stackFirstLine, signature }`。`signature` 是去除数字/路径/耗时后的错误指纹，用于"同一处反复挂"的聚类。

pytest 没跑成（退出码不是 0/1，或收集到 0 条用例）时，额外带 `collectError`：

```json
{ "collectError": { "exitCode": 5, "message": "pytest 退出码 5（没有收集到用例）", "stderr": "…" } }
```

`run` 此时以 `content.run-failed`（退出码 1）结束，**空跑不算成功**；`--smoke` 下 0 条会额外提示检查 `tags` 里的 `@smoke`。

### run 目录里的证据

一次运行除 `results.json` 外，还可能带这些（**仅 adapter 声明 `capability.evidence` 时**）：

```
.aat/runs/<run-id>/
├── results.json
├── raw/       report-N.json        # runner 原生报告
├── shots/     <CASE>-<step>-<seq>.png
│              index.jsonl          # 每行 {schemaVersion,caseId,step,label,file,ts}
├── events/    <caseId>.jsonl       # 每行 {schemaVersion,t,kind,type?,method?,url?,status?,text?}
├── test-results/…/trace.zip        # 由 runner 的 --output 定向到 run 目录
└── artifacts/…
```

`results.json` 里对应用例带 `artifacts`：

```json
{
  "id": "CASE-02",
  "status": "failed",
  "artifacts": {
    "shots": [".aat/runs/<id>/shots/CASE-02-01-001.png"],
    "trace": ".aat/runs/<id>/test-results/<用例>-<标题>/trace.zip",
    "failureShot": ".aat/runs/<id>/test-results/<用例>-<标题>/test-failed-1.png",
    "events": ".aat/runs/<id>/events/CASE-02.jsonl"
  },
  "shotIndex": [{ "schemaVersion": 1, "step": 1, "label": "完成：goto", "file": "CASE-02-01-001.png" }]
}
```

顶层 `evidence: { enabled, source }` 表示这一轮**是否采集了证据**；交付闸门另有一条独立规则：
失败用例必须带截图，`enabled=false` 不豁免（关掉采集不能把失败洗成通过）。

证据格式版本在生成物里：`support/evidence.ts` 导出 `EVIDENCE_VERSION`，每条记录带 `schemaVersion`。

**迁移 v0 → v1**：v0 的记录没有 `schemaVersion`（字段集与 v1 完全相同）。
`Runner.evidence()` 把缺省值按 `1` 归一，并在该条记录上标 `legacy: true`。
升级 skill 后应先跑一次 `aat gen` 刷新 `support/evidence.ts`；没刷新也不会丢结果，
但 `legacy` 标记会一直出现在证据里，提醒你项目还在用旧 helper。

## triage（`.aat/triage.json`）

```json
{
  "schemaVersion": 1,
  "runId": "20261211-094000-a3f1",
  "items": [
    {
      "caseId": "CASE-07",
      "title": "新建订单：保存后回列表",
      "class": "B",
      "confidence": 0.8,
      "ruleHits": ["api-business-error", "manual-repro-fail"],
      "evidence": [
        { "kind": "trace", "path": ".aat/runs/…/trace.zip", "sha256": "…" },
        { "kind": "request", "path": ".aat/runs/…/requests.json", "sha256": "…" }
      ],
      "rationale": "接口 /api/order/create 返回 code=200 但 data=null，刷新后无记录；手工复现同样失败。",
      "action": "保留红。建议查 create 事务是否回滚。",
      "decisionId": "triage-CASE-07-2f81"
    }
  ],
  "stillUndetermined": ["CASE-09"]
}
```

`class` ∈ `A|B|C|未定性`。规则初判与模型定性的**分歧**要保留（`ruleHits` + `decisionId`），这是日后调规则的数据来源。

### 定性词表（A / B / C）

**以此表为准**——实现见 `aatpy/core/triage.py` 的 `RULES`，`docs/09` 只是面向用户的解释。

| class | 含义 | 典型触发（规则） | 处理 |
|---|---|---|---|
| `A` | 用例/锚点问题（定位器失效） | `strict mode violation`、`locator not found`、`resolved to 0 elements` | 改用例或锚点，别急着提缺陷 |
| `B` | 断言不通过 / 接口业务错误（可能是产品缺陷） | `expect(...)` 不通过、接口业务错误码、`data=null` | 手工复现；同样失败就提缺陷单，测试保留红 |
| `C` | 网络/限流/超时（环境问题） | `net::ERR_*`、`429/502/503`、超时且没有请求记录 | 排查环境后重跑 |
| `未定性` | 人还没点头 | 无决策或决策不合法 | 补 `aat decide`，闸门会拦 |

## decision（`.aat/decisions/<kind>-<id>.json`）

```json
{
  "schemaVersion": 1,
  "decisionId": "triage-CASE-07-2f81",
  "kind": "triage",
  "createdAt": "2026-12-11T09:52:10+08:00",
  "inputsHash": "sha256:1b9e…",
  "payload": { "caseId": "CASE-07", "class": "B", "action": "保留红" },
  "rationale": "接口返回 200 但 data=null，手工复现同样失败，判断为产品缺陷。",
  "evidence": ["trace", "request"],
  "supersedes": null
}
```

`inputsHash` = 决策依据文件（facts/plan/results/trace 清单）的稳定哈希。用途：**重现"当时它看到的是哪一版输入"**。允许 `supersedes` 链式覆盖，历史不删。

## log（`.aat/logs/<run-id>.jsonl`）

一行一个事件，见 `04-AUDIT-LOG.md`。

## 版本与迁移

- 任何结构加字段：不升版本（读取方忽略未知字段）。
- 改字段语义或删除：`schemaVersion + 1`，并在 `docs/` 记一条迁移说明 + `aat migrate` 子命令。
- `aat` 读到比自己新的 `schemaVersion` 直接退出码 3 并提示升级，**不做尽力而为的解析**——静默降级会让归因结论失真。
