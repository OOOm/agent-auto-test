# 03 · 数据模型

产物分三层：**输入转录**（`.aat/sources/`）、**人的决策**（`plan.json` / `.aat/decisions/`）、**机器事实**（`.aat/facts/`、`.aat/runs/`、`test-report/`）。
全部结构都以 `aatpy/` 的实际读写代码为准（本文件末尾写了每个结构的"谁写、谁读"）。

## 公共约定

- 路径一律**相对项目根、正斜杠**（Windows 上也写 `/`）；跨盘符时 `_rel` 回退绝对路径
- 时间用 ISO 8601 带时区偏移；`ingest` 的 `generatedAt` / `mtime` 用 UTC 带 `Z`（与 Node 版对拍过）
- `schemaVersion` 出现在所有落盘结构里，但**当前只有 `plan` 会被检查**：`plan.schemaVersion > 1` → `env.schema-too-new`（exit 3），其余结构不做校验
- `id` 形态：锚点 `anchor-<page>-<n>`、用例 `CASE-<nn>`、run `YYYYMMDD-HHMMSS-<4hex>`、决策 `<kind>-<caseId|run>-<4hex>`

## 目录布局（真实产物）

```
<项目根>/
├── plan.json                   人确认的清单（进版本库）
├── plan.draft.json             plan draft 的草稿（可选，进版本库）
├── tests/                      gen 产生的 pytest 用例
├── support/
│   ├── evidence.py             证据层（gen 拷贝模板；init/session 也写一份）
│   └── pages/<slug>.py         页面对象（只挑 high 稳定度的锚点）
├── .aat/                       全部进 .gitignore
│   ├── config.json             配置（init/session 写）
│   ├── session.json            会话标记（session new 写）
│   ├── plan.lock.json          plan lock 冻结的 hash
│   ├── gen.json                gen 写入清单（path + sha256）
│   ├── sources/                ingest 产物
│   │   ├── cases.json
│   │   ├── manual.json
│   │   └── index.json
│   ├── facts/                  recon 产物
│   │   ├── <page>.json
│   │   └── <page>.png
│   ├── questions/              plan fill 的问人清单
│   │   ├── questions.json
│   │   └── <CASE>-<nn>.png     （候选框标注图，能画才画）
│   ├── decisions/              decide 产物
│   │   └── <kind>-<case|run>-<hash4>.json
│   ├── triage.json             triage --apply 产物
│   ├── login/                  login 产物（含登录态线索，别外发）
│   │   ├── question.json       验证码待答时的续跑参数（不含密码/答案）
│   │   ├── state.json          登录/保存成功后的元数据（runId/browserSessionId）
│   │   └── captcha.png         验证码截图
│   ├── explore/                do 的证据（每轮一个时间戳目录）
│   │   └── <YYYYMMDD-HHMMSS>/actions.jsonl
│   ├── runs/                   run 产物
│   │   └── <run-id>/
│   │       ├── results.json
│   │       ├── raw/report.json
│   │       ├── shots/          <CASE>-<step>-<seq>.png + index.jsonl
│   │       ├── events/         <CASE>.jsonl
│   │       └── test-results/   trace.zip（pytest-playwright 的 --output）
│   └── logs/<run-id>.jsonl     审计日志（见 docs/04）
└── test-report/                交付物（report 写）
    ├── summary.md
    ├── report.html             （--html）
    └── evidence/{shots,events,traces}/
```

## sources（`.aat/sources/`）

由 `ingest` 产出，是"既有资产"的结构化转录。模型可引用、不可修改（`index.json` 带 sha256，改了就是另一个输入版本）。

### cases.json

```json
{
  "schemaVersion": 1,
  "generatedAt": "2026-12-11T02:10:53.073Z",
  "source": "../../test/fixtures/svn-repo",
  "totals": { "files": 1, "sheets": 4, "caseSheets": 3, "cases": 10 },
  "cases": [
    {
      "rowId": 4,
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
      "sourceSheet": "订单列表",
      "key": "订单列表#4",
      "unmappedValues": { "通过标准": "列表显示 10 行，分页显示「第 1 / 5 页」", "二级菜单（功能名）": "订单列表" }
    }
  ],
  "sheets": [
    { "file": "cases/采购订单-测试用例.xlsx", "name": "订单列表", "ok": true,
      "headerRow": 3, "fields": ["id", "title", "module", "precondition", "steps", "expected", "priority", "type", "date"],
      "rowCount": 5, "unmapped": [] }
  ]
}
```

`rowId` + `sourceSheet` + `sourceFile`（合并成 `key = "<sheet>#<row>"`）是回溯锚：报告里说"CASE-07 来自订单列表第 8 行"时人能在 Excel 里一眼找到。

`unmappedValues`（可选，additive）：**未识别列**（如「通过标准」「二级菜单（功能名）」）每行的非空值，键是原表头文本、值是原始单元格文本；空单元格不出现；没有未识别列或全空时**不写该键**（旧工程/fixture 形状不变）。业务数据可能因此落盘，外发前自审。`sheets[].unmapped` 仍是未识别列的列名列表，`probe` 的每个 sheet 额外带 `unmappedSamples`（每列最多 3 个非空样本，无未识别列时 `{}`）。

