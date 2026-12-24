# 04 · 审计日志

日志要能回答四个问题，缺一个就不算可审计：

1. **它做了什么**（命令、参数、浏览器动作、人工介入、写了哪些文件）
2. **它看到了什么**（输入文件的版本与哈希）
3. **它凭什么这么判断**（决策记录 + 证据引用）
4. **能不能重放**（同样的输入重跑，结论是否一致）

第 3 问的载体是 `.aat/decisions/*.json`（见 [`docs/03-DATA-MODEL.md`](../03-DATA-MODEL.md)），本文只管第 1、2、4 问的**事件流**。

## 存放

```
<项目根>/.aat/logs/<run-id>.jsonl      # 一条命令一个文件，只追加
<项目根>/.aat/decisions/*.json          # 决策（不是日志，别混）
```

- `run-id` = `YYYYMMDD-HHMMSS-<4hex>`，由 `aatpy/core/audit.py` 的 `create_run_id` 生成
- 日志在**参数校验与配置加载之后**才创建：未知命令、`usage.unknown-flag`、坏 `.aat/config.json`（`content.config-bad`）都不产生日志
- `--no-log` 完全不碰 `.aat/logs/`（`do` 的 `.aat/explore/` 证据、`login` 的 `question.json`/`state.json`、`recon` 的 facts 照写，其中 `runId` 为 `null`；这些产物里的 URL 仍经 `redact_url`，填充值/登录态仍不落盘）
- `.aat/` 全在 `.gitignore` 里；要长期留存只导出 `.aat/decisions/` 与 `.aat/logs/*.jsonl`

## 一次命令的日志长这样

```json
{"ts":"2026-12-14T11:19:27.005+08:00","runId":"20261214-111927-fa68","seq":1,"event":"command.start",
 "cmd":"log","argv":["log","list","--json"],"cwd":"/path/to/proj","actor":"agent","redacted":false,
 "fingerprint":{"python":"3.12.4","platform":"darwin-arm64","runner":"pytest"}}
{"ts":"2026-12-14T11:19:27.007+08:00","runId":"20261214-111927-fa68","seq":2,"event":"command.end",
 "cmd":"log","exitCode":0,"durationMs":3}
```

非浏览器命令（`version`、`plan lint` 等）仍然只有 `command.start` + `command.end` 两条——`browser.*` 字段**不会**塞进 `command.start`。`ingest` 落盘时多三条 `file.write`：

```json
{"ts":"…","runId":"…","seq":3,"event":"file.write","path":".aat/sources/cases.json","bytes":8123,"sha256":"13085c8e…"}
```

一次 `login → recon → do` 的浏览器审计链（`browserSessionId` 由会话名确定性派生，同名跨命令一致）：

```json
{"event":"browser.session","driver":"cli","browserSessionId":"bs-0123456789ab","browserSession":"login","source":"flag"}
{"event":"browser.action","driver":"cli","browserSessionId":"bs-0123456789ab","browserSession":"login",
 "action":"open","ok":true,"target":"http://site/#/login","opened":true}
{"event":"browser.action","driver":"cli","browserSessionId":"bs-0123456789ab","browserSession":"login",
 "action":"login-fill","ok":true,"target":"#pwd","field":"password"}
{"event":"browser.action","driver":"cli","browserSessionId":"bs-0123456789ab","browserSession":"login",
 "action":"captcha-shot","ok":true,"target":"#captchaImg","evidence":".aat/login/captcha.png"}
{"event":"human.intervention","kind":"captcha","phase":"requested","browserSessionId":"bs-0123456789ab",
 "browserSession":"login","image":".aat/login/captcha.png"}
```

## 事件词表（6 类）

