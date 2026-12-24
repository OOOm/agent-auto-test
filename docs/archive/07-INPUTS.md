# 07 · 输入源：SVN 里的 Excel 用例与 Word 手册

## 为什么要有这一层

真实的自动化测试不是从空白开始的。公司 SVN 里已经躺着两类资产：

- **测试用例表（Excel）**：别人手工写的用例，有编号、前置、步骤、预期、优先级
- **操作手册（Word）**：菜单路径、字段说明、校验文案、权限矩阵

这两样是**事实**，比模型凭页面猜出来的更可靠。`aatpy ingest` 把它们转成结构化输入，`plan` 阶段只在"已有用例 + 手册事实"之上做取舍，而不是从零发明。

一句话：**先继承，再增量。**

## SVN 怎么接

**只读本地工作副本，不做 SVN 客户端。**

```bash
# 由人来做（约 5 秒），命令不碰凭据
cd <svn 工作副本> && svn update

# 然后跑
python3 -m aatpy ingest --source <工作副本下的用例/手册目录> --probe
```

理由：

- `svn` 命令行不支持非交互式密码，写 `--password` 会让明文凭据进命令行历史——凭据不该出现在 argv 里（见 [`docs/archive/04-AUDIT-LOG.md`](04-AUDIT-LOG.md)）
- 公司机器上 svn 可能只在 TortoiseSVN 里，没有 CLI
- 更新是人的动作，解析是命令的动作，边界清楚

`ingest` 在 `.aat/sources/index.json` 里记**每个输入文件的 path / bytes / sha256 / mtime**，可复核"跑的是哪一版"；命令不读也不存任何凭据。

## 输入约定

| 项 | 规则 |
|---|---|
| 文件类型 | `.xlsx`、`.docx`（OOXML）。`.xls`/`.doc` 是 97-2003 二进制格式，**不解析**：记入 `skipped`，人读输出提示"另存为 .xlsx/.docx"，退出码 0；整轮一条用例都没解析出来 → `content.no-cases`（exit 1） |
| `--source` | 目录，或直接给单个 `.xlsx`/`.docx` 文件；**单文件模式只处理该文件**，不扫兄弟文件（`--probe` 与 `ingest` 都一样；这是唯一单文件入口，不提供 `--file`，传了报 `usage.unknown-flag`） |
| 目录 | 递归扫描，跳过 `.svn`、`.git`、`node_modules`、`.aat`、`__pycache__`、`.idea`；跳过 Office 锁文件 `~$*` |
| 分类 | `.xlsx` → 用例源；`.docx` → 手册源；同目录混放没问题 |
| 文件顺序 | 按路径稳定排序：先比小写、再比原串（`B.xlsx` 不会排在 `a.xlsx` 前面） |
| 编码 | OOXML 内部统一 UTF-8，中文路径与文件名直接支持 |
| 加密文档 | 报 `parse.failed`，不猜密码 |

## Excel 解析规则

| 规则 | 说明 |
|---|---|
| sheet = 模块 | **一个 sheet 一个模块**，模块名默认取 sheet 名；行内"所属模块"列优先 |
| 表头探测 | 在前 12 行里找命中列名最多的那一行当表头（真实表里上面常有标题行、编制人行）；**表头单元格必须是短词**（原样 >40 字或归一后 >30 字不算表头，v0.9.11）——否则「通过标准 \| 点击菜单进入页面…」这种数据行会被当表头 |
| 列名同义词 | 见下表；命中 ≥ 2 列**且含 `id` 或 `title` 类列**才算用例表，否则判为非用例 sheet 并跳过（如「说明」「说明与复用」页）。不放心可以 `ingest --sheet <名>` 指定只处理哪张表（可逗号分隔多个；也可 `--probe --sheet`） |
| 合并单元格 | 先按区域把左上角的值填满整块，再逐行取值——否则"所属模块"跨两行时第二行会空 |
| 日期 | 依 `styles.xml` 的日期格式号识别，Excel 序列号转 `YYYY-MM-DD`（不做时区换算） |
| 步骤拆分 | 先按换行；单行时按 `1.` `1、` `1)` `①` 拆；拆完去掉编号前缀 |
| 优先级 | `P0–P3` 直取；`高/中/低`、`紧急/严重`、`0/1/2/3` 归一成 `P0–P3`；不认识的原样保留 |
| 空行 | 编号/标题/步骤/预期全空的整行跳过；部分缺失的**保留**并记 `row.incomplete` |
| 未识别列 | 列名没匹配到任何字段（如「二级菜单（功能名）」）→ 列名进 `unmatched`/`unmapped`，**每行非空值保真进 `cases[].unmappedValues`**（键=原表头，值=去空白后的原始文本）；空单元格不出现；没有未识别列时不写该键 |