### manual.json

```json
{
  "schemaVersion": 1,
  "generatedAt": "2026-12-11T02:10:53.073Z",
  "source": "../../test/fixtures/svn-repo",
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
          "steps": [{ "marker": "1.", "text": "在顶部搜索区输入订单号或选择状态", "source": "list" }],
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

`steps[].source` ∈ `paragraph` / `list` / `literal`：编号来自段落自带 `numPr`、样式挂的 `numPr`、还是字面 `1.`。
`quotedTexts` 是**断言期望值的候选**：手册里 `「…」` 包住的多半就是页面文案，比模型自己编的可靠。

### index.json

```json
{
  "schemaVersion": 1,
  "generatedAt": "2026-12-11T02:10:53.073Z",
  "inputs": [{ "path": "cases/采购订单-测试用例.xlsx", "bytes": 9116,
               "sha256": "13085c8ed9ca…", "mtime": "2026-12-11T02:10:53.073Z", "kind": "cases" }],
  "skipped": [{ "path": "cases/旧用例.xls", "ext": ".xls",
                "reason": "旧版二进制格式（97-2003），请另存为 .xlsx/.docx" }],
  "warnings": [{ "file": "…xlsx", "code": "sheet.no-header", "sheet": "说明", "message": "…" }]
}
```

警告码（受控词表）：`sheet.no-header` · `sheet.unreadable` · `header.unmatched` · `row.incomplete` · `parse.failed` · `docx.empty`。

## facts（`.aat/facts/<page>.json`）

由 `recon` 产出。**锚点 id 全局唯一**，`plan` 只能引用它。

```json
{
  "schemaVersion": 1,
  "page": "order-list",
  "url": "https://uat.example.com/order/list",
  "title": "采购订单",
  "screenshot": ".aat/facts/order-list.png",
  "driver": "cli",
  "runId": "20261214-203500-ef01",
  "browserSessionId": "bs-0123456789ab",
  "browserSession": "login",
  "anchors": [
    {
      "id": "anchor-order-list-1",
      "locator": "getByRole('button', { name: '新建订单' })",
      "source": "recon",
      "stability": "high",
      "role": "button",
      "name": "新建订单",
      "tag": "button",
      "css": "button",
      "rect": { "x": 1200, "y": 96, "w": 96, "h": 32 }
    }
  ],
  "stats": { "nodes": 42, "anchors": 18 }
}
```

`driver`（`cli`|`pytest`）、`runId`（对应 `.aat/logs/<runId>.jsonl`，`--no-log` 时为 `null`）、`browserSessionId` / `browserSession`（Python 驱动为 `null`）是 additive 字段：用来把事实卡与那一次 `recon`、那一个浏览器会话串起来。

`recon --auth-state` / `browser.authState` 在**两个驱动**都生效：CLI 用 `apply_storage_state`（cookies + localStorage + sessionStorage）；pytest 用 `new_context(storage_state=<归一化 cookies+localStorage>)` + `add_init_script(<按 origin 恢复 sessionStorage>)`，自开自闭、`browserSessionId`/`browserSession` 仍为 `null`、`driver="pytest"`。注入成功会写浏览器审计 `state-apply`（`target` = 原样路径，不记内容）；缺失/坏文件/注入失败/`collect`/`shot` 失败**不写/不覆盖**事实卡（`.json`）；`shot` 已成功后 `close` 失败可能留下/覆盖 `<page>.png`，但无 `.json`。事实卡（`.json`）不新增字段、不写 auth-state 路径/值/JS；`url` 仍按 URL 凭据规则脱敏。

**`filter` / `warnings`（additive，O2 / v0.9.13 / #140 起）**：只有 `--only-text` 或页面 `targets` 过滤生效时，facts 顶层才出现 `filter: {targets, before, kept, dropped, source}`（`source`=`cli`|`page`；`targets` 脱敏后的文案列表、`before`=dedupe 后锚点数、`kept`=保留数、`dropped`=丢弃数）与（仅非空时）`warnings`（`filter-no-match`：保留 0；`filter-over-target`：保留 >10，不截断）；`stats.nodes` 仍为收集节点数、`stats.anchors`=保留锚点数；未过滤 facts 不含这两个键（旧形状/字节不变）。过滤后保留锚点原 `id`/顺序/空号不变（如 `anchor-idx-1`、`anchor-idx-3`）；旧 plan 若引用被过滤掉的锚点会报 `anchor.unknown`。过滤后 0 锚点仍写 facts（`anchors: []`、`stats.anchors: 0`、`warnings: ["filter-no-match"]`）+ PNG，exit 0，不触发 0 节点重试。

**无锚点快路径（O3）**：断言 `url` / `contains` / `notContains` / `minRows` / `custom` 与动作 `goto` / `waitForResponse` **不需要锚点**；只有当一个 case 的全部步骤与断言都无 `anchorId` 时，才可以 0 次 `recon`（`plan lint`→`lock`→`gen`→`run`）。任何 `visible`/`hidden`/`text`/`count`/`rowCount`/`value` 断言或 `click`/`fill`/`select`/`check`/`press`/`upload`/`hover` 等锚点动作仍必须先 recon；本工具不会自动跳过 recon。

`stability` 判定（`aatpy/core/anchors.py` 的 `to_anchor`）：

| 有 role + name / testid / label | `high` |
|---|---|
| placeholder / id | `medium` |
| 只能退到 `locator('<tag>')` | `low` |

`exact`（v0.9.10 起**默认**）：`role + name` 的锚点 `locator` 默认带 `exact: true`（`gen` 的 Python 表达式带 `exact=True`），锚点写 `exact: true`。原因：`getByRole` 的 name 默认是**子串**匹配——「查询」会同时命中隐藏菜单项「诉讼查询」（它不在锚点里，0.9.8 的「锚点间子串冲突」检测看不到，0.9.6 反馈 2.1）；exact 后只认全等。`name` 的空白归一成单空格（Playwright 的 accessible name 也归一）。**例外**：`name` 超过 40 字被截断时不加 `exact: true`（对不上全文，退回子串匹配）。同名的多个锚点（name 完全相同）仍会被 `dedupe` 合成一个，`exact` 解决不了——遇到就手工加限定或换锚点。

`css`（additive，v0.9.5）：从采到的 DOM 属性给的**建议 CSS 选择器**（`#id` → `[data-testid=…]` → `tag[name=…]` → `tag[placeholder=…]` → `tag[aria-label=…]` → `tag`）——给 `login --*-selector` 或手工排查参考，不保证唯一；同名元素要自己加限定。`recon` 的 `COLLECT_JS` 已经采了这些属性，`to_anchor` 之前丢掉了。