| event | 何时写 | 必填载荷（除公共 `ts/runId/seq/event`） | 可选载荷 |
|---|---|---|---|
| `command.start` | 每条命令开头（`--no-log` 时没有） | `cmd` `argv` `cwd` `actor` `redacted` `fingerprint{python,platform,runner}` | — |
| `command.end` | 命令收口（成功或 `AatError` / 未预期异常都写） | `cmd` `exitCode` `durationMs`，失败时再带 `error`（错误码） | — |
| `file.write` | **只有 `ingest`** 写产物时 | `path`（相对项目根）、`bytes`、`sha256` | — |
| `browser.session` | 浏览器命令开头（`do` / `login` / `recon`，含 Python 驱动 recon） | `driver`（`cli`\|`pytest`）`browserSessionId`（pytest 为 `null`）`browserSession`（pytest 为 `null`）`source`（`flag`\|`question`\|`config`\|`default`\|`driver`） | — |
| `browser.action` | 每个语义浏览器动作（见下表） | `driver` `browserSessionId` `browserSession` `action` `ok` | `target` `evidence` `field` `mode` `opened` `count` `url` `durationMs` `error` `reason` `handled` `dialogType` `dialogMessage` |
| `human.intervention` | 人工/模型介入节点 | `kind`（`captcha`\|`manual-login`）`phase`（`requested`\|`resolved`\|`completed`\|`timeout`）`browserSessionId` `browserSession` | `image`（相对路径） |

> 历史上文档写过的 `probe` / `command.spawn` / `file.read` / `decision.record` / `rule.hit` / `guard.violation` / `artifact` / `blocked` / `notice` **都不存在**；`logs/decisions.jsonl`、`logs/index.json`、`quarantine.json`、`configHash`、`parentRunId`、`log --check`、`log prune`、`log recurring`、`log reindex`、`--redact` flag 也都不存在。别照着找。

## `browser.action` 受控词表与粒度

**一个语义动作一条事件**；内部轮询（login 轮询 `_snapshot`）、`attach` 探测的内部 `run-code`、`do snapshot` 的多次 `run-code`、`open()` 自带的自动 `dialog-dismiss` 不逐条记（属于对应动作的一部分）。

| action | 产生命令 | `target` | 其他载荷 |
|---|---|---|---|
| `open` | `do goto`（新建）、`recon`（CLI/pytest；pytest 仅无 auth-state）、`login` 首开、`do` 隐式 `_ensure_open` | URL（隐式为 `about:blank`） | `opened:true`；隐式 open 带 `reason:"ensure-open"` |
| `goto` | `do goto`（复用）、`recon`（复用） | URL | `opened:false` |
| `attach` | `do attach`、`login` 续跑/`--save-only` 探测失败 | 当前/目标 URL 或 `null` | `opened` |
| `close` | `do close`、Python 驱动 `recon` 收尾 | — | — |
| `click` | `do click` | 元素文字或 `--selector` 的 CSS（≤200 字） | `evidence`；v0.9.18：`--selector` 时 `target`=selector |
| `fill` | `do fill` | 标签/标签文本，或 `--selector` 的 CSS | **不含 value**（argv 日志、错误文本同规则）；`--selector` 时 `target`=selector |
| `press` | `do press` | 键名 | — |
| `shot` | `do shot`、`recon` | 相对截图路径 | `evidence` |
| `snapshot` | `do snapshot` | 页面 URL | `count`、`evidence`（不记节点文本） |
| `dialog-dismiss` | `do dialog dismiss` | — | `mode:"dismiss"`、`handled`（v0.9.18：`--all` 一条 aggregate，无弹窗 `ok:true, handled:0`） |
| `dialog-accept` | `do dialog accept` | — | `mode:"accept"`、`handled`（v0.9.18：`--all` 一条 aggregate，无弹窗 `ok:true, handled:0`） |
| `state-apply` | `recon --auth-state` / `browser.authState`（cli / pytest） | auth-state 原样路径 | **不记内容**。CLI 失败只记安全摘要：`addCookies`/`addInitScript` 步骤为步骤名 + CLI 原文已隐去；`open`/`goto` 步骤为清洗后的 URL/错误；超时只报子命令名。pytest：成功覆盖 launch/context/storage/init/goto（随后 `collect`→`shot`→`close`，不写 `open`）；`storage_state`/`sessionStorage` 步骤失败给固定安全摘要（`原文已隐去`），`launch`/`new_page`/`goto` 失败记清洗后文本；`new_context` 拒绝 → `env.auth-state-bad`。均不含已知 cookie/localStorage/sessionStorage 值；注入步骤只给固定安全摘要（不含 state/JS）；非注入步骤失败 error 为清洗后文本，可能保留静态 JS 关键字/URL 形态值裸路径片段（无已知值/完整 URL 凭据；见 [`docs/06-ROADMAP.md`](../06-ROADMAP.md) N9） |
| `state-save` | `login` 成功、`login --save-only` | 相对保存路径 | 不记内容 |
| `captcha-shot` | `login` 截验证码 | 验证码选择器 | `evidence` |
| `login-fill` | `login` 填表 | 选择器 | `field ∈ {user,password,captcha}`；**不含值**（错误文本回显 JS 时清洗） |
| `login-submit` | `login` 点提交 | 提交选择器 | — |
| `collect` | `recon` | 页面 URL | `count` |

