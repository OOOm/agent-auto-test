# 15 · ADR-0.10：Target / Query·Op / Wait 统一核心模型

> 状态：**Accepted**（Owner 2026-12-23「开始 s1」；issue #199 / 架构师评审 `.analysis/architecture-review-20261223/ARCHITECT-REPORT.md`）
> 适用范围：0.10.0 阶段 1（第一刀）。**冻结令仍在**：不新增用户可见 surface（命令 / flag / 动作 / 断言类型 / 事件 / 错误码）。
> 目标：把「封闭枚举的 DSL」收敛为三个可组合概念 + 一个解析器；让 `do` 与 `plan` 共用同一套定位语义；旧 plan / config / 生成物逐字节兼容。

## 1. 背景（为什么做）

0.9.x 的 `plan.json` 是「9 个动作 × 12 个断言」的固定枚举：每遇到一种页面事实就加一个类型/字段，要同时改 lint → 两套生成器 → verify → triage → docs → drift → 计数 → 测试。实证：

- 第二轮 VEHCLAIM-8591 最终 plan：**13/13 断言全是 `custom`**（8,389 字）——声明层没有承接真实用例。
- `inputValueContains` 一个类型出现 **28 个文件 / 70 处**；`nth` / `timeoutMs` 各走一遍全套管线。
- `do`（`_click_js` / `_fill_js`）与 plan 的 anchor 渲染是两套；`gen.py` 还用**正则从 JS locator 字符串反解**成 Python locator（`gen.py:147-184`）。所以「do 有 `--nth`」不会自动让 plan 也有。
- 超时 6 个入口、2 种单位、5 个只对 Node；safe-delete / 默认值 / 文档计数反复返工。
- 019–021 连续三次 Mission 的 5 次 REVISE **全部是文档/文案**，0 次代码逻辑阻断。

**不是领域不难，而是语义的实现散落多处。** 本 ADR 只解决「语义模型 + 单解析器」，不解决 docs 归并（另列）与真机验证（另列）。

## 2. 决策（Decision）

统一成一个内部模型：

```
Action(name, target?, value?, wait?)
   └─ Target   = selector(matcher, scope?, nth?)
   └─ Check    = Query(field, op, expected)  （断言 = Check）
   └─ WaitPolicy = { stepMs?, caseMs?, globalMs? }  → 解析成一个有效值
```

### 2.1 Target（定位一个元素）

| 属性 | 含义 |
|---|---|
| `matcher` | `anchor`（来自 facts 的 id）/ `role` + `name` + `exact` / `label` / `placeholder` / `testid` / `css` / `text`（do 的文字入口）——**现有 facts 的字段与 locator 字符串是输入，不再让生成器各自解析** |
| `nth` | 1-based；缺省 = 第 1 个匹配（与 0.9.19 `steps[].nth` / `do --nth` 同一语义） |
| `scope` | 可选：限定在某个 Target 内查找（现在还没有 plan 字段；**模型保留，不落表面**） |
| `matchPolicy` | `exact`（默认，沿用 anchor 的 exact 规则）/ `normalizeSpace`（空白归一）/ `substring`（模型保留；本轮不启用新行为） |

**编译唯一入口**（拟定 `aatpy/core/targets.py`）：

```python
@dataclass(frozen=True)
class Target: ...
def target_from_anchor(anchor: dict, nth: int | None = None) -> Target
def target_from_step(step: dict, anchors: dict) -> Target
def render_node(t: Target) -> str      # TS 表达式（page.getByRole(...).nth(1)）
def render_python(t: Target) -> str    # pytest 表达式（page.get_by_role(...).nth(1)）
def render_do_selector(t: Target) -> str   # do 用的 JS / 选择器
```

- Node / Python / do 的**三个 renderer 从同一个 Target 生成**；`gen.py` / `gen_node.py` / `do.py` 不再各自拼 locator。
- `anchor.id` / `anchorDigest` / lock **算法与取值都不变**（facts 只是输入；不重新编号）。
- `steps[].nth` / `asserts[].nth` 是 Target 的 `nth`。1-based 不变；不新增字段。
- 允许的 action/assert 不变：action = `fill|click|select|check|upload|hover`（带锚点）；assert = `visible|hidden|text|value` 可带 nth，`count|rowCount` 明确不带 nth（整组计数语义）；其它断言走 `Query`（见 2.2）。