没有 `unstable` / `async` / `texts` / `requests` / `completeness` 这些字段——`recon` 不产出它们。

## assets（资产包布局、摘要与 provenance；v0.9.13 / #146）

- **资产目录**（`assets export --to <dir>`；`README.md`/`_meta.json` 必需、排除 digest）：`{README.md,_meta.json,plan.json,.aat/config.json,.aat/plan.lock.json,.aat/decisions/<scope>.json, 可选 .aat/sources/{cases,manual,index}.json, .aat/facts/*.json}`；不含 auth-state/login/runs/logs/explore/questions/evidence/test-report/PNG/tests/support/node_modules；`README.md` 列摘要/文件/页/来源/锁/边界（含“内部信息/不含登录态/仍需 login”）；`_meta.json`：
```json
{"schemaVersion": 1, "digestAlgorithm": "sha256-manifest-v1", "assetDigest": "sha256:…",
 "files": [{"path": "plan.json", "bytes": 123, "sha256": "sha256:…"}],
 "createdAt": "2026-12-16T21:00:00+08:00", "scopeDecision": ".aat/decisions/scope-x.json",
 "planHash": "sha256:…", "lock": {"hash": "sha256:…", "lockedAt": "…", "cases": 1},
 "sources": [{"path": "cases/订单.xlsx", "sha256": "…", "bytes": 3, "kind": "cases"}],
 "pages": [{"page": "home", "file": ".aat/facts/home.json", "anchors": 1, "anchorDigest": "sha256:…"}],
 "warnings": ["browser-authState-stripped"]}
```
- **digest**：内容文件（排除 README/_meta）按 POSIX 路径升序 `{path,bytes,sha256}` → 规范 JSON（`sort_keys=True,separators=(",",":")`）sha256 = `assetDigest`；config 规范 JSON、其余原样字节；`README`/`createdAt` 不计入。**source**：`_meta.sources` 绑定 `sources/index.json inputs[]`（`inputs[].path` / `sources[].path` 必须相对，允许 `..` 如 `../../x.xlsx`；拒绝对路径 `/…`、`C:…`、UNC `\\…`；路径只是元数据、绑定靠 sha256，不归一/不改写；v0.9.14）；源 Excel 不入包。**anchor**：每页 `{id: locator}` 规范 JSON sha256 → `_meta.pages`（导出时计算；过滤 facts 按保留锚点、facts 字节不变）。**lock**：原样带入、保留 `lockedAt`、`_meta.lock`/`planHash` 校验；不重算/不自动 lock。
- **导入后项目**：`assets import --from <dir> [--into <dir>]` 写资产内容 + `README.md` + `.aat/assets-meta.json`（`_meta` 副本 + `importedAt` + 相对 `assetDir`）；不写 `session.json`/scaffold/tests；目标仅空目录/不存在/root 仅 `.aat/logs`；根特例保留 logs。`session new --from-assets` 额外写 scaffold + `session.json.assetSource{assetDir,assetDigest,importedAt,pages}`（`.aat/assets-meta.json` 同源）。
- **`results.json` additive provenance**（Node/pytest/smoke/pipeline/`--no-log` 共用；**Node 与 pytest 同键序：放在 `summary` 后、`cases` 前**；旧 results 无 provenance 不改写/不迁移）：
```json
"provenance": {"mode": "fresh|from-assets|mixed", "assetDigest": null, "importedAt": null, "freshReconPages": []}
```
  无资产信息 → `fresh`（null/[]）；有 `.aat/assets-meta.json`/session `assetSource` → 按当前 facts 页重算 anchorDigest：新页或摘要变化页进 `freshReconPages`（升序）；空 → `from-assets`，非空 → `mixed`；meta 中已无当前 facts 的页不计 fresh；session 与 meta digest 不一致 → `content.asset-digest-mismatch`；meta 坏/缺 → `content.asset-invalid`。