**v0.9.18 / #184（additive）**：`ACTION_FIELDS` 增 `handled`、`dialogType`、`dialogMessage`。无弹窗时 `do dialog dismiss|accept` 不再失败：`ok:true, handled:0, dismissed:false, accepted:false`（exit 0；`Dismiss`/`accept` 成功有弹窗 `handled:1`）；`--all` 一次命令只写一条 aggregate（`ok:true, mode, handled:N`；上限 20，`truncated:true` 时 stderr warning）。被弹窗挡住的失败动作从错误文本 `"alert" dialog with message "…"` 解析 `dialogType`/`dialogMessage`（各截 ≤300）写进该次 `browser.action` 与 explore `error` 行（拿不到就不写）；仍走既有 scrub/redact；不新增 event/action 名。

失败约定：动作抛错时先写 `browser.action`（`ok:false`，`error` 截断 ≤300 字），再按命令既有映射抛错（`env.do-failed` / `env.cli-failed` / `env.login-failed` 等）。**不记**：填充值、登录账号/密码、验证码答案、密码/验证码来源、`run-code` 原始 JS、页面节点文本、`state-save` 文件内容、`auth-state.json` 内容。例外（非凭据泄漏）：auth-state 非注入步骤失败时 `error` 为清洗后文本，可能保留静态 JS 关键字或 URL 形态值裸路径片段（见 N9）。

**错误文本与 URL 清洗（R1/R2/R4/R6–R10/G8 + ATO-2026-003 auth-state 校验/注入）**：外部 CLI 可能在错误文本里回显 `run-code` 的 JS（里面带填充值/登录态），或只回显无 scheme 的凭据片段（`InvalidURL` 的 `secret@host`、`token=...`）。写 `browser.action.error`、explore `error`、stderr、`--json`、facts、`results.json`、报告之前统一清洗：