列名同义词（`aatpy/ingest/columns.py` 的 `FIELD_SYNONYMS`，可在配置里追加）：

| 字段 | 认得的写法 |
|---|---|
| `id` | 用例编号、编号、用例id、caseid、case id、序号、用例序号、用例号、tc编号 |
| `title` | 用例标题、标题、用例名称、测试点、功能点、用例描述、标题描述、场景、title |
| `module` | 所属模块、模块、功能模块、子模块、菜单位置、菜单、业务模块 |
| `precondition` | 前置条件、预置条件、前提条件、前置、准备工作、precondition |
| `steps` | 操作步骤、测试步骤、步骤、执行步骤、测试过程、操作、step、steps |
| `expected` | 预期结果、期望结果、预期、结果、测试结果、expected、**通过标准、验收标准、通过条件**（v0.9.10：Excel 常把「预期URL(hash)」和「通过标准」分两列——「通过标准」现在能抢回 expected） |
| `priority` | 优先级、重要级别、级别、优先、priority、严重程度 |
| `type` | 用例类型、类型、测试类型、用例类别、category |
| `date` / `author` | 更新日期、修改日期、日期、更新时间 / 编制人、作者、编写人、owner、designer、责任人 |

匹配优先级：先精确（100）、再前缀（60）、最后包含（40）；同分取更长的同义词。一列只能映射到一个字段，同一字段被多列命中时保留分数高的（同分先到先得——所以「预期结果」在「通过标准」前面时仍保留「预期结果」）。

## Word 解析规则

| 结构 | 提取方式 | 给后面用来干什么 |
|---|---|---|
| 标题层级 | `pStyle` → `styles.xml` 的样式名/级别（认 `Heading N`、`标题 N`、`Title`，也认 `outlineLvl`） | 章节树与路径（`采购订单操作手册 › 一、订单列表 › 1.1 查询订单`） |
| 步骤 | 三种来源都认：段落自带 `numPr`（`source=list`）、样式挂 `numPr`（`source=style`）、字面 `1.` 编号（`source=literal`） | `plan.steps[]` 的前置/操作来源 |
| 表格 | 第一行作表头，其余为数据行 | 字段说明表 → 填什么/哪些必填；权限表 → 权限矩阵用例 |
| 图片 | `a:blip` 的 `r:embed` → `word/media/*`，记路径与字节数（不解析内容） | 提示"有 N 张截图，人工对照"；不做 OCR |
| 文案 | 段落/步骤/表格里 `「」` `“”` `""` 包住的短语（≤40 字） | **断言期望值候选**，如「订单号不能为空」「金额格式不正确」 |

`steps[].source` 只有三个值：`paragraph` / `list` / `literal`。

## 输出

```
.aat/sources/
├── cases.json     用例池（每行一条，带 sourceFile/sourceSheet/rowId/key）
├── manual.json    手册（章节树 + 步骤 + 表格 + 图片 + 引号文案）
└── index.json     输入清单（path/bytes/sha256/mtime）+ 全部 warnings + skipped
```

结构与字段级说明见 [`docs/03-DATA-MODEL.md`](../03-DATA-MODEL.md) 的 sources 一节。三份产物都带 `schemaVersion` 与 `generatedAt`（UTC，毫秒 + `Z`）。

`key = "<sheet>#<row>"` 与 `rowId` 是**回溯用的锚**：报告里说"CASE-07 来自订单列表第 8 行"，人能在 Excel 里一眼找到。

## 用法：先 probe，再 ingest

```bash
python3 -m aatpy ingest --source test/fixtures/svn-repo --probe   # 只探测，不落盘
python3 -m aatpy ingest --source test/fixtures/svn-repo           # 真正落盘
```