- **报告来源行**（仅 run 有 provenance 时；唯一文案 `provenance_summary`，md/html/xlsx 汇总行/standalone/`--json` 同源）：`fresh（覆盖范围声明，非质量标签）` / `from-assets · 资产 sha256:<digest>（覆盖范围声明，非质量标签）` / `mixed · 资产 sha256:<digest> · 新增/变化页：a、b（覆盖范围声明，非质量标签）`；无 provenance 的旧 results 输出逐字节不变；来源不参与 `problems`/质量判定。
- **`compare`（`report --compare <baseRunId>`，独立 `test-report/compare.md`）**：
```json
{"schemaVersion": 1, "baseRunId": "…", "currentRunId": "…", "sameRun": false,
 "summary": {"base": {"total": 0, "passed": 0, "failed": 0, "skipped": 0},
             "current": {"total": 0, "passed": 0, "failed": 0, "skipped": 0},
             "delta": {"total": 0, "passed": 0, "failed": 0, "skipped": 0}},
 "cases": {"baseTotal": 0, "currentTotal": 0, "fixed": [], "regressed": [], "new": [], "removed": [], "unchanged": [], "changed": []},
 "provenance": {"base": {"mode": "unknown", "assetDigest": null, "freshReconPages": []},
                "current": {"mode": "fresh", "assetDigest": null, "freshReconPages": []},
                "sameAssetDigest": null, "changed": null},
 "collectError": {"base": false, "current": false}, "warnings": []}
```
  summary 取各 run `summary`（缺省 0，不按 cases 重算）；`cases` 重复 id 取首次 + `warnings`；case 按 id 聚合（重复取首次 + `warnings:["duplicate-case-id"]`）；`fixed=failed→passed`、`regressed=passed→failed`、`new=仅当前`、`removed=仅基准`、`unchanged=状态相同`、`changed=其余`（各列表按 id 升序、项 `{id,base,current}`）；provenance 旧/缺 → unknown；`sameAssetDigest` 仅两侧 digest 均非 null 时比较；`changed` 任一侧 unknown → null；`collectError` 仅布尔；compare.md 由 `scrub_text` + base secrets 清洗，不含原始 error/stderr/title/凭据；默认 summary/html/xlsx/standalone 逐字节不变；不传 `--compare` 不写/不删旧 compare.md。

## plan（项目根 `plan.json`，人可读）

```json
{
  "schemaVersion": 1,
  "feature": "采购订单",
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
      "steps": [
        { "action": "fill", "anchorId": "anchor-order-form-3", "value": "" },
        { "action": "click", "anchorId": "anchor-order-form-9" }
      ],
      "assert": [
        { "type": "url", "pattern": "**/order/list" },
        { "type": "contains", "expected": "订单列表" },
        { "type": "notContains", "expected": "无权限" },
        { "type": "text", "anchorId": "anchor-order-form-12", "expected": "订单号不能为空" }
      ]
    }
  ]
}
```

必填：`schemaVersion` / `feature` / `cases`；每条 case 必填 `id` / `title` / `priority` / `steps` / `assert`。

`assert` 可以是**单个对象**，也可以是**非空对象数组**（按数组顺序渲染；`shot(..., 99, "断言前：type+type")` 只发一次）。旧 plan（单对象、`custom` 不带 `language`）继续有效且 `plan_hash` 逐字节不变；`schemaVersion` 仍为 1。数组为空 / 元素不是对象 / 元素缺 `type` 分别报 `schema` 违规。

`assert.type` 词表（`aatpy/core/vocab.py` 的 `ASSERTS`，**唯一允许的断言自由度**）：

| type | 锚点 | 必填字段 | 生成（Python / Node） |
|---|---|---|---|
| `visible` | 是 | `anchorId` | `expect(loc).to_be_visible()` / `expect(loc).toBeVisible()` |
| `hidden` | 是 | `anchorId` | `expect(loc).to_be_hidden()` / `toBeHidden()` |
| `text` | 是 | `anchorId` `expected` | `to_have_text("…")` / `toHaveText("…")` |
| `count` | 是 | `anchorId` `expected` | `to_have_count(n)` / `toHaveCount(n)` |
| `rowCount` | 是 | `anchorId` `expected` | 同 `count`（`int(expected)`） |
| `minRows` | 否 | `expected`（≥1 的整数） | 页面表格**至少 N 行数据**（v0.9.11）：`expect(page.locator("table tbody tr").nth(N-1)).to_be_visible()` / `await expect(page.locator('table tbody tr').nth(N-1)).toBeVisible()`（自动等待；只认 `table tbody tr`） |
| `value` | 是 | `anchorId` `expected` | `to_have_value("…")` / `toHaveValue("…")` |
| `url` | 否 | `pattern`（没有就取 `expected`） | `to_have_url(re.compile("…"))` / `toHaveURL(new RegExp("…"))` |
| `contains` | 否 | `expected`（非空字符串） | `expect(page.locator("body")).to_contain_text("…")` / `toContainText("…")` |
| `notContains` | 否 | `expected`（非空字符串） | `not_to_contain_text("…")` / `not.toContainText("…")` |
| `custom` | 否 | `snippet`（非空）+ `language` + case 级 `needsHumanReview: true` | Python 片段（4 空格缩进）/ JS 片段（2 空格缩进） |