- `login`：按本次**密码、验证码答案、账号**（含 JSON/JS 转义形式）清洗；会话探测的 `is not open` 分类用**清洗前**的原始 CLI 文本（R5），清洗文本只用于展示/落盘；
- `do fill`：按本次 fill 的值清洗（独立/fill 上下文整段 `***`）；值在 `command.start.argv` 也打码为 `***`；`click.text`/`fill.label`/`press.key` 里的**绝对 URL** 凭据（old-main；R9）同样打码，普通业务文本/path/`phone=`/JS 保留；相对/嵌套 URL 片段为 N8 ①/③ accepted residual（old-main：不做结构遮罩/不递归，见 docs/06 N8）
- `recon --auth-state` / `browser.authState`（共享校验，CLI + pytest）：`--auth-state` 无值/空/空白 → `usage.bad-value`；`browser.authState` 非字符串 → `content.config-bad`（均在 `browser.session` 之前）；文件缺失 → `env.auth-state-missing`（消息/fix 保持既有）；存在但非普通文件/不可读/空或非 UTF-8/非法 JSON/顶层非对象/schema 非法/无可注入 → `env.auth-state-bad`，只记 `target` + 固定安全 reason；校验失败写 `state-apply` `ok:false`、不写任何 facts（JSON/PNG）、不启浏览器/CLI；
- `recon --auth-state` 注入失败：CLI 的 `addCookies`/`addInitScript` 只回显**步骤摘要**（不回显 JS/CLI 原文）、`open`/`goto` 只留清洗后的 URL/错误、超时只报子命令名；pytest 的 `new_context(storage_state)` 失败给 `env.auth-state-bad` 固定安全摘要、`add_init_script(sessionStorage)` 失败给 `env.browser-launch` 固定安全摘要（均 `原文已隐去`）；pytest 的 `launch`/`new_page`/`goto`/`collect`/`shot`/`close` 异常用 auth-state 值 + 完整 URL 凭据清洗（不剥离脚本结构，可能保留静态 JS 关键字/裸片段；无已知值/完整 URL 凭据，见 N9）；
- **不新增事件/动作/字段**：pytest 有 auth-state 动作顺序 `state-apply`(ok)→`collect`→`shot`→`close`（无 `open`）；无 auth-state 保持 `open`→`collect`→`shot`→`close`；失败保留已完成动作与失败动作（`state-apply` 或 `collect`/`shot`/`close` `ok:false`）；审计不写 auth-state 文件内容、已知值与注入步骤的 JS；非注入步骤失败 error 为清洗后文本（可能保留静态 JS 关键字/裸片段，见 N9）；
- **URL 凭据规则**：userinfo 去掉、凭据 query 与 **fragment/hash 路由 query** 参数值 → `***`，非凭据参数（`phone=`）保留；外部 CLI 只回显无 scheme 片段时，按 URL 提取的 `url_secrets`（username/password/`pass@host`/`user:pass@host`、query/fragment 敏感值，含转义形式）清洗；**final fallback（N8 ①/③ 降级 accepted residual）**：`redact_text`/`redact_record` 仅绝对 `https?://`；自由文本/相对 URL（`/p?token=...`、`?token=...`、`#/route?...`、`//u:p@host/...`）与嵌套 `next=`/`redirect=` 不递归/不结构遮罩（old-main 行为）；`do` click/fill/press 仅 `"://"` 提取 `url_secrets`；**R1–R10 old-main 恢复**：fill/结构 known 值（`#secret`、`//secret`、`?secret`、`https://`、`x?secret`、`/p?token=SECRET99`、`?token=SECRET99`、`#token=SECRET99`、`p?token=SECRET99`、`?`、`/`、`#`、`//`、`x?` 等）在独立/fill 上下文整段 `***`；完整/绝对 URL known 值整段 `***`（含句末/中文标点/`:`/`/more`/`.&phone`）；R7 host/`phone=` 保持；**不宣称“①/③ 已修/任意 URL 形态”**；O2/O7 residual：嵌套 scheme-less/裸 userinfo、混合编码内层 path、顶层 percent-encoded userinfo、`goto alice:secret@host/...` username 部分保留（old-main）；
- **所有**浏览器命令（`do` / `login` / `recon`）的失败文本、`--json`、stderr 都清洗上述 URL 凭据；`net.reachable` 的 `why`、`doctor` 的 `target` 详情、`run` 的 `site-unreachable` 消息在源头清洗（`InvalidURL` 里的 `secret@host` 不会进输出）；`main` 在输出前统一兜底脱敏（成功输出与错误消息/fix 都过 `redact_text`）；
- **URL 派生值**：`recon` 默认 `page` 名只取 hash 路由 / path 末段（userinfo/query/fragment query 不参与，R6）；`do shot` 的 URL 形式名称取路由末段；`do` / `recon` / `login` 写入 **explore / facts / `--json` 的 URL 字段**经 `redact_url`（含 fragment/hash query）；`login` 首轮 `question.json` 的 `url`、`state.json` 的 `url` 同样脱敏；
- **执行期结果**：`run` 的 `collectError.stderr`、`cases[].error` 与 `cases[].shotIndex[].label` 写盘前清洗（baseUrl 凭据 + URL 规则 / `redact_label`）；`report` 的 `summary.md`/`report.html` 写盘前再按 baseUrl 清洗一次，并清洗 labels、归档 `evidence/shots/index.jsonl`（旧 run 再洗；**JSON 语法坏行、非对象行、`label` 非字符串/缺失行跳过**；合法行保留其余字段）；`report` 只再洗复制 events（URL/凭据；非 URL 页面/console 文本保留）、summary/HTML、labels/evidence index（N7-A）；**当前 run 无源 `shots/index.jsonl` 时旧归档 index 不自动清理（O3，既有行为）**；
- **`assets` / `session --from-assets` 审计（#146）**：不新增事件/动作（21 命令 → 22；事件仍 6、动作仍 9）；仅 `command.start` / `command.end`；`assets --to/--from/--into` 与 `session --from-assets` 的值在 `command.start.argv` 打码为 `***`（路径可能含目录名/绝对 home，002 不落）；`assets` 错误/日志/`--json`/README/`_meta` 只写相对 POSIX 路径/字段名，不写凭据值/绝对 home；`session --from-assets` 的 `session.json`/`assets-meta.json` 不写绝对 `assetDir`；`report --compare` 仅命令日志，compare 数据不含原始 error/stderr/title/凭据，文本经 `scrub_text` + base secrets 清洗；`--no-log` 仍写资产/results/报告，不写 audit。
- **批量 `recon --from-pages` 审计（O1）**：有执行页时整批恰一条 `browser.session`（CLI 带 `browserSession`/`browserSessionId`；pytest `driver=pytest`、session 字段 null、`source="driver"`）；auth 文件只加载/校验一次；CLI 每页 `state-apply`/`open`/`goto`+`collect`+`shot`（keep-open，不 `close`），pytest 每页自开自闭+`close`；`needsRecon:false` 跳过页无任何 browser 动作；全跳过不写 `browser.session`、不加载 auth 文件/不启浏览器（`warnings:["all-pages-skipped"]`）；逐页失败写对应 `browser.action` `ok:false` 后继续，失败/跳过页不写/不覆盖旧 facts；不新增事件/动作（21/11/9/6 不变）；批量页 URL 在 action `target`/错误/输出中经 `redact_url`（pytest 无 auth 的 `open`/`collect` target 也脱敏）。
- **`--only-text` 审计（O2）**：`command.start.argv` 中 `--only-text` 的值打码为 `***`（`--only-text=...` 同理；`redact_argv` 敏感表含 `only-text`）；页面 `targets` 不写 audit；过滤后的 `filter.targets` 仅以 `redact_text` 脱敏形式写 facts（相对/嵌套 URL 仍按 N8 ①/③ residual）；`filter-no-match`/`filter-over-target` 仅写 facts `warnings` + stderr/render，不新增事件。
- `do` 的 explore `actions.jsonl` 在 `record()` 里对所有字段过 `redact_record`（R9 + old-main：`click.text`/`fill.label`/`press.key` 的绝对 URL 凭据打码；相对/嵌套 URL 为 N8 ①/③ residual；`add_secrets(url_secrets(...))` 对 click/fill/press 仅 `"://"` 时；fill 值一律 `***`；嵌套 scheme-less/裸 userinfo 等 residual 见 docs/06 N8）。