`--probe` 不是可选项而是流程要求：**列名认错时后面所有用例都会错位**，所以先让它把"认到了什么"摊开给人确认。真实输出：

```
扫描目录：test/fixtures/svn-repo

■ test/fixtures/svn-repo/cases/采购订单-测试用例.xlsx  (8.9 KB, sha256 13085c8e…)
  sheet 共 4 个，识别为用例表 3 个
  · 订单列表：表头在第 3 行，5 条用例；认到的列：id, title, module, precondition, steps, expected, priority, type, date
  · 新建订单：表头在第 1 行，3 条用例；认到的列：id, title, module, precondition, steps, expected, priority, type, date
  · 审批流：表头在第 1 行，2 条用例；认到的列：id, title, module, precondition, steps, expected, priority, type, date
  · 说明：未识别表头，跳过

■ test/fixtures/svn-repo/manual/采购订单-操作手册.docx  (37.2 KB, sha256 2e8a5177…)
  标题：采购订单操作手册
  章节：8 个，步骤：6，表格：2，图片：1
  可能的文案（断言期望值候选）：采购管理 → 订单列表 / 查询 / 新建订单 / 保存 / 订单号不能为空 / 金额格式不正确
```

落盘后人读输出：

```
已落盘：.aat/sources
  用例 10 条 / sheet 4 个 / 文件 1 个
  手册 1 份
  警告 1 条（见 index.json）
```

未识别列不影响其它列：`--probe` 的每个 sheet 会给出 `unmappedSamples`（每个未识别列最多 3 个非空值样本，便于确认这列是什么），`ingest` 把它们保真进 `cases[].unmappedValues`。确实需要映射时在 `.aat/config.json` 里追加同义词，不动代码：

```json
{ "sources": { "columns": { "expected": ["实际结果"], "steps": ["复现步骤"] } } }
```

## 单文件：只导/只探一份表

目录里混着旧用例时，把 `--source` 指到单个文件即可只处理它：

```bash
python3 -m aatpy ingest --source svn/cases/采购订单-测试用例.xlsx --probe   # 只列这个文件
python3 -m aatpy ingest --source svn/cases/采购订单-测试用例.xlsx           # 只解析这个文件（inputs 仅 1 项）
```

不新增 `--file`：`--source <单个文件>` 已经是既有单文件入口（`discover()` 直接支持），再加别名只会制造第二个入口。

## 未识别列值与业务数据提示

- `cases[].unmappedValues` 会把「通过标准」「二级菜单（功能名）」等列的值写进 `.aat/sources/cases.json`；这是**业务数据**，`.aat/` 不进版本库、不外发；凭据仍不得进入（不要把密码/令牌贴进用例表）
- `probe` 的 `unmappedSamples` 只给最多 3 个样本，用于确认列含义，不替代 `ingest` 的完整值

## 已知限制

- **`.xls` / `.doc` 不支持**（二进制格式）。碰到就记 `skipped` 并提示另存——不要指望模型"试着解析"。它们不算错误：整轮仍有可解析文件就 exit 0，只有一条用例都没解析出来才 `content.no-cases`（exit 1，带三步 fix）
- **Word 自动编号只按出现顺序推序号**，不解析 `numbering.xml` 的 `startOverride`。多个列表共用一个 `numId` 且重置过编号时，序号会连续而不归 1。步骤文字完整，只是序号可能不对
- **公式单元格取缓存值**，不重算。公式没算过的空值会读成空
- **隐藏 sheet 也会读**（可能含草稿用例）。在 probe 结果里看到后，把 `--source` 指到子目录
- **不做语义去重**：两个 sheet 写同一条用例会被算成两条。去重是 `plan` 阶段的决策，不是解析阶段的判断
- **不做 OCR**：手册里的截图只计数，不识别

## 与后续阶段的衔接

```
Excel 用例池 ─┐
              ├─→ aatpy ingest ─→ cases.json / manual.json ─→ plan（模型取舍）→ 后续阶段
Word 手册 ────┘
```

模型在 `plan` 阶段只做三件事，且都要落 `decide`：