- `language` 只允许 `python`（默认，省略等价）或 `js`；未知值 → `assert.language`。Python 渲染器只渲染 `python`（遇 `js` 报 `content.assert-unsupported`，fix 指向 Node/改语言）；Node 渲染器只渲染 `js`（遇 `python`/缺省报错，fix 指向 `language: "js"` 或改 runner）。**同一个 plan 的 `custom` 只能用一种语言**，混用报 `assert.custom-language`（`caseId=null`）
- `needsHumanReview: true` 保持 **case 级**：case 里任一断言是 `custom`，就必须在 case 上标（否则 `assert.custom`）；数组里多条断言也一样
- `custom` 不再强制 `anchorId`（写了也会被渲染器忽略）；JS 片段可用 `page` / `expect`，不要写 `import` 或闭合 `});`；`verify` 仍会拦空 `snippet`（`spec.custom-snippet`，数组逐条检查）
- `hidden` 现在在词表内；`attribute` 不在词表（`gen` 里有历史分支，lint 会以 `assert.type` 拒掉，别用）

`url` 的 `pattern` 三种写法（`aatpy/core/gen.py` 的 `glob_to_regex`）：glob（`*` 不吃斜杠、`**` 跨段）、`re:` 前缀正则、以 `http(s)://` 开头时按整串锚定；其它写法（如 `/order`）编译成 `^[a-z][a-z0-9+.-]*://[^/]+/order$`——**相对路径自动放宽 origin**。

**不支持的类型**：

| type | 现状 |
|---|---|
| `api` / `poll` | `lint` 直接拒（`assert.unsupported`），`gen` 也拒——**不生成必红的占位代码** |
| `attribute` | 不在 `ASSERT_TYPES` 里，`lint` 用 `assert.type` 拒掉（别用） |

`plan lint` 的断言规则（`aatpy/core/plan.py`，rule 名稳定）：

| rule | 触发 |
|---|---|
| `schema` | `assert` 既非对象也非数组 / 空数组 / 数组元素不是对象 / 缺少 `type` |
| `assert.missing` | 无断言、空数组、数组元素缺 `type` |
| `assert.unsupported` | `api` / `poll` |
| `assert.type` | 不在词表 |
| `assert.anchor` | `visible` / `hidden` / `text` / `count` / `rowCount` / `value` 缺 `anchorId` |
| `assert.expected` | 需要 `expected` 的类型缺值；`contains` / `notContains` 的 `expected` 非字符串；`url` 缺 `pattern`；`minRows` 的 `expected` 不是 ≥1 的整数 |
| `assert.snippet` | `custom` 缺非空 `snippet` |
| `assert.language` | `custom` 的 `language` 不是 `python` / `js`（省略或空 = `python`） |
| `assert.custom-language` | 同一 plan 内 `custom` 混用 `python` 与 `js`（每个 plan 一条，`caseId=null`） |
| `assert.custom` | case 里有 `custom` 但 `needsHumanReview` 不是 `true` |

`steps[].action` 词表（`ACTIONS`）→ 生成代码：

| action | 生成 |
|---|---|
| `goto` | `page.goto(value)` |
| `fill` | `loc.fill(value)` |
| `click` | `loc.click()` |
| `select` | `loc.select_option(value)` |
| `check` | `loc.check()` |
| `press` | `loc.press(value or "Enter")` |
| `hover` | `loc.hover()` |
| `upload` | `loc.set_input_files(value)` |
| `waitForResponse` | `page.wait_for_response(value)` |

`anchorId` 会先被渲染成表达式：有 `role` 用 `page.get_by_role(role, name=…)`，否则把 `locator` 文本转换成 `page.get_by_*` / `page.locator`（`js_locator_to_py`，转不了直接报错）。

`tags` 含 `@smoke` → 生成物打 `@pytest.mark.smoke`；`run --smoke` 传 `-m smoke`。

### `.aat/plan.lock.json`

```json
{ "schemaVersion": 1, "hash": "sha256:3fa8da4d…", "cases": 1, "lockedAt": "2026-12-14T11:19:12+08:00" }
```

`hash` = `sha256(plan 的 JS 等价 JSON 序列化)`（键序保持、无空格、数字按 JS 规则），与历史实现逐字一致。

## gen（`.aat/gen.json`）

```json
{
  "schemaVersion": 1,
  "files": [
    { "path": "tests/test_采购订单.py", "sha256": "sha256:…" },
    { "path": "support/evidence.py", "sha256": "sha256:…" }
  ]
}
```

`verify` 用它对账：文件不在 → `gen.missing`；sha256 不一致 → `gen.hand-edited`。

## run（`.aat/runs/<run-id>/results.json`）