### `human.intervention` 词表

| kind | phase | 触发 | 载荷 |
|---|---|---|---|
| `captcha` | `requested` | 首次带验证码、无答案 → exit 4 前 | `image`（`.aat/login/captcha.png`） |
| `captcha` | `resolved` | `--captcha` 续跑开始处理时 | `image`（若存在） |
| `captcha` | `timeout` | 续跑后等待登录超时 | `image`（若存在） |
| `manual-login` | `completed` | 无验证码路径轮询检测到登录成功 | — |
| `manual-login` | `timeout` | 无验证码路径等待超时 | — |

## 运行期证据边界（`run` / `smoke`）

`run` / `smoke` 的用例执行由 Playwright 直接驱动（pytest 或 Node），**不逐动作写 `browser.action`**：执行期证据在 `.aat/runs/<runId>/`（`raw/`、`shots/`、`events/`、`test-results/`、`results.json`），由 `report` 归档进 `test-report/evidence/`。`results.json` 的 `collectError.stderr`/`cases[].error` 与 `cases[].shotIndex[].label` 在 `run` 写盘前清洗；`report` 清洗 summary/HTML labels 与归档 `evidence/shots/index.jsonl`（旧 run 再洗；语法坏行/非对象/label 非字符串或缺失行跳过）。**N7 边界（N7-A 已修 + N7-B 保留；B2/O3 收口；final fallback：N8 ①/③ 为 residual）**：N7-A 已洗新 run labels、report labels、归档 shots index（旧 run 再洗；语法坏行/非对象/label 非字符串或缺失行跳过（B2）；合法 object+字符串 label 行保留其余字段）；当前 run 无源 index 时旧归档 index 不自动清理（O3）；N7-A 的 URL 清洗遵循 old-main（相对/嵌套 URL 片段按 N8 ①/③ residual）。N7-B 保留原文：`.aat/runs/<id>/raw/`、`test-results/`、`trace.zip`、截图、源 `shots/index.jsonl`、旧 `results.json`/旧 `.aat`、Node 写入的 `.aat/runs/<id>/events/*.jsonl`、用户 plan/smoke pages 输入、非 URL `--name`/`--save` 与生成 `tests/` 标签；不迁移旧 `.aat`；`.aat/` 与 `test-report/` 外发前自审。准备步骤（`login` / `recon`）通过 `results.json.setup` + 报告「准备步骤」一节引用它的 `runId` / `browserSessionId`，把「这轮用例关联的登录态/事实卡是哪次命令产出的」串起来（最近准备步骤引用；边界见下；见 [`docs/03-DATA-MODEL.md`](../03-DATA-MODEL.md)）。