### 2.2 Query + Op（断言 = Query 求值）

| 现有断言 | Query.field | Query.op | 说明（等价） |
|---|---|---|---|
| `visible` / `hidden` | `state` | `is_visible` / `is_hidden` | 需要 Target；`nth` 可修饰 |
| `text` | `text` | `equals` | 元素文字；需要 Target |
| `value` | `value` | `equals` | input.value；需要 Target |
| `count` / `rowCount` | `count` / `rowCount` | `equals` | 整组计数，不带 nth |
| `minRows` | `rowCount` | `at_least` | 现有 `MIN_ROWS_SELECTOR` 语义保留 |
| `url` | `url` | `matches` | page.url() 匹配 |
| `contains` / `notContains` | `bodyText` | `contains` / `not_contains` | `locator('body')` 文本；旧语义不变（不看 input.value） |
| `inputValueContains` | `inputValue` | `contains` | 整页 input/textarea/select 的 DOM `.value`；fixed 5s 等待 |
| `custom` | — | — | 逃生口，保持原样（语言 / needsHumanReview / 源码不变） |

- 断言 = `Check(query, op, expected)`；**不再每加一个字段/操作就加一个 assert 类型**（例：`inputValue` + `equals` 就是 `valueEquals`，`inputValue` + `contains` 就是 `inputValueContains`）。
- 生成器仍按旧 `assert.type` 输出完全相同的代码（**兼容层**：旧 type → Check 的映射表）。
- 等待：`Check` 自带 `waitMs`，由 WaitPolicy 解析（见 2.3），Node / pytest 用同一个值。
- `Query` 的取值函数（Node：`evaluateAll`/`evaluate`；pytest：`evaluate_all`/`evaluate`）**集中**到 `aatpy/core/queries.py`（拟定；与 targets 同层）；`verify.EXPECT_RE` 不再按字符串猜。

### 2.3 WaitPolicy（唯一优先级）

把现有 6 个入口收敛为**三层 + 1 个外部硬限**：

| 层 | 来源（现有字段） | 单位对外 | 约束 |
|---|---|---|---|
| **step** | `steps[].timeout`（动作级） | 毫秒 | 1–600000，仅现有 8 个 action |
| **case** | `cases[].timeoutMs`（Node-only） | 毫秒 | 1–3600000 |
| **global** | `runner.options.timeout`、`run --timeout`、Playwright 默认 30s | 秒（`run --timeout` / options） | 0 < ≤86400；缺省 30s |
| 外部硬限 | `env.node-timeout`（子进程，1800s） | — | **不是**测试超时，文档写清 |

- 解析顺序：`case.timeoutMs > run --timeout > runner.options.timeout > 30s`（沿用 0.9.19）；`step.timeout` **只**覆盖该 action，不覆盖 case / test 级。
- `pytest` 不支持的组合（case timeout）在 `gen` **直接报错**，不再 warning 后静默忽略；pytest 的 step timeout 仍支持。
- **不新增 flag / 配置键**；只做一个内部 `resolve_wait(...)` 函数与测试（`aatpy/core/wait.py` 拟定）。
- `run --timeout` 是 global 本轮的覆盖（Node-only）；Step 不参与。

### 2.4 Action（动作 = 名称 + Target + value + wait）

- 9 个动作名不变：`goto`、`fill`、`click`、`select`、`check`、`press`、`upload`、`waitForResponse`、`hover`。
- 除 `goto`/`press`/`waitForResponse` 外，其余动作的 Target 均由 2.1 产出；value 与 wait 是独立字段。
- `goto` 的 `waitUntil` / `timeout`（0.9.18）属于 action 的 wait 选项，不混入 Target。

### 2.5 栈策略（同 ADR 决定，代码随后）