```json
{
  "schemaVersion": 1,
  "runId": "20261211-094000-a3f1",
  "startedAt": "2026-12-11T09:40:00.000+08:00",
  "durationMs": 12700,
  "command": "aatpy run --smoke",
  "fingerprint": {
    "python": "3.12.4",
    "runner": "pytest-playwright/1.42.0",
    "browser": "chrome",
    "os": "darwin-arm64"
  },
  "evidence": { "enabled": true, "source": "runner" },
  "summary": { "total": 7, "passed": 7, "failed": 0, "skipped": 0, "flaky": 0 },
  "setup": {
    "login": { "runId": "20261214-203000-abcd", "browserSessionId": "bs-0123456789ab",
               "browserSession": "login", "save": "auth-state.json",
               "savedAt": "2026-12-14T20:30:00+08:00", "mode": "login" },
    "recon": [ { "page": "order-list", "runId": "20261214-203500-ef01",
                 "browserSessionId": "bs-0123456789ab", "path": ".aat/facts/order-list.json" } ]
  },
  "cases": [
    {
      "id": "CASE-01",
      "title": "首页能打开",
      "status": "passed",
      "durationMs": 2200,
      "retries": 0,
      "artifacts": { "shots": [".aat/runs/<id>/shots/CASE-01-01-001.png"], "trace": ".aat/runs/<id>/test-results/…/trace.zip" },
      "shotIndex": [{ "step": 1, "label": "完成：goto /", "file": "CASE-01-01-001.png", "schemaVersion": 1 }]
    }
  ]
}
```

要点：

- `fingerprint`（v0.9.5 起）：Node 结果也写 `os`（`platform.system().lower() + "-" + platform.machine()`）与 `baseUrl`（配置里配了才有）；pytest 结果同样带 `baseUrl`；`report` 的「环境」行用 `env_summary()` 渲染 `baseUrl · os · browser · runner [· Python x]`，**没有 python/node 字段时不再写 `Python -`**（Node 结果本来是 `playwright-node · Python -` 自相矛盾）
- `fingerprint.python` 是 **Python 版本**（键名 `node` → `python` 是键名修正、值语义不变）；旧结果可能只有 `fingerprint.node`，`report` / `report_html` 按 `python → 旧 node → -` 回退读取；`report` 文案写 `Python {python}`；新结果不写 `node`；Node 执行器结果无 Python 字段，显示 `Python -`；外部消费者应优先 `python`、缺省回退 `node`
- `cases[].error` 与 `collectError.stderr` 在 `run` 写盘前经 `scrub_text`（old-main：绝对 URL userinfo/凭据 query/fragment 与 baseUrl 凭据片段 → `***`；相对/嵌套 URL 为 N8 ①/③ residual）；`report` 复制 events 时再脱敏一次（old-main 规则）。**N7 边界（N7-A 已修 + N7-B 保留；B2/O3 收口）**：新 run `cases[].shotIndex[].label` 写盘前经 `redact_label` 清洗（pytest/Node；URL/已知凭据清洗遵循 old-main；相对/嵌套 URL 片段按 N8 ①/③ residual）；`report` summary/HTML 渲染时清洗 labels（旧 dirty results 也覆盖）；归档 `evidence/shots/index.jsonl` 再洗（旧 run；**语法坏行/非对象行/`label` 非字符串或缺失行跳过（B2）**；合法行保留其余字段）；**N7-B 保留**：`raw/report.json`、`raw/playwright-report.json`、`test-results/`、`trace.zip`、PNG、源 `shots/index.jsonl`、旧 `results.json`/旧 `.aat`、Node 原始 events、生成 `tests/` 标签；不迁移旧 `.aat`。
- `setup`（可选，additive）：准备步骤（`setup`）是“最近准备步骤引用”：`setup.login` 取项目最近一次成功 `login`（含 `login --save-only`）写入的 `.aat/login/state.json`，不校验本轮 `browser.authState` 或登录态是否仍有效；`setup.recon` 只收录被 plan 引用到锚点且有 `runId` 的事实卡。它不代表本轮实际使用了这些登录态/事实卡。两类都没有时**不写该键**（旧形状不变）；`report` 据此渲染「准备步骤」并在有 setup 时附说明，`triage` / `replay` 不读它；加字段不升 `schemaVersion`（仍为 1）
- `flaky` 恒为 0（没有重试机制）；`retries` 恒为 0
- 失败用例额外带 `error: { message, stackFirstLine, signature }`；`signature` 是数字归一化后的错误指纹，用于"同一处反复挂"的聚类。**pytest 与 Node 执行器同形**：`message`/`stackFirstLine` 取首行，Node 的 `error.message` 先去掉 ANSI 颜色码再落盘；`triage` 也兼容旧 Node 结果把 `cases[].error` 写成裸字符串（按首行归一）
- pytest 没跑成（退出码不是 0/1，或收集到 0 条用例）时额外带：

```json
{ "collectError": { "exitCode": 5, "message": "pytest 退出码 5（没有收集到用例）", "stderr": "…" } }
```

此时 `run` 以 `content.run-failed`（exit 1）结束，`results.json` 仍会写盘。

### 证据（`.aat/runs/<run-id>/`）

```
<run-id>/
├── results.json
├── raw/report.json              pytest-json-report 的原生报告
├── shots/
│   ├── <CASE>-<step:02d>-<seq:03d>.png
│   └── index.jsonl              每行 {schemaVersion,caseId,step,label,file,ts}
├── events/<CASE>.jsonl          每行 {schemaVersion,t,kind,…}
└── test-results/<用例>/trace.zip
```