> 口径说明（setup 的边界）：准备步骤（`setup`）是“最近准备步骤引用”：`setup.login` 取项目最近一次成功 `login`（含 `login --save-only`）写入的 `.aat/login/state.json`，不校验本轮 `browser.authState` 或登录态是否仍有效；`setup.recon` 只收录被 plan 引用到锚点且有 `runId` 的事实卡。它不代表本轮实际使用了这些登录态/事实卡。

## 必需字段

| 字段 | 说明 |
|---|---|
| `ts` | ISO 8601 带偏移，毫秒精度（`Asia/Shanghai` 本机时区） |
| `runId` | 一次命令调用一个；`browser.*` / `human.*` 与同文件 `command.start/end` 同 `runId` |
| `seq` | 从 1 单调递增，同一文件内不重复；断号＝有事件没落盘，视为损坏 |
| `event` | 事件名，见上表 |
| `browserSessionId` | `bs-` + `sha256(会话名)[:12]`；同名会话跨命令稳定，用来串联 login/recon/do 与 `.aat/explore/`、`.aat/facts/`、`.aat/login/` |
| `browserSession` | 会话名（默认 `default`；来自 `--session` / `question.json` / `browser.cliSession` / `default`） |

`actor` 取自环境变量 `AAT_ACTOR`，默认 `agent`——用来回答"是人跑的还是会话跑的"（值是调用方写的，不做校验）。

## 凭据：始终脱敏，不看开关

写盘前**一定**先过 `aatpy/core/redact.py` 的 `redact_record`（`Logger._write` 的第一步）：