1. **取舍**：哪些已有用例值得自动化（可执行、稳定、值钱的），哪些明确不自动化并写进 `notCovered`
2. **补位**：手册里有、用例表里没有的规则（权限矩阵、校验文案、状态流转）
3. **绑定**：把步骤/预期绑到 `facts` 的 `anchor.id` 上——**这一步才需要人看页面**，前两步不需要
   （`plan draft` 只做机械映射，`plan fill` 负责能自动匹配的部分，剩下的进 `.aat/questions/questions.json` 等人回答）

解析产物是"证据"，不是"答案"。模型可以引用、可以标"这条用例步骤不完整"，但不许改 `cases.json`——它带 sha256，改了就是另一个输入版本。

> 最后核对：v0.9.19 · 2026-12-23 · 对应 aatpy 22 命令 / 1126 测试


## 冒烟用例怎么写（Excel 话术）

写给**用例作者**：同一个业务点，写法不同，AI 能不能直接跑差很多。建议照下面几条写：

| 项 | 写法 | 反例 |
|---|---|---|
| 步骤 | 一步一个动作，带看得见的目标：「1) 点一级菜单「派工管理」；2) 点二级菜单「派工人员查询」；3) 点「查询」按钮」 | 「1) 查询一下」 |
| 预期 | 写**可观察**的判据：页面出现「派工人员」标题与「查询」按钮；不出现「系统异常」「操作失败」「服务异常」「页面不存在」 | 「页面正常」「显示正确」 |
| 空态 | 明说「列表为空（「暂无数据」）不算失败；本轮不验证数据行数」——写进 `notCovered` 或 `rationale` | 把「暂无数据」当失败 |
| 路径 | 一级菜单 / 二级菜单分开写（`一级：派工管理 → 二级：派工人员查询`），别只写「进入 XX 页面」 | 「打开派工人员查询」 |
| 边界 | 只写这轮范围内的；不测的放 `notCovered`，别用「可选」「酌情」 | 「如有需要可看看导出」 |

照抄示例（改业务名即可）：

| 编号 | 标题 | 步骤 | 预期 |
|---|---|---|---|
| CASE-01 | 派工人员查询 | 1) 点一级菜单「派工管理」；2) 点二级菜单「派工人员查询」；3) 点「查询」按钮 | 页面出现「派工人员」标题与「查询」按钮；不出现「系统异常」「操作失败」「服务异常」「页面不存在」 |

写完之后：`aatpy plan draft` 会把 Excel 的「步骤 / 预期」填进 plan；空态、豁免、不做项写进 `notCovered` / `rationale`。 `plan draft` 仍是 `draft:true`（要人确认）；从 expected 抽出的 `url`/`contains`/`notContains`/`minRows` 属**无锚点断言**，若整案全部步骤/断言都无锚点，可 0 次 `recon` 直接 `plan lint→lock→gen→run`；含 `visible`/`text`/`click`/`fill` 等锚点动作/断言仍需先 `recon`（见 [`docs/09-USAGE.md`](../09-USAGE.md) 探索加速）。
资产复用与运行对比见 [`docs/09-USAGE.md`](../09-USAGE.md)（`assets export/import/verify`、`session new --from-assets`、`report --compare`）；`sources/index.json inputs[].sha256` 会在资产导出时绑定到 `_meta.sources`（源 Excel/Word 二进制不入包）；v0.9.15 / #168 起有**非阻断**的 sha 过期提示：`ingest` 对比旧 `index` 与当前磁盘源文件（`Excel 已变更，请重新 ingest` + JSON `staleInputs`，本次 ingest 会刷新），`gen` 对比当前 `index` 与 `.aat/assets-meta.json` 的 `sources`（`sources-stale` 警告，提示重新导出资产）；`assets verify` 只做自洽校验、不读取源 Excel、不判过期（`freshness:"not-checked"`）。`inputs[].path` 允许相对 `..`（如工作区根源的 `../../x.xlsx`；拒绝对路径/UNC），导出/verify/import 同一规则（v0.9.14）。

`plan lint` 要求 7 个覆盖类别（`render` `search` `paging` `boundary` `validation` `permission` `flow`）要么有用例、要么写进 `notCovered`——写中文也认（`搜索`→`search`、`分页`→`paging`）。