`shots` 由生成物里的 `shot(page, caseId, step, label)` 写（`step=99` 表示"断言前"；**`step=100` 表示"失败"**——v0.9.9 起生成物把用例主体包 try/except，动作或断言抛错时先补一张「失败」截图再 re-raise）；`events` 由 `support/evidence.py` 的 `_Collector` 写：

| `kind` | 字段 |
|---|---|
| `console` | `type`（log/warning/error…）、`text`（≤500 字） |
| `pageerror` | `text`（≤1000 字） |
| `request` | `method`、`url`（≤500 字，只记 xhr/fetch） |

上限：单用例 3000 条事件；写盘前脱敏（去 URL userinfo、凭据 query 与 fragment/hash query 参数值换 `***`）；没有事件就不落文件。Python 采集器（`evidence.py`）写盘前脱敏；Node 模板（`evidence.ts`）记录原始事件，`report` 复制 events 时会再按同一规则脱敏。

`results.json` 里对应的 `artifacts` 字段：`shots`（相对路径数组）、`trace`（相对路径；pytest 与 Node 两种执行器都会把 `test-results/**/trace.zip` 按 CASE 号挂回）、`events`（相对路径）。`report` 归档时：`events/*.jsonl` 再脱敏后复制（old-main URL 规则；非 URL 页面/console 文本保留；相对/嵌套 URL 为 N8 ①/③ residual）；`shots/` 的 PNG 原样复制、`index.jsonl` 归档副本逐行清洗 `label`（旧 run 再洗；JSON 语法坏行/非对象行/label 非字符串或缺失行跳过（B2）；合法行保留其余字段）；`trace.zip` 原样复制；源 `.aat/runs/<id>/shots/index.jsonl` 保持 raw；不迁移旧 `.aat`/旧 results；**当前 run 无源 `shots/index.jsonl` 时旧归档 index 不自动清理（O3，既有行为）**。

### 报告归档（`test-report/evidence/`）

`report` 把证据复制/脱敏到报告目录，链接才不 404：

```
test-report/
├── summary.md
├── report.html
└── evidence/
    ├── shots/<CASE>-<step:02d>-<seq:03d>.png
    ├── events/<CASE>.jsonl          复制前再脱敏一次（老 run 的脏数据也洗）
    └── traces/<CASE>/trace.zip      按用例归档
```

## explore（`.aat/explore/<ts>/actions.jsonl`，`do` 的证据）

`do` 每轮在 `.aat/explore/<YYYYMMDD-HHMMSS>/` 下写截图/快照与 `actions.jsonl`；每条记录保留原 `kind`，并新增关联字段（`--no-log` 时 `runId:null`）：

```json
{"kind": "click", "text": "查询", "shot": ".aat/explore/20261214-204709-3d1c/click-1.png",
 "runId": "20261214-204709-3d1c", "browserSessionId": "bs-0123456789ab", "browserSession": "login"}
```

- `fill` 的 `value` 恒为 `"***"`；`snapshot` 只记 `url` / `count`（节点文本在 `snapshot.json` 里，不进日志）
- `fill` 的值在 `command.start.argv`、`browser.action.error`、explore `error`、stderr、`--json` 里也都打码为 `***`（R2；CLI 报错回显 `run-code` JS 时先清洗）
- explore 所有字符串字段写盘前过 `redact_record`：`click.text`/`fill.label`/`press.key` 里的**绝对 URL** 凭据（userinfo / 凭据 query / fragment，old-main R9）也打码，普通业务文本/path/`phone=`/JS 保留；相对 URL/嵌套 `next=` 为 N8 ①/③ residual；`goto`/`attach`/`snapshot` 的 URL 字段经 `redact_url`（含 fragment/hash query；old-main 不递归嵌套）；`do shot` 的 URL 形式名称取路由末段；fill 值一律 `***`
- 隐式 `_ensure_open` 会额外记一条 `{"kind":"open","url":"about:blank","reason":"ensure-open"}`
- 审计事件流的 canonical 载体是 `.aat/logs/<runId>.jsonl`；explore 是证据目录，两者通过 `runId` + `browserSessionId` 关联

## login 产物（`.aat/login/`）

```json
// question.json（验证码待答时；不含 user / password / 答案 / 密码来源）
{"kind": "captcha", "image": ".aat/login/captcha.png", "url": "http://site/#/login",
 "session": "login", "browserSessionId": "bs-0123456789ab", "runId": "20261214-203000-abcd",
 "captchaSelector": "#captchaImg", "captchaInput": "#captcha", "submit": "#loginBtn",
 "userSelector": "#user", "passwordSelector": "#pwd", "save": "auth-state.json",
 "ask": "读出图片里的验证码，用 --captcha <答案> 续跑（同一个 --session）",
 "then": "aatpy login --session login --captcha <答案> --save auth-state.json"}
```