- URL 的 **userinfo**（`user:pass@`）一律去掉：`https://u:p@h/x?token=1` → `https://h/x?token=***`
- query 参数名命中 `token|access_token|password|pwd|secret|key|sessionid|cookie|authorization` → 值换成 `***`；**其它参数原样**（`phone=` 会留下）
- 字段名命中 `password|passwd|pwd|secret|token|access_token|authorization|cookie|sessionid` → 整个值换成 `***`
- 文本里出现的绝对 URL 也按上面两条洗（console/pageerror 日志用）；**fragment / hash 路由里的 query 参数**同样按词表打码（`#/home?token=TOK` → `#/home?token=***`；`#access_token=...` → `#access_token=***`；`#/login` 路由不动）
- 同一规则也用于 **CLI 输出兜底**（`main`：`--json`/stderr/文本）、**explore/facts/`--json` 的 URL 字段**、`run` 的 `results.json` 错误、`report` 文本/HTML、`doctor` target 与 `run` 的 URL 消息；`auth-state.json` 的**已知** cookie/localStorage/sessionStorage 值**永不进**日志/错误/输出，注入步骤只写安全摘要（不含 state/JS）；`state-apply` 失败只写安全摘要（CLI：`addCookies`/`addInitScript` 只给步骤名、`open`/`goto` 清洗；pytest：`storage_state`/`sessionStorage` 固定安全摘要、`launch`/`goto`/`collect`/`shot` 清洗）；非注入步骤的清洗后错误可能保留静态 JS 关键字或 URL 形态值裸路径片段（无已知值/完整 URL 凭据，见 N9）
- 无 scheme 的 URL 凭据片段（`secret@host`、裸 `token=...`）不由 `redact_text` 独立识别（`token=ab`/裸 `user:pass@host` 仍 residual；old-main 不做相对/嵌套 URL 结构遮罩——见 N8 ①/③ accepted residual）：由 `url_secrets` 从命令收到的 URL（绝对 URL；old-main 不递归嵌套/不做相对 URL 文本扫描）提取后，在 `net.reachable`/`doctor`/`run`/`do`/`recon`/`login` 的错误构造与 audit 写入前清洗；`do` click/fill/press 仅在 `"://"` 时提取 `url_secrets`（old-main）
- **auth-state 校验/注入边界**：`recon` 的 auth-state 校验与错误文本不进入 raw/trace/events（`recon` 不产生运行期证据目录）。**facts 写入时机**：有效成功才写 facts（`.aat/facts/<page>.json` + `<page>.png`）；校验失败（缺失/坏文件/flag/config）、注入失败、launch/goto/collect/shot 失败不写/不覆盖 `.aat/facts/<page>.json`（校验/启动/注入/goto/collect 失败不产生 PNG）；`shot` 已成功而随后 `close` 失败时 `<page>.png` 可能已写入/覆盖（无 `.json`）；`shot` 自身失败也可能留下部分 PNG（未实测）。`.aat/logs` 中 `state-apply` 仅含原样 `target` 与安全错误文本；非注入步骤的失败动作 error 为清洗后文本（静态 JS 关键字/裸片段边界见 N9）；输入 `auth-state.json` 本身按设计含凭据（扫描排除该输入文件）；
- **边界（N7 已收窄：N7-A 已修 + N7-B 保留；Owner-Agent 已接受，不豁免 R10；N8 ①/③ 为 residual）**：URL 字段、错误文本、URL 派生名（page 名 / shot 名）、新 run `shotIndex[].label`、report summary/HTML labels 与归档 `evidence/shots/index.jsonl`（合法 object+字符串 label 行）已清洗；相对/嵌套 URL 片段按 N8 ①/③ residual。保留原文：页面正文、path 段、plan/smoke/`--name`/`--save`、生成 `tests/` 标签、源 `shots/index.jsonl`、旧 `results.json`/旧 `.aat`；执行期 `raw/`、`test-results/`、`trace.zip`、Node 原始 events、截图。`report` 只再洗复制 events（old-main URL 规则）、summary/HTML、labels/evidence index；raw/test-results/trace/PNG/源 index 不自动脱敏；`.aat/` 与 `test-report/` 外发前自审。
- **安全扫尾（`docs/06` N8；final fallback：①/③ 降级 accepted residual；②/④/⑤ 保留 accepted residual；O2/O7 文档化）**：**① residual（old-main）**：自由文本/相对 URL（`/p?token=...`、`?token=...`、`#/route?...`、`//u:p@host/...`）不自动结构遮罩（`redact_text` 仅 `https?://`；`do` click/fill/press 仅 `"://"` 提取 `url_secrets`）；**③ residual（old-main）**：`redact_url` 不递归非敏感参数内 URL，嵌套 `next=`/`redirect=`、嵌套 scheme-less/裸 userinfo、混合编码内层 path、顶层 percent-encoded userinfo、`goto alice:secret@host/...` username 部分保留（O7）；② `<3` 短值不全局替换（完整 URL 敏感参数仍结构遮罩）；④ 旧 logs/runs 不迁移（读取/复制再脱敏）；⑤ `baseUrl` 运行期透传（输出/audit/report/doctor 脱敏保持）；**R1–R10 old-main 恢复**（fill/结构 known 值/完整 URL 整段、R7 host/phone、R1–R9）；不宣称 ①/③ 已修/“任意 URL 形态”/“应洗面 0”；N9 不重开

这条**不可关闭**：它是"凭据不进日志"，不是脱敏策略。另外，`command.start.argv` 会打码敏感参数：

- `--password` / `--captcha` 的值 → `***`
- `--password-env` 的变量名 → `***`
- `--password-selector` / `--captcha-*` 的值 → `***`
- `--password-stdin` 是布尔 flag：**不会**把它后面的参数当值打码
- `--user`（账号）按业务数据保留在 `command.start.argv`（DECISION-003；业务数据）；但 `browser.action.error` / `human.intervention` / `question.json` / `state.json` / `--json` / stderr 不含账号
- `do fill <标签> <值>` 的**值**位置 → `***`（标签保留；与 explore 的 `value:"***"` 一致）