- **Node 是唯一主栈**；**pytest 冻结**：不再为 pytest 加新行为 / 不再追 parity；保留现在可跑的路径与测试，但不改它。
- `evidence`：`evidence.ts` 为唯一实现；`evidence.py` 仅作为冻结的旧产物（只修安全问题的 bugfix）。
- `docs 15→7` 的归并清单另定（本 ADR 不动 docs 数量）。
- 保留 `plan_hash` / lock / `anchorDigest`：内容寻址是对的，不推倒。

## 3. 兼容映射（硬约束）

- **旧 plan / 旧 config / 旧 results / 旧生成物**：默认逐字节不变；无 `nth`、无 `timeoutMs`、无新 type 的输出与 0.9.19 相同。
- 断言 `type` 的旧字符串仍可 lint / gen / 文档；`vocab.ASSERTS` 仍是事实源——只是内部经 `Check` 编译。
- `plan_hash` 算法不变（仍 `sha256(JSON.stringify(plan))`）；不允许为新模型改 hash / lock / anchorDigest。
- `do --selector/--nth` 的 CLI 语义不变；只是其 JS 由同一 `Target` 编译。
- 不改 `report --check` 的判定集合；不新增加断言/动作/事件/错误码/命令/flag。
- 本 ADR 只定模型；**不一次改完**。实现顺序与切分由 S2/S3 的 Packet 定。

## 4. 阶段 1 的切片（建议）

| 切 | 内容 | 退出条件 |
|---|---|---|
| **A（本 ADR）** | 模型 + 兼容映射 + 单解析器契约 | 本文 Accepted；不改代码 |
| **B** | `aatpy/core/targets.py` + `render_*`；`gen.py`/`gen_node.py` 的 anchor 渲染改走它（删除 `js_locator_to_py` 正则反解） | 旧 1131 tests 全绿；旧生成物逐字节同；replay 4/4 custom=0；新增 target 单测（Node/Python 表达式） |
| **C** | `do` 的 click/fill 改走同一 `Target` 解析（保留 `--selector/--nth` 契约） | 同 B + do 现有单测全绿；同一 selector 在 do 与 plan 解析成同一表达式 |
| **D** | `queries.py` 统一 Query/Check；`wait.py` 收敛 6→3；pytest 不支持的组合 gen 报错 | 1131→new tests 全绿；文档更新；verify 的 EXPECT_RE 不乱猜；无新 surface |
| **E** | Node 唯一主栈 / pytest 冻结 + docs 15→7 | 只在 D 过关后；另开 issue |

## 5. 验收 / 不变量

- 1131 基线 tests 全绿；`python3 tools/check.py`（含 docs/drift）全绿；`tools/bench/vehclaim-8591/replay/run_replay.py` 仍 **4/4、custom=0**。
- 添加的 `targets.py` 不引入任何新 CLI / 新 flag / 新字段名 / 新断言 type。
- `gen.py` 不得再有 `js_locator_to_py` 式「从 JS 字符串正则反解」作为主路径（兼容期可留但需标注移除条件）。
- `cases[].timeoutMs`、`steps[].nth`、`inputValueContains` 等 0.9.18/0.9.19 行为不变。
- 回滚条件：如 B/C 的回归不可控（>1 处旧生成物 diff 无法解释），退回 `ae0df94` 并保留 ADR。

## 6. 待决 / 风险

- `return` 什么类型给等价断言（Query.field 枚举 / 自由字符串）由 B Packet 定；注意不要把它变成新用户 surface。
- Target 的 `scope` / `matchPolicy` 只先建模，不启用（避免 scope creep）。
- Node 单主栈要等 D/E；在此之前 pytest 生成物保持旧行为。
- 本文不是 0.10.0 全部：docs 归并、真机验证、栈收敛仍需各自 Packet。

## 7. 关联

- issue #199（S1）；#196（阶段 0）；`docs/06-ROADMAP.md` 冻结段
- 架构师评审：`.analysis/architecture-review-20261223/ARCHITECT-REPORT.md` §2 / §5 / §7（本地）
- 证据：`VEHCLAIM-8591-0.9.17反馈-优化点分析.md`、`VEHCLAIM-8591-优化点分析.md`