```json
// state.json（登录成功 / --save-only 成功；--no-log 时 runId 为 null；url 已脱敏）
{"schemaVersion": 1, "savedAt": "2026-12-14T20:30:00+08:00", "runId": "20261214-203000-abcd",
 "browserSessionId": "bs-0123456789ab", "browserSession": "login", "save": "auth-state.json",
 "mode": "login", "url": "http://site/#/home"}
```

`question.json` / `state.json` 的 `url` 经凭据脱敏（去掉 userinfo；凭据 query 与 fragment/hash query 参数值 → `***`）；不含 user / password / 验证码答案 / 密码来源。旧版 `question.json`（缺新字段）按 `None` 处理；缺到补不齐三件套时 `login` 报 `usage.missing-arg`，不会崩。成功后会删除 `question.json`。

## triage（`.aat/triage.json`，`--apply` 才写）

```json
{
  "schemaVersion": 1,
  "runId": "20261211-094000-a3f1",
  "items": [
    {
      "caseId": "CASE-07",
      "title": "新建订单：保存后回列表",
      "errorSignature": "…",
      "ruleHits": ["api-business-error"],
      "candidates": [{ "class": "B", "rule": "api-business-error", "confidence": 0.6,
                       "why": "接口返回业务错误码或空数据，可能是产品缺陷" }],
      "evidence": [],
      "class": "B",
      "rationale": "接口 /api/order/create 返回 code=200 但 data=null，手工复现同样失败。",
      "action": "保留红，提缺陷单",
      "decisionId": "triage-CASE-07-2f81",
      "ruleAgreement": true
    }
  ],
  "stillUndetermined": [],
  "ignoredDecisions": 0
}
```

`class` ∈ `A|B|C|未定性`，词表与规则见 [`docs/01-WORKFLOW.md`](01-WORKFLOW.md) 阶段 7。`apply` 只合并**同一 `runId`** 的 triage 决策，其它轮次的计入 `ignoredDecisions`。

## decision（`.aat/decisions/<id>.json`）

```json
{
  "schemaVersion": 1,
  "decisionId": "triage-CASE-07-2f81",
  "kind": "triage",
  "createdAt": "2026-12-11T09:52:10+08:00",
  "inputsHash": "sha256:1b9e…",
  "payload": { "caseId": "CASE-07", "class": "B", "action": "保留红" },
  "rationale": "接口返回 200 但 data=null，手工复现同样失败，判断为产品缺陷。",
  "evidence": [".aat/runs/20261211-094000-a3f1/shots/CASE-07-01-001.png"],
  "supersedes": null
}
```

- `kind` ∈ `scope|case|triage|patch|stop`；`rationale` ≥ 20 字符
- `evidence[]` 必须是**项目内相对路径且文件真实存在**（`triage` 必填）
- `inputsHash` = `sha256(payload 按键排序的 JSON)`，用来重现"当时基于哪一版输入"
- 决策是**事件**：同输入再写一次会多一条记录，不承诺幂等；`supersedes` 目前恒为 `null`（没有命令会写它）
- 落盘前 `payload` 与 `rationale` 过一遍 `aatpy/core/redact.py`：URL 去 userinfo、`password/token/secret` 等字段换 `***`；**业务字段（`caseId`、账号、手机号）原样保留**（DECISION-003）

⚠️ 脱敏只覆盖凭据，不覆盖业务数据：**不要把密码写进决策**，它可能以别的字段名躲过词表。

## log（`.aat/logs/<run-id>.jsonl`）

一行一个事件，结构与事件词表见 [`docs/04-AUDIT-LOG.md`](04-AUDIT-LOG.md)。

## 版本与迁移（实际行为）

- 读不出来不静默跳过：`.aat/config.json` 坏 → `content.config-bad`；`.aat/facts/*.json` 有坏文件 → `content.facts-bad`；`.aat/gen.json` 缺失/坏 → `content.not-generated`
- 加字段：不升版本（读取方忽略未知字段）；本次新增的 `unmappedValues` / `unmappedSamples` / facts 关联字段 / `results.json.setup` / explore 关联字段都是 additive
- 改字段语义：升 `schemaVersion`；**当前只有 `plan` 会检查版本**（过新 → exit 3）
- **键名修正（`fingerprint.node` → `fingerprint.python`）**：值语义不变（都是 Python 版本），读取端兼容旧 `node`；**不升 `schemaVersion`**（`results.json` / `plan` 仍为 1）、不双写、不迁移旧 run；外部消费者优先 `python`、缺省回退旧 `node`（仅当未来改值语义/结构时才评估升版）
- **没有 `migrate` 命令**，也没有证据格式迁移逻辑：升级工具后重跑 `aatpy gen` 刷新 `support/evidence.py` 即可

> 最后核对：v0.9.14 · 2026-12-17 · 对应 aatpy 22 命令 / 871 测试

## 覆盖类别（`category`）与 `notCovered`

`category` 必须取自词表：`render` `search` `paging` `boundary` `validation` `permission` `flow`。
每个类别要么有用例、要么写进 `notCovered`。

`notCovered[].what` **写中文也认**（`搜索` / `查询` 匹配 `search`，`分页` 匹配 `paging`，以此类推），
不要求先查英文词表；`plan lint` 的错误提示会列出可选类别。

> 最后核对：v0.9.14 · 2026-12-17 · 对应 aatpy 22 命令 / 871 测试