## 其余内容：默认原样，`redactLogs` 可收紧

DECISION-003 的取舍：本工具的验收只在公司**测试环境**跑，日志的复现价值高于泄漏风险，所以其余内容默认原样写。
打开 `guards.redactLogs: true` 后再加严一层（`Logger._write` 里的 `redact()`）：

- URL 只留 `scheme://host[:port]` + path，query 只留 key；解析不了的 URL 整体记 `***`
- key 命中 `token|password|passwd|secret|authorization|cookie|session` 的值整体 `***`（注意 `session` 会把 `sessionId` 也打掉，这是已知瑕疵）

无论开关如何，单条字符串超过 **2KB** 都截断成前缀 + `…[+N chars]`，防止一次事件把日志撑爆。

> ⚠️ **风险（已知）**：默认模式下手机号、订单号、页面文案、`ingest` 的 `unmappedValues` 等**业务数据仍会原样落盘**（例如 `recon --url "...?phone=13800138000"` 的 `argv`）。`.aat/` 已 gitignore，但日志/产物一旦外发、贴进工单或上传共享盘就会带出这些数据。外发前人工审查，或开 `guards.redactLogs`。

## 完整性

- **只追加**：已写入的行不改不删（内容裁剪在写入时完成；历史日志不可改）
- `command.end` 缺失 = 那次调用异常中断（崩溃/被杀）；`aatpy log list` 会把它标成 `未收口`
- 没有索引文件：`log list` 每次现场扫描 `.aat/logs/*.jsonl` 的头部与尾部事件（文件多时慢，但不会与真实日志不一致）

## 怎么查（`aatpy log`）

```bash
# 1) 有哪些运行（默认人读只显示最后 15 条；有浏览器事件的行尾带 session=/actions=/human=）
aatpy log list
aatpy log list --json
aatpy log list --session login                # 按会话名或 browserSessionId 过滤
aatpy log list --session bs-0123456789ab

# 2) 某次调用到底跑了什么
aatpy log show 20261214-111927-fa68
aatpy log show --run 20261214-111927-fa68 --json

# 3) 决策清单（按 kind 过滤）
aatpy log decisions
aatpy log decisions --kind triage
```

- `log list` 的 `runs[]` 含 `runId` / `command` / `startedAt` / `exitCode` / `events` / `incomplete`，以及 additive 的 `browserSessionId` / `browserSession` / `browserActions` / `humanInterventions`；旧日志（无浏览器事件）这几项为 `null` / `0`
- `--session` 只对 `list` 生效；无值 → `usage.bad-value`；无匹配 → 空列表（exit 0）；其它子命令忽略它不报错
- `log show` 认位置参数 `<run-id>` 或 `--run <run-id>`；run-id 不存在 → `content.run-not-found`（exit 1）；人读渲染会补 `action=/target=/kind=/phase=/mode=/browserSessionId=` 摘要
- `--kind` 只对 `decisions` 生效
- `log decisions` 输出 `decisionId/kind/createdAt/payload/rationale`——`payload` 落盘前已过 `core/redact`（凭据字段与 URL 脱敏），**业务字段仍原样**，不要把密码写进决策

## 为什么值得这么多篇幅

AI 辅助测试最难的验收不是"跑通了"，而是"跑通了这件事可信吗"。日志 + 产物是唯一能事后证伪的载体：

- 说"已覆盖登录校验"→ 查 `plan.json` 与 `tests/` 里有没有对应 case
- 说"这条是环境问题"→ 查 `.aat/triage.json` 的 `ruleHits` 与 `rationale` 是否指向同一证据
- 说"用例没被改过"→ 查 `.aat/gen.json` 的 sha256 与当前文件是否一致（`aatpy verify`）
- 说"这轮用的是哪次登录、哪个浏览器会话"→ 查 `results.json.setup`、报告「准备步骤」与 `.aat/logs/` 里的 `browserSessionId`

三种说法的可证伪程度，决定这套东西能不能进生产流程。

> 最后核对：v0.9.19 · 2026-12-23 · 对应 aatpy 22 命令 / 1126 测试