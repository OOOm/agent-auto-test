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
│   ├── pages.json              项目级探索清单（#238 A/B：页面/targets/needsRecon + lastRecon）
│   ├── pages.key               项目密钥（HMAC-SHA256 指纹；0600，不写清单/不进资产）
│   ├── pages.lock              项目清单跨进程锁（0600；POSIX flock/Windows msvcrt）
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
      "matchCount": 1,
      "role": "button",
      "name": "新建订单",
      "tag": "button",
      "css": "button",
      "rect": { "x": 1200, "y": 96, "w": 96, "h": 32 }
    }
  ],
  "stats": { "nodes": 42, "anchors": 18 },
  "collectedAt": "2026-12-17T09:30:12+08:00",
  "anchorDigest": "sha256:…"
}
```

**`collectedAt` / `anchorDigest`（additive，v0.9.15 / #168，B）**：所有 facts 写入口（CLI 单页 / `--from-pages` 批量 / pytest 驱动）都汇聚到 `recon` 的 `_write_facts`：成功写盘时追加 `collectedAt`（ISO8601 **带本地时区偏移**、秒精度，如 `2026-12-17T09:30:12+08:00`；与 `lockedAt`/`startedAt`/`createdAt` 同格式，CI 在 UTC 时为 `+00:00`）与 `anchorDigest`（**写入的** `anchors` 的 `{id: locator}` 规范 JSON sha256，与 `_meta.pages[].anchorDigest` / `plan.lock.anchorDigest` 同一 `anchor_digest` 算法；`anchors: []` 时 = `anchor_digest([])` = sha256(`{}`)）。`--only-text` 过滤后按**保留的** anchors 算（`stats.anchors` 同源）；`--no-log`（`runId:null`）也写；失败/跳过页仍不写 facts（不覆盖旧 facts）；`schemaVersion` 仍为 1；旧 facts 无两字段照常（读取方不要求）。**`anchorDigest` 只是采集时的信息字段，不是判据**：`plan lint`/`gen`/`assets export` 一律按 `anchors` 现算（不读存储值）；`collectedAt` 不参与任何 pass/fail 判定（没有「多久算过期」规则）；`_meta.pages`/README 不加 `collectedAt`；普通 pages 文件运行的 `--from-pages` `pages[]` 条目形状不变（仍 `{page,url,status,path,anchors,stats[,filter][,warnings]}`），只有项目清单模式的 `unchanged` 跳过条目 additive 带 `reusedFrom`/`anchors`/`anchorDigest`/`collectedAt`（见下节）；单页 `recon --json` 的 data 因 `{**facts, path}` 自然带两字段（additive）。

**`matchCount`（additive，v0.10.x / #194；仅 recon 写 facts）**：dedupe **之前**同一页 `to_anchor()` 候选里，与这个 anchor 的 `locator` 字符串完全相同的候选 anchor 数（整数 ≥1）。例：5 个「带入」被 dedupe 成 1 个 anchor → 它的 `matchCount: 5`；作者据此用 `steps[].nth` / `asserts[].nth` 取第 N 个。`--only-text` / 页面 targets 过滤不重算（计数用过滤前的全页候选，filter 保留的 anchor 仍带原 matchCount）。`matchCount` 不进 `anchor.id`/`locator`/`anchorDigest`/lock/plan_hash；旧 facts 无该字段照常（读取方不要求）。口径是「recon 采到的候选节点」的数量（不是任意 Playwright locator 在 DOM 上的全量 count）。

**`semanticSource`（additive，v0.9.17 / #180 R1；仅 recon 本次启用 `browser.aria` 时写）**：anchor 在 `stability` 之后多一个 `"semanticSource": "native" | "patched"`。判定按**元素**：`COLLECT_JS` 每个节点多一个内存布尔 `ariaPatched: el.hasAttribute('data-aat-aria-patched')`（选择器集合不扩，仍 `[role]` 等；这个布尔只用于 `to_anchor`，不写进 facts）；核心补丁给**自己写了 role** 的元素打 `data-aat-aria-patched="1"` → 该元素的 anchor 为 `patched`；原本有 role / 原生元素 / 无 marker → `native`（patched listbox 里的原生 button 仍是 native）。`recon` 仅在本次 `aria_init_script(config)` 非 None 时把 `semantic_source=True` 传给 `to_anchor`；**关闭 aria 时 anchor/facts 完全不含该键**（旧 facts 逐字节不变）。`semanticSource` 不参与 `anchor.id` / `anchorDigest` / plan_hash / lock / assets 摘要（仍只取 `{id: locator}`）；补丁后 locator 变化 → `anchor.stale` / `content.anchor-stale` 照常。页面自定义同名 marker 可能被误判为 `patched`（已知边界）。

`driver`（`cli`|`pytest`）、`runId`（对应 `.aat/logs/<runId>.jsonl`，`--no-log` 时为 `null`）、`browserSessionId` / `browserSession`（Python 驱动为 `null`）是 additive 字段：用来把事实卡与那一次 `recon`、那一个浏览器会话串起来。

`recon --auth-state` / `browser.authState` 在**两个驱动**都生效：CLI 用 `apply_storage_state`（cookies + localStorage + sessionStorage）；pytest 用 `new_context(storage_state=<归一化 cookies+localStorage>)` + `add_init_script(<按 origin 恢复 sessionStorage>)`，自开自闭、`browserSessionId`/`browserSession` 仍为 `null`、`driver="pytest"`。注入成功会写浏览器审计 `state-apply`（`target` = 原样路径，不记内容）；缺失/坏文件/注入失败/`collect`/`shot` 失败**不写/不覆盖**事实卡（`.json`）；`shot` 已成功后 `close` 失败可能留下/覆盖 `<page>.png`，但无 `.json`。事实卡（`.json`）不新增字段、不写 auth-state 路径/值/JS；`url` 仍按 URL 凭据规则脱敏。

## 项目级探索清单（`.aat/pages.json`，v0.10.x / #238 A/B）

项目级页面清单，供下一次 `recon --from-pages .aat/pages.json` 直接复用；由 `recon` 自动维护（不是 `plan`/`lock` 的输入，也不被 `plan lint`/`gen` 读取）。格式复用 `--from-pages` 的 `{"pages":[...]}`（也接受根数组）：

```json
{
  "schemaVersion": 1,
  "pages": [
    {"name": "order-list", "url": "/#/order/list", "targets": ["查询", "新增"],
     "title": "订单列表",
     "lastRecon": {"at": "2026-12-26T19:00:00+08:00", "facts": ".aat/facts/order-list.json",
                   "anchors": 5, "anchorDigest": "sha256:…", "fingerprint": "hmac-sha256:…",
                   "runId": "20261226-190000-ab12"}},
    {"name": "home", "url": "http://site/#/home", "needsRecon": true}
  ]
}
```

- **行字段**：`name`（解析后的页名，显式写入以稳定复用；重名仍 fail-fast）、`url`（输入里生效的 `url`/`href` 原文；相对 URL 保持相对，复用按当前 `baseUrl` 解析）、`targets`（页行自带，原样保留；空/全空白视为不过滤）、`needsRecon`（布尔；`false` 永不探查、`true` 每次强制重探、缺失=可增量）、用户额外字段（如 `title`，原样保留）；`lastRecon` 由工具维护（`at`/`facts`/`anchors`/`anchorDigest`/`fingerprint`/`runId`）。CLI `--only-text` 原文不写入清单（只影响当次运行/指纹）。
- **文件/并发（ATO-2026-029 R3）**：`.aat/pages.json`、`.aat/pages.key`、`.aat/pages.lock` 为普通文件（新文件 0600；既有更严且 owner 可读的权限如 0400 写回时保留；更宽或 owner 不可读（0000/0200/0100）收紧到 0600；Windows 的 0600 不映射 ACL，仅 POSIX 权限位）；`.aat` 目录本身或上述文件为符号链接、`.aat/pages.lock` 不是普通文件 → `content.pages-missing`，不跟随/不覆盖/不写到项目根外（仅 `--from-pages` 批量流程的 pages 状态文件；默认 `.aat/logs/` 与单 `--url` recon / `do` / `login` 仍沿用既有行为）；清单写回为原子写（同目录 `.pages-*.tmp` → fsync → `os.replace`；成功写回后清理残留 `.pages-*.tmp`）；`recon --from-pages` 的清单事务（**读取**→合并→写回）持有 `.aat/pages.lock`（POSIX `flock` / Windows `msvcrt` 1 字节轮询）：普通/稀疏 pages 文件在取锁前预检，**项目清单输入在锁内读取/校验**；并发 recon 命令串行化（不丢行/不坏 JSON；命令内 `--workers` 并行共享该进程单锁；锁覆盖整个批量运行）。`.aat/pages.key` 为 32 字节随机 HMAC 密钥（64 hex；无效/缺失视为新密钥并重写；不进清单/不被 assets export 携带）。
- **upsert / 稀疏更新（A）**：任意 `recon --from-pages <file>` 在通过预检后把本次行写入（全跳过在短路前；其余在 auth 文件加载成功后、逐页前；auth 文件缺失/坏不写回）；普通/稀疏文件以已有项目清单为底，按 `name` upsert：已有行原位更新、新行追加、未列出行保留；只运行本次输入列出的页。项目清单作为输入时按输入顺序归一/保序：只要旧 `lastRecon.fingerprint` 仍匹配就保留（`title`/额外字段/`needsRecon` 变化不丢；url/targets/source/aria/auth/过期状态/session 变化则丢）。普通/稀疏文件运行时，只有更新行内容未变且旧指纹匹配才保留旧 `lastRecon`，否则丢弃。坏/不可读/非普通文件/符号链接 `.aat/pages.json` → `content.pages-missing` 且不覆盖，空 → `content.no-pages`。
- **疑似凭据行（ATO-2026-029 R4）**：解析后 URL 经 `redact_url` 会改写，或原始 `targets` 任一项经 `redact_text` 会改写 → 该页不写入 `.aat/pages.json`（写回时移除同名旧行；全部行都如此则不留下清单文件），stderr 固定 warning（只含页名、不回显值）；仍可运行/写 facts；按**最终生效行**判定（当前输入的同名行覆盖旧 base 行时只看当前行：旧凭据行被新的干净同名行替换 → 新行正常落盘且不误警告）；项目清单输入中的疑似凭据行不参与 unchanged 复用（**强制运行**，即使 `needsRecon:false`；写回时移除）。普通行继续可读复用（0600）。
- **增量复用（B，仅输入路径解析为 `.aat/pages.json`）**：页面返回 `status:"skipped", reason:"unchanged"` 并带 `reusedFrom:".aat/facts/<page>.json"`、`anchors`、`anchorDigest`、`collectedAt`；不启浏览器/不访问该页/无 `browser.session`。复用前校验：`lastRecon.fingerprint` 一致；facts 存在、合法、`schemaVersion:1`、`page`/脱敏 `url` 匹配；有 `collectedAt`；`facts.anchorDigest`、`lastRecon.anchorDigest` 与现算 `anchor_digest(anchors)` 三方一致。任一项不符即重探；旧 facts 缺 `collectedAt`/`anchorDigest` 也重探。成功后刷新 `lastRecon`（含 `at`/`facts`/`anchors`/`anchorDigest`/`fingerprint`/`runId`）；失败/跳过不写/不覆盖 facts。
- **指纹（ATO-2026-029 R2/R1）**：`lastRecon.fingerprint` = `hmac-sha256:<hex>`（项目密钥 `.aat/pages.key`，HMAC-SHA256 over 规范 JSON）：page、解析后 URL、有效 targets/source、aria 脚本、采集器摘要、`auth`（`none` / `unreadable` / `sha256:<auth-state 文件内容>:<ok|expiring|expired>`）与 base `session` 名。旧 `sha256:` 指纹/旧密钥/缺 key 元数据不匹配 → 一次重探后刷新。`expired`/`unreadable` auth token 永不复用；`expiring`（24h 内临期未过期）指纹一致可复用；auth 内容变化/增删 auth/session 名变化 → 重探。全跳过短路不建 `browser.session`/不注入 auth；但 auth 配置/状态变化会先重探（auth 文件缺失/坏按既有 `env.auth-state-*` 失败）。预登录会话登录/登出/换账号在浏览器外不可观测 → 仅 session 名入指纹（文档化边界）。
- **边界**：`unchanged` 只是本地清单 + facts 摘要自洽，**不检测线上 DOM/JS 是否改版**；要强制重探，把该行 `needsRecon` 设为 `true`（`false`=跳过；删掉或改回缺失=恢复增量；项目清单凭据行例外：强制运行）。不新增 `filtered` 跳过原因。`summary.anchors` 计入 `unchanged` 复用锚点（`needsRecon=false` 不计）。普通行镜像用户页面 URL/targets 原文（0600；含疑似凭据的行不落清单；不含 auth-state 值/CLI `--only-text`/密钥）；不要把凭据写进页面清单。不改 `plan_hash`/lock/`anchorDigest` 算法。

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
- **verify 的边界与 `freshness`（v0.9.15 / #168，E）**：`assets verify` 只做**自洽校验**——本包内容 / digest / 锚点摘要 / lock / sources 记录互相一致；**不访问线上页面、不读取源 Excel、不比较调用方项目 `.aat/sources/index.json`、不检测过期**（调用方 index 改了/删了或源 Excel 改/删了，verify 仍 `ok:true`）；`verify --json` 末尾 additive `"freshness": "not-checked"`（仅 verify；`export`/`import` 的 data 不加）；文本第 1 行保持 `资产校验通过：<assetDir>（digest …；N 文件 / P 页 / S 来源）`，其后加 `说明：仅自洽校验——校验资产包内 digest / 锚点摘要 / lock / sources 记录彼此一致；不对比线上页面、不读取源 Excel、不检测过期（freshness: not-checked）。`；README「边界与安全」同口径。`aatpy verify`（顶层）不查 lock/锚点/新鲜度。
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

必填：`schemaVersion` / `feature` / `cases`；每条 case 必填 `id` / `title` / `priority` / `steps` / `assert`。 可选（v0.9.19 / #189）：`cases[].timeoutMs`（1–3600000 整数毫秒，Node-only）与 `steps[].nth` / `asserts[].nth`（见下）。可选（#191，Node-only）：`cases[].preSteps` 与 `cases[].storage`（深链上下文，见下）。

`assert` 可以是**单个对象**，也可以是**非空对象数组**（按数组顺序渲染；`shot(..., 99, "断言前：type+type")` 只发一次；**全部断言通过后**再发一次 `shot(..., 101, "断言后：全部断言通过")`，v0.9.16 / #176），详见下文「证据（`.aat/runs/<run-id>/`）」。旧 plan（单对象、`custom` 不带 `language`）继续有效且 `plan_hash` 逐字节不变；`schemaVersion` 仍为 1。数组为空 / 元素不是对象 / 元素缺 `type` 分别报 `schema` 违规。

`assert.type` 词表（`aatpy/core/vocab.py` 的 `ASSERTS`，**唯一允许的断言自由度**）：

| type | 锚点 | 必填字段 | 生成（Python / Node） |
|---|---|---|---|
| `visible` | 是 | `anchorId` | `expect(loc).to_be_visible()` / `expect(loc).toBeVisible()` |
| `hidden` | 是 | `anchorId` | `expect(loc).to_be_hidden()` / `toBeHidden()` |
| `text` | 是 | `anchorId` `expected` | `to_have_text("…")` / `toHaveText("…")` |
| `count` | 是 | `anchorId` `expected` | `to_have_count(n)` / `toHaveCount(n)` |
| `rowCount` | 是 | `anchorId` `expected` | 同 `count`（`int(expected)`） |
| `minRows` | 否 | `expected`（≥1 的整数） | 页面表格**至少 N 行数据**（v0.9.11；v0.9.16 起只数「数据行」）：`expect(page.locator(MIN_ROWS_SELECTOR).nth(N-1)).to_be_visible()` / `await expect(page.locator(MIN_ROWS_SELECTOR).nth(N-1)).toBeVisible()`（自动等待；选择器见下「`minRows` 的『数据行』口径」；`rowCount` 不变） |
| `value` | 是 | `anchorId` `expected` | `to_have_value("…")` / `toHaveValue("…")` |
| `url` | 否 | `pattern`（没有就取 `expected`） | `to_have_url(re.compile("…"))` / `toHaveURL(new RegExp("…"))` |
| `contains` | 否 | `expected`（非空字符串） | `expect(page.locator("body")).to_contain_text("…")` / `toContainText("…")` |
| `notContains` | 否 | `expected`（非空字符串） | `not_to_contain_text("…")` / `not.toContainText("…")` |
| `custom` | 否 | `snippet`（非空）+ `language` + case 级 `needsHumanReview: true` | Python 片段（4 空格缩进）/ JS 片段（2 空格缩进） |
| `inputValueContains` | 否 | `expected`（非空字符串） | 整页 `input, textarea, select` 的 DOM `.value` 任一 includes `expected`（含隐藏/disabled，5s 自动等待）：Node `expect.poll(... , { timeout: 5000 })` / pytest `page.wait_for_function(..., arg=expected, timeout=5000)`（v0.9.19 / #189） |

- `language` 只允许 `python`（默认，省略等价）或 `js`；未知值 → `assert.language`。Python 渲染器只渲染 `python`（遇 `js` 报 `content.assert-unsupported`，fix 指向 Node/改语言）；Node 渲染器只渲染 `js`（遇 `python`/缺省报错，fix 指向 `language: "js"` 或改 runner）。**同一个 plan 的 `custom` 只能用一种语言**，混用报 `assert.custom-language`（`caseId=null`）
- `needsHumanReview: true` 保持 **case 级**：case 里任一断言是 `custom`，就必须在 case 上标（否则 `assert.custom`）；数组里多条断言也一样
- `custom` 不再强制 `anchorId`（写了也会被渲染器忽略）；JS 片段可用 `page` / `expect`，不要写 `import` 或闭合 `});`；`verify` 仍会拦空 `snippet`（`spec.custom-snippet`，数组逐条检查）
- `hidden` 现在在词表内；`attribute` 不在词表（`gen` 里有历史分支，lint 会以 `assert.type` 拒掉，别用）

**`minRows` 的「数据行」口径（v0.9.16 / #176）**：`minRows` 只数**数据行**——两渲染器共用同一个选择器常量 `aatpy/core/gen.py::MIN_ROWS_SELECTOR`（`gen_node` 从 `gen` 导入，不各写一份）：

```text
table tbody tr:not(.ant-table-placeholder):not(.ant-table-measure-row):not(.el-table__empty-row):not(.v-data-table__empty-wrapper):not(:has(td[colspan]:only-child))
```

- 排除：Ant Design 空态占位行 `.ant-table-placeholder`、Ant Design 滚动表格测量行 `.ant-table-measure-row`、Element 空态行 `.el-table__empty-row`、Vuetify 空态行 `.v-data-table__empty-wrapper`；以及**整行只有一个单元格且该单元格带 `colspan`** 的占位/分组/合计行（`td[colspan]:only-child` 启发式）。
- 仍计入：正常多列数据行、单列数据行（无 `colspan`）、带 `rowspan` 的行、**多格数据行里某格带 `colspan`** 的合并数据行；嵌套表仍会把内表行计入（既有语义：`table tbody tr` 全局匹配）。
- 已知取舍：整行只有一个 `td[colspan]` 的**合法数据行**（合并单元格 /「合计」/ 分组行）会被当非数据行排除 → `minRows` 会少数/失败（偏保守的 false red）；这类表格改用 `custom` 断言。
- 不保证：未列出的组件把空态渲染成**多单元格** `tbody tr`（如 `<tr><td></td><td>暂无数据</td></tr>`）或带其它类名 → 仍可能被计入；未覆盖时用 `custom` 断言。
- 不排除：隐藏数据行、展开行（单格 colspan 的会被启发式排除，多格则计入）、虚拟滚动占位行；不改变 `minRows` 的自动等待语义（仍 `expect(...).nth(N-1).toBeVisible()`，默认 5s）。
- `rowCount` **不变**：仍是 `expect(page.getByRole('row')).toHaveCount(N)`，数所有 `row`（含表头/占位行）；与 `minRows` 的「数据行」是两套语义。
- `minRows` 的 lint 规则不变：`expected` 必须是 ≥1 的整数（`assert.expected`）。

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
| `assert.inputValueContains` | `inputValueContains` 给了 `anchorId`（只整页，不做 scope） |
| `assert.nth` | `asserts[].nth` 非 ≥1 整数，或断言类型不在 `visible/hidden/text/value` |
| `step.nth` | `steps[].nth` 非 ≥1 整数，或 action 不在 `fill/click/select/check/upload/hover` / 没有 `anchorId` |
| `case.timeoutMs` | `cases[].timeoutMs` 不是 1–3600000 的整数毫秒（bool/float/str/0/负/超界拒） |
| `case.preSteps` | `cases[].preSteps` 不是 step 对象数组（内部 step 沿用 `step.action`/`step.waitUntil`/`step.timeout`/`step.nth` 规则） |
| `case.storage` | `cases[].storage` 形状非法：仅允许 `localStorage`/`sessionStorage` 两字典与可选 `origin`，至少含一个 store 键；每项须 `{"env":"VAR"}`（禁字面值）；`origin` 经 `urlsplit` 校验/归一（拒 userinfo、校验端口、去默认端口、保 IPv6 方括号） |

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
| `custom` | `snippet`（JS 原样插入；需 `language:"js"` + `needsHumanReview:true`，失败报「第 N 步（custom）」） |

**`steps[].action:"custom"`（#186，Node-only）**：`language:"js"` + 非空 `snippet` + `needsHumanReview:true`（均在 step 上）；`gen` 把 snippet 原样放进该步，失败用 `用例 <id> 第 N 步（custom）失败：…` 报出，动作后的 101 / 失败 100 截图照常。lint 规则 `step.custom.language` / `step.custom.snippet` / `step.custom.needsHumanReview`。`custom` 加入 `ACTIONS`（9→10）。

**plan 变量（#186，Node-only）**：`steps[].value`（goto/fill/select/upload/press/waitForResponse）与 `text`/`value`/`contains`/`notContains` 断言的 `expected` 支持 `${env:NAME}`（`NAME` 符合 `^[A-Z_][A-Z0-9_]*$`）与 `${workspace}`（项目根，`AAT_WORKSPACE`，缺省 `process.cwd()`）。生成物只写 `process.env[...]` 取值表达式，**不写 env 值**；未定义 env 在运行期显式 throw「缺少 plan 变量环境变量」。其他字段/其他 `${...}`/未闭合 → lint `plan.variable` 违规，gen 也拒。旧 plan 无变量时输出逐字节不变。

**凭据 lint warning（#186）**：`plan lint` 的 `data.warnings`（不阻断、不改 plan_hash/lock）会警告 `steps[].value` 与 `snippet` 中疑似明文 `token=`/`password=`/`Authorization:`（不回显值，`${env:NAME}` 占位符不算）；负例 `tokenCount`/`passwordPolicy`/`account` 不误报。

`anchorId` 会先被渲染成表达式：有 `role` 用 `page.get_by_role(role, name=…)`，否则把 `locator` 文本转换成 `page.get_by_*` / `page.locator`（`js_locator_to_py`，转不了直接报错）。

`tags` 含 `@smoke` → 生成物打 `@pytest.mark.smoke`；`run --smoke` 传 `-m smoke`。

**`steps[].force`（additive，v0.10.x / #192；仅 click，两栈）**：boolean，默认 false。true 时 Node 生成 `<loc>.click({ force: true })`（有 timeout 时 `{ timeout: N, force: true }`）；pytest 生成 `<loc>.click(force=True)`（有 timeout 时 `timeout=N, force=True`）。`force` 跳过 Playwright 的全部 actionability，**可能点到被遮挡元素/误点**——仅作过渡动画、关闭中等场景的 opt-in 逃生口（先看 #187 的遮挡诊断）。lint 规则 `step.force`：非 bool 或 action 非 click → 违规（force 字段出现即只允许 click：click 上 `force:false` 等价缺省；其它动作即便 false 也拒，presence 惯例同 nth）。**不提供 `steps[].waitStable`**：Playwright 没有只跳过 stable 的 API；lint 的 `step.waitStable` 会直接拒绝并指引 `force`。无字段旧输出逐字节不变；`force` 进 `plan_hash`（改后需 `plan lock`）。

**`steps[].nth` / `asserts[].nth`（additive，v0.9.19 / #189；`schemaVersion` 仍 1）**：1-based 整数。`steps[].nth` 仅 `anchorId` 且 action ∈ `fill/click/select/check/upload/hover`；`asserts[].nth` 仅 `visible/hidden/text/value`（`count`/`rowCount` 是整组计数，不接受 nth）。渲染为该 anchor expression 的 `.nth(nth-1)`（Node `.nth(1).click({ timeout: 15000 })` / pytest `.nth(1).click(timeout=15000)`；在动作 options 之前）。不改 `anchor.id`/`anchorDigest`/lock 语义（facts 不重编号；#194 起 anchor 有 additive matchCount，见上）；`nth` 进 `plan_hash`，改后要 `plan lock`。无 `nth` 的 plan 两栈生成物逐字节不变。

**`cases[].timeoutMs`（additive，v0.9.19 / #189；Node-only）**：1–3600000 整数毫秒；Node 在该 test 的 `try {` 之前生成 `test.setTimeout(ms);`；优先级 `cases[].timeoutMs` > `run --timeout` > `runner.options.timeout` > Playwright 30s 默认（`steps[].timeout` 是动作级）。pytest 的 gen 直接报 `content.assert-unsupported`（不再 warning 后静默忽略；慢步骤用 `steps[].timeout`，或把 `runner.kind` 改成 `playwright-node`）；非法值绕过 lint → `content.assert-unsupported` 且不写生成物。超时的唯一校验/解析在 `aatpy/core/wait.py`（step / case / global 三层 + `env.node-timeout` 子进程硬限）。

**`cases[].preSteps` / `cases[].storage`（additive，#191；Node-only，`schemaVersion` 仍 1）**：深链上下文声明式入口，替代「先 goto 业务页再 goto 目标页」的两步绕法。`preSteps` 是 step 对象数组（复用 `ACTIONS`，无新动作；`waitUntil`/`timeout`/`nth` 与 `steps` 同规则；不插 shot，正常 steps 仍从 1 起；`preSteps[].anchorId` 纳入 `anchorDigest`/lock 绑定）。`storage` 形如 `{"origin":"http://127.0.0.1:4173","localStorage":{"transferData":{"env":"AAT_TRANSFER_DATA"}},"sessionStorage":{...}}`：`origin` 可省（取 `baseUrl` 的 scheme://host[:port]），与 `storage.origin` 共用 `normalize_origin`（`urlsplit` 拒 userinfo、校验端口、去默认端口、保 IPv6 方括号，与浏览器 `location.origin` 一致）；至少含一个 store 键；键必须是非空字符串，**值必须是 `{"env":"VAR"}` 环境变量引用**（变量名 `^[A-Za-z_][A-Za-z0-9_]*$`，禁止字面值，避免 secret 写入 plan/生成物/audit/日志）。Node 生成 `page.addInitScript`（按归一 origin 限定，在 `about:blank` 上跳过；Node 侧读取 `process.env[VAR]`，缺失即显式 `throw new Error('缺少环境变量 …')`，不吞失败）在页面脚本前写回两存储，随后渲染 `preSteps`，再渲染正常 `steps`。**trace 边界（M4）**：env 值会经 `addInitScript` 参数进入 Playwright trace 的 `params.source`，因此含 `storage` 的 plan 在 gen 强制 `trace: "off"`、`run` 强制 `--trace=off`（含显式 `--trace on`），不写 `trace.zip`；无 `storage` 的旧 plan 不受影响。pytest 栈按 `cases[].timeoutMs` 先例在 gen 报 `content.assert-unsupported`。两字段进 `plan_hash`，改后需 `aatpy plan lock`；无新字段的旧 plan 输出逐字节不变。

**`steps[].waitUntil` / `steps[].timeout`（additive，v0.9.18 / #184；`schemaVersion` 仍 1）**：`waitUntil` 仅 `action:"goto"`，值 `domcontentloaded|load|networkidle`（缺省 = 旧 `page.goto(value)`；渲染为 Node `{ waitUntil: "…" }` / pytest `wait_until="…"`）；`timeout` 是整数毫秒 1–600000（bool/float/字符串拒），仅 `goto/fill/click/select/check/upload/hover/waitForResponse` 可用（`press` 不支持）。lint rule 为 `step.waitUntil` / `step.timeout`（只在这两个键出现时新增，旧 plan lint 输出不变）；绕过 lint 到 gen → `content.assert-unsupported` 且不写生成物。`plan_hash` 仍对整份 plan JSON 取 hash（字段自然进 hash）。`verify` 对 `waitUntil:"networkidle"` / `wait_until="networkidle"` 两种 goto 写法豁免 `spec.forbidden`，其它位置仍禁。

### `.aat/plan.lock.json`

```json
{ "schemaVersion": 1, "hash": "sha256:3fa8da4d…", "cases": 1, "lockedAt": "2026-12-14T11:19:12+08:00",
  "anchorDigest": "sha256:…", "anchorCount": 2 }
```

`hash` = `sha256(plan 的 JS 等价 JSON 序列化)`（键序保持、无空格、数字按 JS 规则），与历史实现逐字一致；**`plan_hash` 语义不变**（只算 plan；同一 plan 新旧版 `hash` 逐字节相同），`cases`/`lockedAt`/`schemaVersion` 不变。

**`anchorDigest` / `anchorCount`（additive，v0.9.15 / #168，A）**：`plan lock` 在 plan 里**被引用的**锚点（`steps[].anchorId` + `preSteps[].anchorId` + `assert`（单对象或数组）里的 `anchorId`，**去重**）在当前 facts 里按 id 找到 `locator`，组成 `[{id, locator},…]` 后调 `anchor_digest`：`{id: locator}` 规范 JSON（`sort_keys=True, separators=(",",":"), ensure_ascii=False`）sha256（`sha256:` 前缀），与 `_meta.pages[].anchorDigest` / `facts.anchorDigest` 同一函数；`anchorCount` = 去重后的被引用锚点数（int，非 bool）。**何时写**：仅当 plan 引用了 ≥1 个锚点**且**每个被引用锚点在当前 facts 都能解析到非空字符串 `locator` → 两字段一起写；否则**两个都不写**（无锚点 plan；或 lock 时 facts 为空/缺锚点——与旧 lock 同形，不绑定）。keys 追加在 `lockedAt` 之后；`--json` 的 data 与 `plan lock` 写入文件的内容同步（无快照时输出与旧版逐字相同）。**重新 lock**：`plan lock` 不传 lock → 永不被 `anchor.stale` 卡死，直接按当前 facts 刷新摘要（`hash` 不变、`lockedAt` 刷新）；其它 lint 违规（含 `anchor.unknown`）仍照旧阻断。**assets 共存**：`_lock_from_plan`/`inspect_asset` 仍只校验 `schemaVersion/hash/cases/lockedAt`，不要求也不校验新字段；`_meta.lock` 仍 `{hash,lockedAt,cases}`、`_meta.planHash` 不变；新 lock 字节变化 → export 的 `assetDigest` 会变（内容变了，正确），同内容仍同 digest。

**旧 lock / 畸形字段**：旧 lock 无 `anchorDigest`/`anchorCount` → `plan lint` / `gen` 跳过 stale 检查（完全旧行为）；`anchorDigest` 非 `sha256:<64hex>` 或 `anchorCount` 非 int（含 bool）/缺失 → 跳过（不崩、不算 stale）；旧 facts 无 `collectedAt`/`anchorDigest` 照常按 `anchors` 现算检出 stale；`facts.anchorDigest` 存储值被改但 anchors 未动 → 不影响任何判定（不信任存储值）。

**`plan lint` 的锚点/plan 级规则**（`aatpy/core/plan.py`；追加在既有规则末尾）：

| rule | 触发 | 不报（跳过/优先级） |
|---|---|---|
| `anchor.unknown` | case 引用的 `anchorId` 不在当前 facts 的 anchor id 集合里（`known` 非空才判；按 case） | — |
| `anchor.stale` | lock 有合法 `anchorDigest`/`anchorCount`，且 `lock.hash == plan_hash(plan)`，且 plan 引用的每个锚点都能在当前 facts 解析到非空 `locator`，且当前 `{id: locator}` 摘要 **或** 去重数与 lock 不同（**plan 级，`caseId=null`**；消息带锁定/当前摘要短前缀与数量，不回显 locator；fixHint 提 `plan lock`） | 任一被引用锚点缺失（走 `anchor.unknown`，**unknown 优先**）；`lock.hash != plan_hash(plan)`（plan 改过 → `gen` 的 `content.plan-changed` 负责）；旧/畸形 lock 字段；facts 里 locator 不是非空字符串或 facts 非 list；无锚点引用；未引用锚点变化不报；旧 lock 不迁移（首次仍可能静默错位，直到下一次 `plan lock`） |

> `anchorDigest` 相等只说明「被引用锚点的 `{id: locator}` 没变」，**不**证明线上页面没变（页面可能改版而 locator 字符串仍相同 → 锚点腐化仍可能）；`anchor.stale` 是 plan 级摘要不一致，不能定位具体哪个锚点/哪页变了。

## gen（`.aat/gen.json`）

```json
{
  "schemaVersion": 1,
  "planHash": "sha256:…",
  "files": [
    { "path": "tests/test_采购订单.py", "sha256": "sha256:…" },
    { "path": "support/evidence.py", "sha256": "sha256:…" }
  ],
  "stale": [
    { "path": "tests/test_旧功能.py", "sha256": "sha256:…" }
  ]
}
```

`verify` 用它对账：文件不在 → `gen.missing`；sha256 不一致 → `gen.hand-edited`。

**0.10.1 / #215 2a（清理旧生成物 + planHash）**：`planHash` additive（`plan_hash(plan)`；旧清单没有它时 run 不比、不拒跑）。`stale` additive 只在有「上版清单里已不在本次 `files`、仍留在磁盘且被手改过（sha 不符）的 `tests/`/`support/` 文件」时出现（`{path, sha256(上版记录)}`）；`gen` 不会删这些手改文件，`verify` 对仍在磁盘上的 `stale` 报 `gen.hand-edited`，后续 `gen` 继续携带它们直到用户删除文件或改回旧生成内容。上版清单里不在本次 `files` 且未被手改的 `tests/`/`support/` 文件会被 `gen` 删除并列入 `data.removed`（`--dry-run` 不删，`data.wouldRemove` 预测）；`tests/`/`support/` 之外的路径永不删。`run` 开跑前也校验 `files[].path` 存在与 sha256 一致、`stale` 旧文件不在磁盘、`planHash` 与当前 plan 一致，失配 → `content.not-generated`（gen.json 缺失不报，保持旧行为）。

**run 前置新鲜度（0.10.1 / #215 2b）**：`.aat/plan.lock.json` 存在且 `lock.hash != plan_hash(plan)` → `content.plan-changed`（fix 重新 `aatpy plan lock` → `aatpy gen`）；`.aat/gen.json` 存在时按上一段校验，失配 → `content.not-generated`（fix `重跑 aatpy gen`）；两文件缺失时保持旧行为；存在 lock 或带 `planHash` 的 gen.json 但 `plan.json` 缺失/读不出来时也失败（分别 `content.plan-changed` / `content.not-generated`）。校验发生在写 `.aat/runs/<run-id>/` 与启动执行器之前，失败不写 results、不执行用例。

**ARIA 生成物（v0.9.17 / #180 R1，仅 `browser.aria` 启用时）**：Node 栈多 `support/aria.ts`（`generated:true`；`ARIA_SCRIPT = <aria_init_script(config) 原文>` + auto fixture `ariaPatch` 调 `page.addInitScript({ content: ARIA_SCRIPT })`，spec 改从 `../support/aria` 导入且不直接 import `../support/auth`/`../support/evidence`；aria.ts 以 `./auth`（有 `browser.authState`）或 `./evidence` 为 base 继承 test，`support/auth.ts` 仍生成且内容不变）；pytest 栈多 `support/aria.py`（`generated:true`；同一 `ARIA_SCRIPT` + autouse fixture `aat_aria_patch(page)` 调 `page.add_init_script(script=ARIA_SCRIPT)`），测试模块多 `from support.aria import aat_aria_patch  # noqa: F401`（保留 `from support.evidence import shot`）。`support/pages/<slug>.py`、`support/evidence.py`、`playwright.config.ts` 不变；`.aat/gen.json` 自然包含新文件（沿用既有机制）；默认关时不生成这些文件、不改 import、旧输出逐字节不变。两栈内嵌同一字符串。

**`content.anchor-stale`（v0.9.15 / #168，A）**：`gen` 在 `plan-changed` 检查之后、构建/写生成物之前调用 `anchor_stale(plan, facts, lock)`（与 `plan lint` 同一函数）：`lock.hash == plan_hash(plan)` 且被引用锚点摘要与 `lock.anchorDigest` 不一致 → `content.anchor-stale`（exit 1；不写任何生成物、不写 `.aat/gen.json`；`--dry-run` 同样；不自动重绑/不自动重 lock）。检查顺序：`check_gen_asset_meta` → `facts-missing` → `assert_lock_matches`（`content.plan-changed`）→ `anchor-stale` → 构建/写盘。旧 lock 无锚点字段、`anchor.unknown`（仅 lint）等边界同 `plan lint` 的 `anchor.stale`。

**`sources-stale` warning（v0.9.15 / #168，C2，非阻断）**：`gen` 在阻塞检查之后比较当前 `.aat/sources/index.json inputs[]` 与 `.aat/assets-meta.json` 的 `sources`（`{path: sha256}`；改 sha / 增删项均算）：不一致 → stderr `warning: 资产/plan 可能过期：源 Excel 已变更（…）：<paths>；请重新导出资产 …`；`data.warnings` additive `[{"code":"sources-stale","paths":[升序],"message":"资产/plan 可能过期：源 Excel 已变更（…），请重新导出资产"}]`（**仅非空时出现**）；render 末尾 `警告：{message}（{paths}）`；exit 0、照常生成、`--dry-run` 同样；无 `.aat/assets-meta.json`（fresh 会话）不比较；meta 无 sources/index 缺或坏 → 静默 `[]`；**不读磁盘上的 Excel 文件**（换机器/资产导入不误报）；既有资产/plan 错误先抛。`assets verify` **不**做这个比较（E 边界）。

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
- **`hints`（additive，v0.9.19 / #189；仅命中）**：本轮 `status=="failed"` 的 case 的 error 文本命中 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` 或 `Tearing down .*exceeded` 时，`results.json` 顶层加 `hints:[{code:"safe-delete-fix",cases:[命中的 case id],message:"疑似 safe-delete 清理假红（命中 CASE-05、CASE-09）。修法：… runner.options … tracing … off … workers … 1 … aatpy gen … aatpy run …"}]`（message 是固定模板 + 实际命中 case id（与 cases 同一列表），无页面值/secrets；只收集真正命中的 case）；`run --json` data 同 key、render 在「下一步」后追加 `提示：<message>`。无命中不加该键（旧 results/旧 data/render 逐字节不变，不迁移旧 results）；不改 exitCode/错误码、`_scrub_run_doc` 不改。
- `flaky` 恒为 0（没有重试机制）；`retries` 恒为 0
- 失败用例额外带 `error: { message, stackFirstLine, signature }`；`signature` 是数字归一化后的错误指纹，用于"同一处反复挂"的聚类。**additive（v0.9.18 / #184）**：去 ANSI 后的文本里有 `Call log:` 行时，再写 `detail`（完整 error 文本 `\r\n→\n`、strip、≤2000 字）与 `callLog`（从 `Call log:` 下一行起到空行/下一个 `# ` 小节；每行 rstrip 保留缩进；≤30 行且 `\n`.join ≤1500 字，超了从尾部截断）；**没有 `Call log:` 不加这两个键（旧 3 键形状逐字节不变）**；`run` 写盘前 `detail` 与 `callLog` 逐项 `scrub_text`；`triage` 有 `detail` 时用 detail 分类、否则仍 `message + " " + stackFirstLine`，`errorSignature` 仍是 `signature`。**pytest 与 Node 执行器同形**：`message`/`stackFirstLine` 取首行，Node 的 `error.message` 先去掉 ANSI 颜色码再落盘；`triage` 也兼容旧 Node 结果把 `cases[].error` 写成裸字符串（按首行归一）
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
│   └── index.jsonl              每行 {schemaVersion,caseId,step,label,file,ts,url,title,textLength,visibleElements,blank[,warnings]}
├── events/<CASE>.jsonl          每行 {schemaVersion,t,kind,…}
└── test-results/<用例>/trace.zip
```

`shots` 由生成物里的 `shot(page, caseId, step, label)` 写。**保留步号 99 / 100 / 101**（普通步骤是 `1..N`，不要把普通 steps 排到这些编号）：

| step | 时机 | label | 何时拍 |
|---|---|---|---|
| `1..N` | 每步动作后 | `完成：<action> <anchorId\|value>` | 既有（不变） |
| `99` | 断言前 | `断言前：<type+type…>` | 全部断言之前，只发一次（不变） |
| `101` | **断言后**（v0.9.16 / #176） | **`断言后：全部断言通过`** | **全部断言通过之后**，`try` 块末尾；只在成功路径；通过用例的最后一张截图 |
| `100` | 失败 | `失败` | 动作/断言抛错 → 异常分支补拍再 re-raise（v0.9.9 起，不变） |

- 通过用例：`99 → 断言… → 101`（有 101、无 100）；断言失败：`99 → 断言抛错 → 100`（无 101）；动作就抛错（还没到 99）：只有 `100`（无 99、无 101）；`custom` 片段也算断言，101 在其之后。
- **截图元信息 / 空白识别（additive，v0.9.18 / #184；`EVIDENCE_VERSION` 1 → 2）**：shot() 在 waitPageReady 之后、screenshot 之前 evaluate 取 `url`（`location.href`，去 userinfo、query/fragment 里敏感参数值 → `***`，≤500）、`title`（≤200）、`textLength`（`document.body.innerText.trim().length`）、`visibleElements`（body 下宽高>0 且 visibility/display/opacity 可见的元素数，cap 9999）；index 行追加 `url,title,textLength,visibleElements,blank`（`blank` 布尔恒有），**仅 `blank:true`** 时加 `warnings:["shot-blank"]`；`blank = (textLength === 0 && visibleElements === 0)`（保守 0/0）；evaluate 抛错 → `url:"",title:"",textLength:null,visibleElements:null,blank:false`。`run` 的 `cases[].shotIndex[]` 透传这些键（有才带；旧 index 行照旧），写盘前 `_scrub_run_doc` 洗 `shotIndex[].url`/`title`；`report` 的 Markdown 证据行在 `blank:true` 时行尾加 ` · 疑似空白（可能未渲染/登录态过期）`（不改 `report --check`、不改 HTML/xlsx）。旧 results/旧 index 无新键照常读，不迁移。
- `shot()` 模板自身吞异常（证据是记录不是断言）：截图失败不影响判定，可能缺 101，`report --check` 不因此拦。
- **顺序看 `shotIndex` / `index.jsonl`（追加序 = 执行序：99 → 101 或 99 → 100），不要按文件名字典序**——`CASE-01-101-*.png` 按字典序排在 `CASE-01-99-*.png` 前面。
- 文件名沿用 `<CASE>-<step>-<seq>.png`：`101` 是 3 位，`seq` 接在 99 之后（如 `CASE-01-99-002.png` → `CASE-01-101-003.png`）。
- **旧 run / 旧生成物不追溯、不补 101**：≤0.9.15 的 run 只有 99（或 100），报告照常渲染、`report --check` 格式规则不变（不要求通过用例必须有 101）；旧会话重跑 `aatpy gen` 即得带 101 的生成物（不用改 plan、不用重新 `plan lock`）。

`events` 由 `support/evidence.py` 的 `_Collector` 写：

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
- **v0.9.18 / #184**：`do fill` 的 data（只 stdout/`--json`，**不落 explore/audit**）additive `actual`（≤200）、`valueMatched`（bool），不一致加 `warnings:["fill-mismatch"]` + stderr warning（不回显值）；explore 的 fill 的 value 照旧打码、不落 actual。`do snapshot` 的 `snapshot.json` 每节点 additive `value/placeholder/id/name/href/role/disabled`（截断；`href` 写盘前过 `redact_url`，相对路径不变）；`do dialog` data 固定含 `action,mode,all,handled,dismissed,accepted,truncated` + 会话字段，explore 记 `{kind:"dialog",mode,handled,all,truncated}`；被弹窗挡的失败动作 audit/explore `error` 行可带 `dialogType`/`dialogMessage`（从被挡错误解析，≤300；拿不到不写）。`--selector` 的 click/fill explore 用 `selector` 字段（不放 `text`）并带 `nth`（如有）；data 增 `selector`/`nth`。
- `fill` 的值在 `command.start.argv`、`browser.action.error`、explore `error`、stderr 里打码（R2；CLI 报错回显 `run-code` JS 时先清洗）；`--json`（stdout data）成功时含回读 `actual`（≤200）与 `valueMatched`，不落 audit/explore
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
{"schemaVersion": 1, "savedAt": "2026-12-14T20:30:00+08:00", "expiresAt": "2026-12-14T22:30:00Z",
 "runId": "20261214-203000-abcd", "browserSessionId": "bs-0123456789ab",
 "browserSession": "login", "save": "auth-state.json", "mode": "login", "url": "http://site/#/home"}
```

**`expiresAt`（additive，v0.9.18 / #184）**：成功保存后从 save 文件 cookies/localStorage/sessionStorage 的 JWT `exp` 取最早值 → 顶层 `expiresAt`（ISO UTC，紧跟 `savedAt`）；无 exp 时不写（state.json 逐字节同旧）；**不写 token/摘要/来源键**。`run`（读 `browser.authState`）、`recon`、`do`（读本文件 `expiresAt`）会在启动前对过期/24h 内临期打 stderr warning（`auth-state-expired`/`auth-state-expiring` 文案；无 JWT/无 exp/坏数据静默；不改 exit code/results）。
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

**v0.9.18 / #184**：`triage_run(..., tracing=…)` 在 `tracing=="off"` 且存在 `ruleHits ∩ TIMEOUT_RULE_IDS`（`timeout-no-network`/`test-timeout`/`test-timeout-env`/`locator-timeout`/`teardown-timeout`）时，additive 顶层 `traceHint{code:"trace-off",cases:[…],message:…}`（message 含 `run --trace retain-on-failure`）；其它情况无该键。规则新增 `test-timeout`（A 0.4）、`test-timeout-env`（C 0.3）、`locator-timeout`（A 0.8）。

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

一行一个事件，结构与事件词表见 [`docs/archive/04-AUDIT-LOG.md`](archive/04-AUDIT-LOG.md)。

## 版本与迁移（实际行为）

- 读不出来不静默跳过：`.aat/config.json` 坏 → `content.config-bad`；`.aat/facts/*.json` 有坏文件 → `content.facts-bad`；`.aat/gen.json` 缺失/坏 → `content.not-generated`
- 加字段：不升版本（读取方忽略未知字段）；本次新增的 `unmappedValues` / `unmappedSamples` / facts 关联字段 / `results.json.setup` / explore 关联字段都是 additive
- 改字段语义：升 `schemaVersion`；**当前只有 `plan` 会检查版本**（过新 → exit 3）
- **键名修正（`fingerprint.node` → `fingerprint.python`）**：值语义不变（都是 Python 版本），读取端兼容旧 `node`；**不升 `schemaVersion`**（`results.json` / `plan` 仍为 1）、不双写、不迁移旧 run；外部消费者优先 `python`、缺省回退旧 `node`（仅当未来改值语义/结构时才评估升版）
- **没有 `migrate` 命令**，也没有证据格式迁移逻辑：升级工具后重跑 `aatpy gen` 刷新 `support/evidence.py` 即可

> 最后核对：v0.10.2 · 2026-12-26 · 对应 aatpy 22 命令 / 1132 测试

## 覆盖类别（`category`）与 `notCovered`

`category` 必须取自词表：`render` `search` `paging` `boundary` `validation` `permission` `flow`。
每个类别要么有用例、要么写进 `notCovered`。

`notCovered[].what` **写中文也认**（`搜索` / `查询` 匹配 `search`，`分页` 匹配 `paging`，以此类推），
不要求先查英文词表；`plan lint` 的错误提示会列出可选类别。

**探查型 / 单条 plan 也要写齐占位（0.10.1 / #215 P1）**：`coverage.category` 没有“探查型豁免”，
也不放松门禁。词表实际是 7 类（`render` `search` `paging` `boundary` `validation` `permission` `flow`）；
单条 `render` 用例时剩下 6 类也要逐条写进 `notCovered`，`what` 用英文类别或中文同义词都认，
`reason` 写「探查」/「本轮不做」：

```json
"notCovered": [
  { "what": "search", "reason": "探查" },
  { "what": "paging", "reason": "探查" },
  { "what": "boundary", "reason": "探查" },
  { "what": "validation", "reason": "探查" },
  { "what": "permission", "reason": "探查" },
  { "what": "flow", "reason": "探查" }
]
```

没有 `render` 用例就连 `render` 一起写。这只是文档建议，不改 lint 规则；
`plan lint` 的 `coverage.category` fix 也会提示“探查型/单条 plan 也要写齐”。

> 最后核对：v0.10.2 · 2026-12-26 · 对应 aatpy 22 命令 / 1132 测试
