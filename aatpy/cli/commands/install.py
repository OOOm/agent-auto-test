"""install —— 把 Python 版装到某个 skills 目录（默认 ~/.dsh/skills/aatpy）。"""
import json
import shutil
from pathlib import Path

from aatpy.core.errors import EXIT, content, usage

meta = {"name": "install", "summary": "装到 skills 目录", "usage": "aatpy install (--dsh | --codebuddy | --to <目录>) [--name <目录名>] [--with-venv] [--force] [--json]"}

HOME = Path.home()
TARGETS = {"dsh": HOME / ".dsh" / "skills", "codebuddy": HOME / ".codebuddy" / "skills"}


def _same(a: Path, b: Path) -> bool:
    """resolve 后是否同一路径：原地安装（解压到技能目录再跑 install）时源=目标。"""
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return str(a) == str(b)
SKILL_MD = """---
name: agent-auto-test
description: 给 Web 页面或业务流程写、跑、修端到端自动化测试时使用，也用于跑一轮回归/冒烟、把手工用例变成可跑脚本、定位"用例为什么红"、判断"是不是抖动"、生成测试报告。触发说法：给这个页面写自动化测试、把这批用例自动化、跑一轮回归、冒烟测一下、这个用例挂了帮我修、为什么这条测试时好时坏、生成测试脚本、补几条 E2E、做个自动化验收。
---

# AI 辅助 Web 端到端测试（Python 版）

> **执行器支持矩阵（0.10.0 起）**：**Node 栈（`runner.kind=playwright-node` + `browser.driver=cli`）是唯一主栈**，新动作/断言/字段/等待能力只在 Node 落地。**pytest 栈（`runner.kind=pytest` + `browser.driver=pytest`）冻结**：老项目仍可跑，只修崩溃/安全，不新增字段/选项、不追 parity；已有 Node-only 限制（`runner.options.*` / `run --timeout` / `cases[].timeoutMs`）在 pytest 下按既有约定报错/不生效。**新会话默认 Node，不要为 pytest 补新功能。**

## 硬规则（任何时候都不许违反）

0. **不许修改工具自身**（`aatpy/` 下的任何文件、`aatpy.cmd`、`aatpy-mode.cmd`）。
   遇到工具 bug：把命令、输出、报错原样告诉用户，不要自己打补丁——
   你改的是用户的安装，下次装回来还会冲突。
1. **每个任务从 `aatpy session new --name <任务>` 开始**，不要自己 `mkdir`
   （名字必须是 `<时间戳>-<任务名>`，放在 `sessions/` 下；已经建了用 `aatpy session adopt`；新工程默认已是安全档：`runner.options.tracing="off"` + `workers=1`，避开 safe-delete 假红；`--profile batch-smoke` 兼容保留，与默认等价）。
2. **不许写一次性脚本**（`*.js` / `*.py` / `*.mjs`）去替代命令，也**不许手工调 `@playwright/cli` 完成受支持流程**：
   浏览器会话用 `aatpy do` / `aatpy login` / `aatpy recon`；要批量页面用 `aatpy smoke --pages`；要回归用 `plan → gen → run`。
   生成/改写 `plan.json` 同样**不许用脚本/heredoc**（`python .tmp/...`、`jq`、`sed` 都不行）——「只是编辑数据文件」不是借口，用 Write/Edit 直接改。
3. `plan` 是唯一必须人确认的关；不许自己改 `plan.json` 里的期望值。
4. 失败必须给证据（截图 / 事件流 / trace），`report --check` 会拒没有证据的失败。
5. exit 3（环境）与 exit 4（需人工）**停下来问人**，不许自己想办法绕过。（PowerShell 下进程退出码可能被外壳吞成 0：以 stderr 的 `code:` 或 `--json` 的 `error.code` / `exitCode` 为准）**边界**：exit 4 目前只由 `login` 的人工节点产生（`human.captcha-required` 读图后续跑、`human.login-timeout` 等人登录超时）；`recon` 被 alert 挡住重试仍失败是 `env.cli-failed`（exit 3）不是 4；auth-state 疑似登录页也是 `env.cli-failed`（3）。验证码必须读图/问人，不能猜。
6. 不许手改 `tests/` 下的生成物（`verify` 会抓到）。
7. 站点连不上（`env.site-unreachable`）先确认地址/VPN/服务，别改测试去"适配"打不开的页面。
8. 拿不准的锚点要**带截图问人**，不许自己猜。

> 想确认现在走到哪一步、下一条该跑什么：`aatpy status`。
> **别用管道吞退出码**：`aatpy ... | tail` / `| head` 会吞掉真实退出码，后面的链式命令可能继续跑。要解析就 `--json` 先落文件（重定向）再读 `exitCode` / `error.code`；bash 可 `set -o pipefail`，PowerShell 逐条看 `$LASTEXITCODE`。

## 职责边界

你**只做决策**，不做执行。执行全部由命令完成，因为命令幂等、有日志、可审计。

- 你决定：测什么、用哪个锚点、期望什么值、红了算谁的问题、这轮没测什么
- 命令决定：怎么点、怎么等、证据存哪、报告长什么样

## 数据契约（要自己拼 JSON 时先看这里）

本目录带了 `DATA-MODEL.md`（`plan.json` / `results.json` / `decision.json` / `facts` / `question.json` / `state.json` 结构）
与 `CLI-CONTRACT.md`（每个命令的参数、退出码、错误码）。
**不要靠读源码猜格式**——文档里都有。

## 命令

本技能目录自带运行环境时，用目录里的启动器（**不用记 python 路径**）：

```bat
:: Windows
<本目录>\\aatpy.cmd <command>
```

```bash
# macOS / Linux
<本目录>/aatpy.sh <command>
```

没有启动器时退回手动方式：

```bash
PYTHONPATH=<本 skill 目录> <本 skill 目录>/.venv/bin/python -m aatpy <command>

# 没有 .venv 时，用你自己的 Python（核心零依赖，直接能跑）
PYTHONPATH=<本 skill 目录> python3 -m aatpy <command>
```

在**非会话目录**里直接 `python -m aatpy doctor` 报 `No module named aatpy`，不是工具坏了：要先设 `PYTHONPATH=<本 skill 目录>`；随包 Node 依赖还需要 `AATPY_NODE=<本 skill 目录>/node/node_modules`（只设 PYTHONPATH 不够）。在会话目录里用启动器 `<本 skill 目录>/aatpy.cmd` 最稳。

**命令全集（22 个，与 `aatpy version` 一致；`aatpy <命令> --help` 只看用法、不执行）：**

<!-- AATPY:COMMANDS -->
`version` `doctor` `ingest` `plan` `gen` `verify` `run` `triage` `decide` `report` `pipeline` `recon` `log` `replay` `init` `session` `install` `do` `login` `smoke` `status` `assets`
<!-- /AATPY:COMMANDS -->

**并行任务先 `session new`**：两个任务同时开工时，先 `aatpy session new --name <任务>` 建独立会话目录，再 `cd` 进去干活——各自 `.aat/`、`tests/`、`test-report/` 互不覆盖。不在会话目录里也能跑（老工程兼容），`doctor` / `pipeline` 只会多一行提示。

> 两种「会话」别混：**工作目录会话** = `aatpy session new/adopt`（一次任务一个目录，见下文）；
> **浏览器会话** = `--session <名>` / `browser.cliSession`（默认 `default`，`do` / `login` / `recon` 共用一个命名浏览器；用完 `aatpy do close`）。

### 浏览器会话：跨命令续用（不用手工 CLI）

- 默认会话名 `default`（`browser.cliSession` 可改）；`do` / `login` / `recon` 用同一个 `--session <名>` 就接同一个浏览器
- `aatpy do attach --session <名> [--url <url>]`：已开 → 不导航、返回当前 URL；未开 + `--url` → 打开；未开且无 `--url` → `env.browser-not-open`
- `aatpy do dialog dismiss --session <名>` / `aatpy do dialog accept --session <名>`：显式处理 alert/confirm（对应 CLI 的 `dialog-dismiss` / `dialog-accept`）；**不隐式 accept**，失败报 `env.do-failed` 不吞；无弹窗返回 no-op（`handled:0`，exit 0）；`--all` 循环排空（单次上限 20，`truncated:true` 时再执行一次）
- `aatpy do close --session <名>`：收尾关闭（幂等）；`recon` / `do` / `login` 成功与失败都**不隐式关闭**会话
- 出错后会话仍在：下一步可直接继续，或 `do attach` / `do goto <url>` 恢复
- `recon` 复用已开会话：已开用 `goto` 保留 `sessionStorage`，未开才 `open`；不传 `--name` 时默认 `page` 只取 URL 的 hash 路由 / path 末段（userinfo、query、fragment 内 query 不参与；都没有时取 host[:port]），文件名/audit/输出不带凭据
- **批量 recon（`--from-pages <file>`）**：一次调用串行探查多页；文件为 `[{"url":"..."}]` 或 `{"pages":[...]}`（兼容 `smoke --pages` 与只读字段 `title`/`targets`/`needsRecon`）；`url`/`href` 至少一个；相对 URL（`#`/`/` 开头）用 `.aat/config.json` 的 `baseUrl` 解析（无/坏 `baseUrl` → `usage.bad-value`）；页名 显式 `name` > URL 末段 > `page-NN`（`title` 不参与命名），重名 fail-fast（不静默加后缀）；仅显式 `needsRecon:false` 跳过；`--url` 与 `--from-pages` 互斥，`--name` 仅单页。输出恒为批量形状 `pages[]` + `summary{total,ok,failed,skipped,anchors,warnings}` + `errors[]`；共享预检/配置/auth 目标错沿用 2/1/3；有执行页时整批一个 `browser.session`、auth 只加载一次；CLI 每页 `state-apply` 且 keep-open，pytest 每页自开自闭；逐页捕获 `AatError` 继续后续页；成功页写 facts，失败/跳过页不写/不覆盖旧 facts；全部成功/全跳过 exit 0（全跳过不启浏览器/不加载 auth，`warnings:["all-pages-skipped"]`），任一失败 exit 3 且 `--json` 仍输出 aggregate data；`--no-log` 不写日志、facts `runId=null`。**推荐带 `--session <已登录会话>`**（如 `aatpy recon --from-pages pages.json --session login --only-text "查询,重置"`；`default` ≠ 登录会话）：不带 `--session` 时走 default 并按 `browser.authState` / `--auth-state` 注入；CLI 驱动 `open`/`state-apply` 后自动 `dialog-dismiss`，`is_open`/collect 被 alert 挡（`run-code is blocked by an open … dialog`）时自动 dismiss 一次并重试一次（`do click/fill` 的 run-code 默认**不**自动 dismiss；pytest 驱动不处理弹窗）；自动 dismiss 是兜底，复用已登录会话仍是最稳路径
- **锚点按文案过滤（`--only-text` / 页面 `targets`）**：`--only-text "查询,新增"`（`,`/`，`；trim、空白归一、拉丁 casefold、CJK 原样；OR）；**没有 `--targets` CLI 参数**；页面 `targets` 只读、CLI 显式覆盖（不并集）；在 dedupe 后按 anchor `name`（截 40 字）子串匹配，保留原 ID/顺序/空号；`stats.nodes` 不变、`stats.anchors`=保留数；仅过滤时 facts 顶层 additive `filter{targets,before,kept,dropped,source}` + 非空 `warnings`；无过滤 facts 不变；过滤后 0 锚点写 0 facts + `warnings:["filter-no-match"]` + stderr/render 提示 + exit 0（不触发 0 节点重试）；>10 仅 `filter-over-target` 不截断；targets 脱敏入库、不进 audit/log（`--only-text` argv 打码）
- **`--session` 仅 CLI 驱动**：`browser.driver=pytest` 的 `recon` 自开自闭、不复用 CLI 会话（`--session` 被接受但不参与）；pytest 下用 `--auth-state` 或 `browser.authState`
- **`recon --auth-state <文件>` / `browser.authState` 两驱动都生效**（显式 `--auth-state` 永远优先、失败不回退 config；相对路径按项目根；缺省/`null`/空串/纯空白=未配置、不自动找默认文件）：CLI 复用/打开命名会话后 `addCookies` + `addInitScript`；pytest 用 `new_context(storage_state=cookies+localStorage)` + `add_init_script(sessionStorage)` 后 `goto`（自开自闭，无 auth-state 仍 `new_page`；`--session` 不参与）。**共享校验/错误**：文件不存在 → `env.auth-state-missing`（exit 3，消息/fix 同旧）；存在但非普通文件/不可读/空或非 UTF-8/非法 JSON/顶层非对象/schema 非法/无可注入 → `env.auth-state-bad`（exit 3，只报路径 + 固定安全原因，不写任何 facts（JSON/PNG）、不启浏览器）；`--auth-state` 无值/空/纯空白 → `usage.bad-value`（exit 2）；`browser.authState` 非字符串 → `content.config-bad`（exit 1）。CLI 下坏文件/坏 flag/坏 config 是显式变化：坏文件此前未定义——可能 `internal.unexpected`、裸崩、目录被误判为 missing 或走到 CLI 注入失败；现统一 `env.auth-state-bad`（缺失仍 `env.auth-state-missing`）；`--auth-state` 无值/空 → `usage.bad-value`；`browser.authState` 非字符串 → `content.config-bad`；有效/缺失/注入失败摘要/keep-open/动作顺序不变（auth-state 文件先由 `aatpy login --save ...` 产出；`login` 仍只走 CLI 驱动）
- **语义适配层 `browser.aria`（v0.9.17 / #180 R1，opt-in、默认关）**：老系统无 role 的 div/span 按钮、下拉项进不了锚点时，可在 `.aat/config.json` 写 `browser.aria`（精确形状 `{"enabled": true, "presets": ["gwt"]}`；缺省/`null`/`enabled:false` = 关；只接受 JSON bool / 字符串数组 / 当前唯一 `"gwt"`；未知键或未知 preset → 既有 `content.config-bad`；**无新 CLI flag**）。启用时 `recon` 在页面脚本前注入**同一份组合脚本**（preset(s) 前、core 后，一次 `addInitScript`、全帧）：CLI 在既有 open/auth 成功后注册并再 `goto` 一次（已有 page 也重载），pytest 无 auth 在 `new_page` 后 / 有 auth 在 context init 后、`goto` 前注入；`gen` 的 Node `support/aria.ts`（auto fixture，spec 改 import `../support/aria`）与 pytest `support/aria.py`（autouse fixture）内嵌同一字符串。核心只加 `role`（button/listbox/option）与 `data-aat-aria-patched="1"`，不写 aria-label、不改页面文字/class/style/事件/结构；核心零站点类名，gwt preset 仅 3 条 selector。仅启用时 facts anchor 在 stability 后多 `semanticSource: "native" | "patched"`（additive，不进 `anchor.id`/`anchorDigest`/lock）；`anchor.stale`/`content.anchor-stale` 照常。**默认关：旧 config/facts/生成物/行为逐字节不变；改配置后要重跑 `gen`（run/verify 不读该字段）；旧 plan/lock 无需改**。边界：启发式可能误伤/漏检、无 name 不转正、全帧注入但 `COLLECT_JS` 仍只主文档（R4 不做）、CLI 多一次导航且 init script 对该会话持续生效（`do close` 清）、真实 GWT 站点未验收；R2–R5 / #141 不做。详见随包 `USAGE.md` / `DATA-MODEL.md`

### 登录：验证码续跑 + 密码安全

**selector 可省略**：`login` 打开登录页后会自动识别登录表单（用户名 / 密码 / 验证码输入框、验证码图片、提交按钮，按 placeholder/name/id/aria-label 文案 + 位置）；
`--*-selector` 只在自动识别不出、或要覆盖时才给（CSS 选择器）。一般只需：

`aatpy login --url <登录页> --session login --user <账号> --password-env AAT_LOGIN_PASSWORD --save auth-state.json`

1. 首次（自动识别，或显式给 selector）：
   `aatpy login --url <登录页> --session login --user <账号> --password-env AAT_LOGIN_PASSWORD --save auth-state.json`
   - 识别不到时再补 `--user-selector '#user' --password-selector '#pwd' --captcha-selector '#captchaImg' --captcha-input '#captcha' --submit '#loginBtn'`（CSS 选择器，显式永远优先）
   - 无答案时 **exit 4 `human.captcha-required`**：验证码截图在 `.aat/login/captcha.png`，续跑参数写在 `.aat/login/question.json`（不含密码/答案；识别出的选择器也记在这里）
   - **你是多模态模型：直接读那张图**；读不清再问用户
   - 成功后会自动把 `browser.authState`（这次 `--save` 的路径）和空/默认时的 `baseUrl` 写回 `.aat/config.json` —— gen 才会生成 `support/auth.ts`、run/recon 才会带登录态（不用手改 config）
2. 续跑（同一 `--session`，**不重新 open**，验证码不会变）：
   `aatpy login --session login --captcha <答案> --save auth-state.json`
   - 从 `question.json` 取默认 url / selectors / save；若页面清空了账号/密码，再加 `--user <账号> --password-env <VAR>`（或 `--password-stdin`）补填
   - 成功后写 `.aat/login/state.json` 并删除 `question.json`
3. 已登录会话单独保存：`aatpy login --save-only --session login --save auth-state.json`（未开会话 → `env.browser-not-open`；与登录/验证码参数混用 → `usage.bad-value`）
4. 密码来源三选一：`--password-env <VAR>`（推荐）、`--password-stdin`（推荐，管道一行）、`--password <值>`（保留但**弃用**并告警；明文会进 shell 历史与子进程参数）
5. 密码与验证码答案**不落盘、不进日志**；`--json` 也不回显。`--password-env` 未设置 → `usage.password-env-missing`；空 stdin → `usage.password-stdin-empty`
6. 验证码流程（有 `--captcha*` 相关 flag，或页面上识别到验证码）需要 `--captcha-selector` + `--captcha-input` + `--submit` 齐全——flag / `question.json` / 自动识别三者凑齐即可，凑不齐 → `usage.missing-arg`
7. **`captcha.png` 是 logo / 没 captcha / 自动识别没把握**：别猜，也别手写脚本。先 `aatpy do shot loginpage --session login` 读整页截图找真实验证码，再 `aatpy login --session login --captcha-selector '<真实验证码图的 CSS>' --captcha <答案> --save auth-state.json`。没有验证码关键词 hint 的图要过置信门槛（离输入框 ≤300px、rect ≥40×20 且面积 ≥800、不在顶部 y<80、长宽比 ≤6）；不满足 → `captcha=None`，`usage.missing-arg`（exit 2，提示 `--captcha-selector`，不会拿 logo 当验证码）。`--captcha-selector` 显式指定永远优先；canvas/背景图不是 `<img>` 时也用它指定元素。

### 探索与快照（`do`）

- 9 个动作：`goto` `attach` `click` `fill` `press` `shot` `snapshot` `dialog` `close`
- `aatpy do goto <url>` / `do click <文字>` / `do fill <标签> <值>` / `do press [键]` / `do shot [名]` / `do snapshot`
- 定位与回读（v0.9.18）：`do click --selector ".x"` / `do click "查询" --nth 2` / `do fill --selector "#acc" "905…"`；`--selector` 与文字/标签互斥，`--nth` 1-based；`do dialog dismiss --all`（无弹窗 no-op）；`do snapshot` 每节点增 `value/placeholder/id/name/href/role/disabled`；`do fill` 回读 `actual`/`valueMatched`（只 `--json` data，不落 audit/explore）
- **placeholder 文案不能当点击文字**：`do click "请选择"` 匹配不到仅写在 placeholder 里的文案（placeholder 不是可访问名称）。先 `do snapshot` 看元素，再用 `do click --selector "<css>"`（`--selector` 与文字/标签互斥）；`do fill <placeholder> <值>` 是支持的
- 证据落 `.aat/explore/<ts>/`（截图/快照 + `actions.jsonl`，含 `runId` / `browserSessionId` / `browserSession`；`fill` 的值记 `***`；`click.text`/`fill.label`/`press.key` 等字段里的 URL 凭据同样打码；`do shot` 名若写成 URL 只取路由末段）
- 未开会话时 `click`/`fill`/`press`/`shot`/`snapshot` 会先隐式 `open about:blank` 再重试（隐式 open 也进审计）

### 审计（`.aat/logs/<runId>.jsonl`）

- 每条命令写 `command.start` / `command.end`；浏览器命令开头写 `browser.session`，每个语义动作写 `browser.action`
- 动作词表：`open` `goto` `attach` `close` `click` `fill` `press` `shot` `snapshot` `dialog-dismiss` `dialog-accept` `state-apply` `state-save` `captcha-shot` `login-fill` `login-submit` `collect`
- 人工节点写 `human.intervention`（`captcha requested|resolved|timeout`、`manual-login completed|timeout`）
- `browserSessionId` = `bs-` + sha256(会话名)[:12]，同名跨命令一致；`aatpy log list --session <名|id>` 可按会话过滤；`log show <runId>` 可还原动作与介入；对 `run` 的 runId 还会带 `results` 摘要（summary + 每条 `cases[].error` + `collectError`）→ 失败诊断先看它，不用手扒 `results.json`
- 截图时机（v0.9.16 / #176）：`step=99` 是「断言前」（全部断言之前，只发一次）；`100` 是「失败」（v0.9.9：动作/断言抛错时在异常分支先 `shot(page, caseId, 100, "失败")` 再 re-raise，`goto` 抛错也有证据）；**`101` 是「断言后」**（全部断言通过后在 `try` 末尾 `shot(page, caseId, 101, "断言后：全部断言通过")`——**通过用例的最后一张截图**）。失败用例只有 99+100、没有 101；动作就抛错时只有 100。报告里 99 标「断言前」、101 标「断言后」、其它（含 100）仍是「第 N 步」+ label；顺序看 `shotIndex`（执行序）不按文件名字典序；`report --check` 不要求通过用例必须有 101（旧 run 兼容）；旧生成物重跑 `gen` 即得 101（不用改 plan / 不用重新 lock）
- `browser.action` **不记**填充值/密码/验证码答案/页面全文；`--no-log` 完全不碰 `.aat/logs/`（`.aat/explore/` 证据照写，`runId:null`）
- 错误文本回显 CLI 输出前先清洗：`login` 清洗密码/验证码答案/账号（含 JSON/JS 转义）与 URL 凭据，且 `is not open` 分类用原始 CLI 文本；`do fill` 的值在 `command.start.argv`、audit、explore、stderr、`--json` 里一律 `***`；`recon --auth-state`（CLI + pytest）的 `state-apply` 不记内容：CLI 的 `addCookies`/`addInitScript` 只回显步骤摘要（不回显 JS/CLI 原文）、`open`/`goto` 只留清洗后的 URL/错误、超时只报子命令名；pytest 的 `new_context(storage_state)` 失败给 `env.auth-state-bad` 固定安全摘要、`add_init_script(sessionStorage)` 失败给 `env.browser-launch` 固定安全摘要（均 `原文已隐去`），`launch`/`new_page`/`goto`/`collect`/`shot`/`close` 用 auth-state 值 + 完整 URL 凭据清洗（非注入步骤不剥离脚本结构，可能保留静态 JS 关键字/URL 形态值裸片段；无已知值/完整 URL 凭据，见 docs/06 N9）；任何失败都不写/不覆盖 `.aat/facts/<page>.json`（facts JSON）；`shot` 已成功而随后 `close` 失败时 `<page>.png` 可能已写入/覆盖（无 `.json`），`shot` 自身失败也可能留下部分 PNG（未实测）；成功才写 `.json + .png`；`question.json`/`state.json`/facts/explore 里的 URL 也脱敏
- URL 凭据（userinfo / 凭据 query / **fragment/hash 路由 query**，以及 CLI/urllib 只回显的无 scheme 片段 `secret@host`、`token=...`）在输出（`--json`、stderr、audit、explore 的绝对 URL、facts、`question.json`/`state.json`、`run` 的 results 错误、`report` 的 summary/HTML、doctor/run 的 URL 消息）一律打码为 `***`；非凭据参数（如 `phone=`）保留；**fill 值/已知敏感值在独立/fill 上下文整段 `***`（含 `#secret`、`//secret`、`?secret`、`https://`、`x?secret`、`/p?token=SECRET99` 等）；完整/绝对 URL known 值整段 `***`（R10，含句末/中文标点/`:`/`/more`/`.&phone`）**；**N8 ①/③ 为 accepted residual（final fallback，old-main）：自由文本/相对 URL（`/path?token=...`、`?token=...`、`#/route?...`、`//u:p@host/...`）与嵌套 `next=`/`redirect=` 不自动结构遮罩/不递归**；`--no-log` 下 explore/facts 也按同规则脱敏
- **边界（N7 已收窄 + N8 ①/③ accepted residual；Owner-Agent 已接受，不豁免 R10）**：N7-A 已洗新 run `results.json` 的 `shotIndex[].label`（多行 `完成：` 标签同样结构遮罩；URL 清洗遵循 old-main）、`report` 的 summary/HTML 标签、`test-report/evidence/shots/index.jsonl`（旧 run 再洗；**JSON 语法坏行、非对象行、`label` 非字符串/缺失行跳过（B2）**；合法行其余字段保留；当前 run 无源 index 时旧归档 index 不自动清理（O3），外发前自审）；N7-B 保留原文：源 `.aat/runs/<id>/shots/index.jsonl`、旧 `results.json`/旧 `.aat`、`raw/`、`test-results/`、`trace.zip`、PNG、Node 原始 events、页面正文/path/`--name`/`--save`/plan·smoke 输入/生成 `tests/` 标签；`report` 只再洗复制 events（old-main URL 规则）、summary/HTML、labels/evidence index；`.aat/` 与 `test-report/` 外发前自审。N8 ①/③ 残差（old-main）：相对 URL 自由文本、嵌套 `next=`/`redirect=`、嵌套 scheme-less/裸 userinfo、混合编码内层 path、顶层 percent-encoded userinfo、`goto alice:secret@host/...` username 部分；② `<3` 短值不全局替换（完整 URL 敏感参数仍结构遮罩）、④ 旧日志/旧 run 不迁移、⑤ `baseUrl` 运行期透传；不宣称“①/③ 已修/任意 URL 形态/应洗面 0”；详见 `docs/06` N8
- `run` / `smoke` 执行期证据在 `.aat/runs/<runId>/`；`results.json` 的 `collectError.stderr`/`cases[].error` 写盘前清洗；准备步骤通过 `results.json.setup` 与报告「准备步骤」引用 setup runId
- **超时与等待（v0.9.18 / #184）**：`steps[].waitUntil`（仅 goto：domcontentloaded/load/networkidle）与 `steps[].timeout`（毫秒；goto/fill/click/select/check/upload/hover/waitForResponse）两栈同语义；`runner.options.{timeout,actionTimeout,navigationTimeout}`（秒，Node-only；`runner.options.timeout` 写 `playwright.config.ts` 顶层）与 `run --timeout <秒>`（仅 Node，覆盖 test 级；CLI > config > 默认）不改 config/生成物。auth-state 的 JWT exp 过期或 24h 内临期会在 run/recon/do 启动前 stderr 打 `auth-state-expired` / `auth-state-expiring` warning（无 JWT/无 exp 静默）。新截图 index 增 `url/title/textLength/visibleElements/blank`，仅空页面 `blank:true` + `warnings:["shot-blank"]`（report md 标「疑似空白」，不阻断 `report --check`）。
- **`runner.options.actionTimeout`（0.10.1 / #215 P1）**：单位是**秒**不是毫秒——`15` → `use.actionTimeout: 15000`（15s），禁用按钮约 15s 报 `element is not enabled`；写 `15000` 会被当 **15000 秒（约 4.2h）**，别写。**默认不改**：未配置仍不写 `use.actionTimeout`（Playwright 0 继承 test timeout；旧工程输出/行为不变，禁用按钮等到 Test timeout）。建议新工程配 `.aat/config.json`：`{"runner":{"options":{"actionTimeout":15}}}` → `aatpy gen`；无新 flag；`steps[].timeout` 仍是一个动作的毫秒级覆盖。

## 第一次：装与自检（你可以自己做）

如果发现 `aatpy` 跑不起来（`No module named aatpy` / doctor 有阻塞项），按环境走：

**Windows 离线包**（`agent-auto-test-v<版本>-python-3.12-win_amd64.zip`；默认 Node 栈，随包 `node/` 与 `@playwright/test`、`@playwright/cli`）

1. 解压到任意目录，记住路径（记作 `<包>`）
2. 跑 `<包>\\install.cmd`（建 `.venv` + 离线装依赖 + 自检）
3. 之后用 `<包>\\aatpy.cmd <命令>`，它等价于 `python -m aatpy`

**有网环境**

```bash
PYTHONPATH=<本 skill 目录> python3 -m aatpy doctor   # 核心零依赖，默认 Node 栈；Python 执行器可选
```

本目录随包文件：`requirements.txt`（核心零依赖说明）、`requirements-pytest.txt`（Python 执行器可选依赖清单；离线包随带 13 个 win_amd64 wheels）、`USAGE.md`（使用说明）、`DATA-MODEL.md`、`CLI-CONTRACT.md`。`install-python.cmd` 与 `wheels/` 只留在离线包根，**不进 skill 目录**。

**默认 Node 栈前提**：Node.js ≥ 18 + `@playwright/test`（有网在项目里 `npm i -D @playwright/test`；离线包随包 `node/node_modules`，含 `@playwright/test` 与 `@playwright/cli`）+ 系统 Chrome/Edge。Python 执行器（`runner.kind=pytest`）可选：联网环境 `pip install -r requirements-pytest.txt`；离线包随带 13 个 win_amd64 wheels，需离线 Python 栈时运行包根 `install-python.cmd`（推荐先 `install.cmd` 再 `install-python.cmd`；反向也支持；默认 Node 栈不变）。

**自检通过的标准**：`doctor` 没有阻塞项（`ok:true`，exit 0）。探针按 `runner.kind` × `browser.driver` 组装：

- 默认 Node 栈（`runner.kind=playwright-node` + `browser.driver=cli`）：`python`、`browser`、`browser-driver`（`@playwright/cli`）、`node`、`playwright-test`（`@playwright/test`）、`target`（非阻塞）
- Python 栈（`runner.kind=pytest`）：`pytest`、`pytest-json-report`、`pytest-playwright`；`browser.driver=cli` 时再加 `playwright-python`
- 缺任何阻塞依赖 `doctor` 都会 exit 3 并给可执行 `fix`；没通过就把 `doctor` 原文给用户看，**不要假装装好了，也不要自己编替代方案**

**Windows 控制台编码**：`aatpy.cmd` 启动器已设置 `PYTHONUTF8=1` / `PYTHONIOENCODING=utf-8` / `chcp 65001`，解决 GBK 控制台解码问题；直接用系统 Python 跑 `python -m aatpy` 时请先设 `PYTHONUTF8=1`（PowerShell：`$env:PYTHONUTF8=1`；cmd：`set PYTHONUTF8=1`），否则中文输出可能乱码或解码失败。

## 开工前：先问这 6 个问题（不许跳）

**可选：源码辅助探索（先问这一句）** —— 在开始 recon 前问用户：
「这次要不要启用源码辅助探索？」
- 答「不要」→ 跳过，继续下面 6 问。
- 答「要」→ 再问「前端源码在哪个本地路径？对应哪个分支/commit？」；然后读本技能目录的 `source-explore/SKILL.md`，只读扫描（Vue/AngularJS）生成 `.aat/source-hints.md`，用它缩小 `recon` 的 pages / `--only-text` 候选。**源码只是候选，必须以 recon 为准；不要拿源码直接写断言。**

每接一个测试任务，先问完再动手。答案是这次任务的边界，也是事后审计的依据。

| # | 问什么 | 为什么必须问 |
|---|---|---|
| 1 | **测哪个流程/页面？** 给一个能打开的 URL | 没有目标就没法 recon |
| 2 | **哪个环境？** 测试 / 预发 / 生产 | 决定能不能造数据、能不能跑全量 |
| 3 | **怎么登录？** 给账号，还是你自己在浏览器里登一次 | 登录态拿不到，后面全废 |
| 4 | **哪些必须测、哪些这轮不测？** | "不测"的会写进报告，这是交付闸门的一项 |
| 5 | **什么算通过？** 具体到"看到什么就算对" | 不写期望就是没想清楚，`plan lint` 会拒 |
| 6 | **能造数据吗？** 会不会产生脏数据 / 发通知 / 扣款 | 生产环境尤其要问，别测出事故 |
| 7 | **要不要看测试过程？** 浏览器窗口显示出来，还是后台跑 | 默认后台（更快）；要看就加 `--headed`，问一次记一整个任务 |

**规则**：

- 1 / 3 / 4 / 5 拿不到就先问，**不许自己猜**，猜出来的期望值会把测试变成摆设
- 2 / 6 拿不到按最保守处理：只读、只跑冒烟，并在报告里写明"因为没确认环境，本轮只做了只读验证"
- 第 7 问的答案写进 scope 决策的 `headed`（bool）；`run` 读 `.aat/decisions/` 最新 scope 的 `payload.headed`：优先级 `--headed` > scope `headed` > `--no-ask` > `runner.options.headed` > TTY 询问（非 TTY / `--json` 不问）。scope 是用户答案，压过 `--no-ask`/config；`--no-ask` 仍压过 config，只是不问。**agent 非交互固定 `aatpy run --no-ask`**（scope `headed:true` 仍会开窗）；用户没说就默认后台（headless），别自己开窗口；Node 与 pytest 两执行器都生效（pytest 命令末尾追加 `--headed`）；`smoke --headed` 同样透传
- 问完用一条 scope 决策把它们记下来：把范围写成 JSON（照项目根 `scope.example.json`：url/env/account/scope/notInScope/acceptance/canWriteData/headed 平铺 + rationale ≥20 字），再执行 `aatpy decide --kind scope --file .aat/scope.json --json`；decide 只认 `--file`，没有 `--payload`
- 中途换环境、换范围、换账号，**重新问一遍**并补一条 scope 决策

## 资产目录：跨会话复用（`assets`，v0.9.12 / #146）

- **第 22 命令 `assets`**：
  - `aatpy assets export --to <dir> [--json]`：把当前项目导出为白名单资产包（`README.md`、`_meta.json`、`plan.json`、`.aat/config.json`、`.aat/plan.lock.json`、`.aat/decisions/<scope>.json`、可选 `.aat/sources/{cases,manual,index}.json`、`.aat/facts/*.json`）；**不含**登录态（auth-state/login）、runs/logs/explore/questions/evidence/test-report、截图 PNG、tests/support/node_modules；目标必须不存在或空目录（无 `--force`、不覆盖/不删）；先完整校验再落盘。
  - `aatpy assets verify --from <dir> [--json]`：只读校验（白名单/凭据/摘要/锚点/lock/sources/README）；`aatpy assets import --from <dir> [--into <dir>] [--json]`：导入到空目录/不存在的 `--into`，或仅含 `.aat/logs` 的项目根（保留 logs）；不写 scaffold/tests；写 `README.md` 与 `.aat/assets-meta.json`。
  - `aatpy session new --from-assets <dir> [--name <任务>] [--dir <sessions 根>]`：先完整校验资产再建会话；`--name` 可省（默认资产目录名去 `.assets`）；`--base-url` 与 `--from-assets` 互斥（baseUrl 来自资产 config）；`session.json` 增 `assetSource{assetDir,assetDigest,importedAt,pages}`；写完 `.aat/assets-meta.json` 与 scaffold；**仍需按既有流程 `aatpy login` 获取登录态**（资产不含凭据/登录态）。
- **凭据红线**：允许内容/白名单目录/资产目录出现凭据 → `content.asset-credential`（URL userinfo/敏感 query、`token`/`password`/`cookie`/`authState` 等键、`cookies+origins` 结构、凭据文件名/symlink）；`browser.authState` **导出时剔除 + warning `browser-authState-stripped`**（资产内若仍含则拒）；错误/日志/argv/JSON/README/meta/compare 不回显凭据值或绝对 home；`assets` 的 `--to/--from/--into` 与 `session --from-assets` 在 audit argv 打码。
- **摘要/绑定**：`sha256-manifest-v1`（内容文件排除 README/_meta；config 规范 JSON、其余原样字节）；`_meta.sources` 绑定 `.aat/sources/index.json inputs[].sha256`（`inputs[].path` / `sources[].path` 允许相对路径含 `..`，如 `../../x.xlsx`、`a/../b.xlsx`、`..\\..\\x.xlsx`——来源元数据、绑定靠 sha256，不归一/不改写；仍拒绝对路径 `/…`、`C:…`、UNC `\\…`）；`_meta.pages` 按 facts 锚点 `{id: locator}` 规范 JSON sha256（导出时计算；过滤 facts 按保留锚点、字节不变）；lock 原样带入、保留 `lockedAt`、不重算/不自动 lock；导出要求已有 lock+scope 且 `lock.hash==plan_hash(plan)`；失配 → `content.asset-{digest,anchor,lock}-mismatch`（不自动重绑）；`gen` 对 `.aat/assets-meta.json` 中已有页失配/缺失拦截，不在 meta 的新页允许 fresh；旧会话无 meta 行为不变。
- **来源（provenance）**：`run`（Node/pytest/smoke/pipeline/`--no-log`）写 results additive `provenance{mode:fresh|from-assets|mixed, assetDigest, importedAt, freshReconPages}`；无资产信息=fresh（仍写 provenance）；from-assets 后新增/变化页 → mixed 并列出页；**旧 results 无 provenance 不改写，旧报告 md/html/xlsx/standalone/json 逐字节不变**；新 run 报告增来源行（fresh / from-assets · 资产 sha256:… / mixed · 资产 sha256:… · 新增/变化页：…；覆盖范围声明，非质量标签），`report --json` 增 `provenance`。
- **对比**：`aatpy report --compare <baseRunId>` 读 current（`--run` 或最近）与基准 results，写独立 `test-report/compare.md`；`--json` 增 `comparePath`/`compare`；**默认 summary.html/xlsx/standalone 零变化**；差异不失败（`--check` 仍只看当前 problems）；缺/坏 run → `content.run-not-found`/`content.run-bad-json`；无值 → `usage.bad-value`；只输出状态迁移/汇总/来源/collectError 布尔，不含原始 error/stderr/title/凭据；不传 `--compare` 不写/不删旧 compare.md。
- **错误码**：`content.asset-{missing,invalid,credential,digest-mismatch,anchor-mismatch,lock-mismatch,target-invalid,target-not-empty}`、`content.run-bad-json`、`usage.unknown-subcommand`；复用 `content.plan-missing`/`plan-bad-json`/`scope-missing`/`config-bad`/`content.no-run`/`run-not-found`。
- **新鲜度提示（v0.9.15 / #168）**：`plan lock` 同时记被引用锚点摘要（`anchorDigest`/`anchorCount`，`hash` 仍只算 plan）；recon 重采后 locator 变 → `plan lint` 报 plan 级 `anchor.stale`、`gen` 报 `content.anchor-stale`（写生成物前拦、`--dry-run` 同样）→ 确认后重新 `plan lock` 刷新摘要（**不会被卡死**）；改 Excel 后未重新 ingest → `ingest` 提示 `Excel 已变更，请重新 ingest`；已有资产会话（有 `.aat/assets-meta.json`）里 index 与 sources 不一致 → `gen` 提示 `资产/plan 可能过期，重新导出资产`（均**非阻断**、exit 0、不新增 flag）；`assets verify` 只做自洽校验（JSON `freshness:"not-checked"`），不对比线上页面、不读取源 Excel、不检测过期；旧 lock 无字段 / 旧 facts 缺字段照常；D `--require-fresh` 闸门不做。
- **延后**：多环境 `--env`、页面指纹、压缩/大产物、截图入资产、稳定派生 anchor ID、compare 进 HTML/xlsx；D `--require-fresh` 闸门；O4/默认不开窗、#141 prepare-lite 不做。

## 目录命名：一开始就用 session new，不要自己 mkdir

**每个任务一个会话目录**，名字必须是 `<YYYYMMDD-HHMMSS>-<任务名>`，放在 `sessions/` 下：

```bash
aatpy session new --name 查询冒烟 --base-url http://test-vclmop-www.dev.veh   # → sessions/20261214-161530-查询冒烟
aatpy session new --name 查询冒烟 --profile batch-smoke   # 批量冒烟：runner.options.tracing="off" + workers=1（避开 safe-delete 假红）
cd sessions/20261214-161530-查询冒烟
```

`--base-url` 会把 `.aat/config.json` 的 `baseUrl` 直接写好（不给就是模板默认 `127.0.0.1:4173`，记得改）。

新工程默认已是安全档：`init` / `session new` 不传 `--profile` 也写出 `runner.options.tracing="off"` + `workers=1`（全平台统一，避开本机 safe-delete 钩子的 trace 清理假红；代价是慢、失败无 trace，`aatpy run --trace retain-on-failure` 是 opt-in 回 trace）。`--profile batch-smoke` 兼容保留，与默认等价（仍写 profile 字段与文案）。只认 `batch-smoke`（大小写敏感）；非法/缺值 → `usage.bad-value`（exit 2，不建目录）；`--profile` 不能与 `--from-assets` 同用，`session adopt` 不支持 `--profile`（均 `usage.bad-value`）。老 config（`options:{}` 或无该键）不自动改，仍按旧默认（`retain-on-failure`）；`run` 命中 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` / `Tearing down … exceeded` 时给 `提示：` + fix（改 config → gen → run），`triage` 的 teardown-timeout why 也补了修法；`doctor` 不探测 safe-delete。

**不要**自己 `mkdir vclmop-smoke-20261214` 然后在里面 `init`——名字不符合约定、也不在
`sessions/` 下，之后分不清是哪次会话。

已经建好了（名字不规范）？一条命令规整：

```bash
aatpy session adopt --name 查询冒烟    # 把当前目录改名并挪进 sessions/
```

`init` 只在**已有工程**里用；新任务从 `session new` 开始。

## 标准流程

1. `doctor` —— 环境体检，exit 3 = 硬停
2. **拿到 Excel 就走这条**：`aatpy ingest --source <目录> --probe` → 确认列 → `aatpy ingest --source <目录>`
   - **只导/只探一个文件**：`aatpy ingest --source path/to/one.xlsx [--probe]`（单文件模式不扫兄弟文件；**不提供 `--file`**，传了报 `usage.unknown-flag`）
   - **只导某张 sheet**：`aatpy ingest --source <dir> --sheet 用例`（可逗号分隔；`--probe --sheet` 同）。说明/备注类 sheet 不会被当用例表（表头须含 `id`/`title` 类列且是短词）
   - 未识别列（如「通过标准」「二级菜单（功能名）」）每行非空值保留在 `cases[].unmappedValues`；`--probe` 的 `unmappedSamples` 给每列最多 3 个样本
3. `plan draft` —— 把 `cases.json` 变成 `plan.draft.json`（映射标题/优先级/分类 + **从 expected 抽断言草案**：url/minRows/contains/notContains；**不猜锚点**；仍 `draft:true`，要人确认；**抽到 minRows 且原文没提「暂无数据」→ 紧跟 minRows 自动补 `notContains "暂无数据"`**（原文提到不补/不重复；空态文案不同就改/删；`plan fill` 会重写 assert，要保留 draft 断言数组就按标准流程手工补 steps/锚点））
4. 照 `.aat/sources/cases.json` 里同 `sourceKey` 的"步骤/预期"，逐条补 `steps` 与 `assert`，
   再 `recon --url <url>` 取锚点、删掉 `draft` 标记
   （草稿不补完 `plan lint` 会报 `case.draft`，冻结不了清单——故意的）
   - `assert` 可以是单对象或**非空数组**（按顺序渲染）；`contains` / `notContains` 无锚点断言正文；`custom` 需 `language`（`python` 默认 / `js` 仅 Node，同一 plan 不能混用）+ case 级 `needsHumanReview: true`
   - **探查型 / 单条 plan 也要写齐 `notCovered`（0.10.1 / #215 P1）**：`coverage.category` 不放松；类别词表 7 类（`render` `search` `paging` `boundary` `validation` `permission` `flow`），单条 `render` 用例时也要把剩下 6 类逐条写进去（`what` 用类别词或中文同义词，`reason` 写「探查」/「本轮不做」），如 `"notCovered":[{"what":"search","reason":"探查"},{"what":"paging","reason":"探查"},{"what":"boundary","reason":"探查"},{"what":"validation","reason":"探查"},{"what":"permission","reason":"探查"},{"what":"flow","reason":"探查"}]`；没有 `render` 用例就连 `render` 一起写
5. `plan lint` → `plan lock`（冻结前必须已记录开工 6 问的 scope 决策；lint 报 `anchor.stale` 时确认新 facts 还对得上 plan，再重新 `plan lock` 刷新锚点摘要即可，不会卡死）
6. `pipeline` —— 一条命令跑完 `gen → verify → run → [triage] → report --html`（`--smoke` 只跑 P0）
   - 跑之前会探活 `baseUrl`：站点连不上直接 exit 3，**不会白跑一轮**
7. `run` —— 执行（默认按 `runner.kind`：Node 执行器需要 Node + `@playwright/test`（离线包随包 node/）；`--driver pytest` 强制 Python 执行器、`--driver node` 强制 Node 执行器——只覆盖本次执行器，不重新生成用例，配对使用 `runner.kind` 生成物；pytest 栈需要 `pip install -r requirements-pytest.txt`（离线包随带 wheels/install-python.cmd；默认 Node 栈不需要））
8. 有失败：`triage` 给候选，你 `decide --kind triage` 定性
9. `report --html --check` —— 报告 + 交付闸门
   - 交付/分享可加：`--xlsx`（report.xlsx：汇总/用例明细/失败归因/覆盖/证据索引）、`--standalone`（report-share.html：单文件分享版，截图 base64 内嵌；**外发前人工审**）；`--html` 的 report.html 已带灯箱预览（点图放大、←→、ESC/遮罩关）

### 断言词表（`assert.type`；`assert` 可为单对象或非空数组）

<!-- AATPY:ASSERTS -->
`visible` `hidden` `text` `count` `rowCount` `minRows` `value` `url` `contains` `notContains` `custom` `inputValueContains`
<!-- /AATPY:ASSERTS -->

- 有锚点：`visible` `hidden` `text` `count` `rowCount` `value`；无锚点：`url` `contains` `notContains` `custom` `minRows` `inputValueContains`
- **新增 `inputValueContains`（v0.9.19 / #189）**：无锚点、`expected` 非空字符串；整页所有 `input`/`textarea`/`select`（含隐藏/disabled，不按可见性过滤）的 DOM `.value` 任一包含 `expected`（区分大小写子串）即通过；Node 用 `expect.poll`、pytest 用 `page.wait_for_function`，固定 5000ms 自动等待；不接受 `anchorId`（给了报 `assert.inputValueContains`）/`nth`。input 的 value 不是文本节点，`contains` 看不到，要用它；`contains` 旧语义不变；失败只回显 expected，不回显页面值。
- **`steps[].force`（#192，仅 click）**：opt-in 布尔，默认 false；`"force": true` → Node `.click({ force: true })`（有 timeout 时 `{ timeout: N, force: true }`）/ pytest `.click(force=True)`（有 timeout 时 `timeout=N, force=True`）。跳过 Playwright 全部 actionability，可能误点；先看 #187 的遮挡诊断再用。lint `step.force`（非 bool / 非 click 违规）。**没有 `steps[].waitStable`**（Playwright 无只跳 stable 的 API；lint 拒绝并指引 force）；无字段旧输出逐字节不变。
- **同名锚点 `nth`（v0.9.19 / #189，1-based）**：`steps[].nth`（仅 fill/click/select/check/upload/hover 且必须带 anchorId）/ `asserts[].nth`（仅 visible/hidden/text/value）；渲染为 `.nth(n-1)`。`count`/`rowCount` 是整组计数，不接受 nth。例：`getByRole('button', {name:'带入'})` 命中多个 → `"nth": 2` 取第 2 个。不改 `anchor.id`/`anchorDigest`/lock 语义（字段进 plan_hash，改后需 `aatpy plan lock`）。facts 的 anchor 带 `matchCount`（#194，dedupe 前同 locator 候选数）可先看它决定 nth。
- **用例超时 `cases[].timeoutMs`（v0.9.19 / #189）**：1..3600000 整数毫秒；Node 在该 test 的 `try` 之前生成 `test.setTimeout(ms);`。优先级：`cases[].timeoutMs` > `run --timeout` > `runner.options.timeout` > Playwright 30s 默认；`steps[].timeout` 是动作级、可能先触发。pytest 栈不支持：gen 直接报 `content.assert-unsupported`（不再 warning 后忽略；慢步骤用 `steps[].timeout`，或改 `runner.kind` 为 `playwright-node`）。
- **深链上下文 `preSteps` / `storage`（#191，Node-only，旧两步 goto 仍可用）**：若直接深链打开弹窗为空，页面可能依赖上一路由写入的 localStorage。声明式写法：`"preSteps":[{"action":"goto","value":"/<业务页>"}]`（复用 steps 形状、无新动作；不插 shot，正常 steps 仍从 1 起）与 `"storage":{"localStorage":{"<键>":{"env":"AAT_TRANSFER_DATA"}},"sessionStorage":{...},"origin":"http://127.0.0.1:4173"}`（可选 `origin` 默认取 `baseUrl` 的 origin；`storage` 至少含一个 store 键；origin 经 `urlsplit` 校验/归一：拒 userinfo、校验端口、去默认端口、保 IPv6 方括号；值只从环境变量读，禁止字面值，生成物不含 secret；缺失环境变量显式失败）。生成 `page.addInitScript`（按 origin 限定）在页面脚本前写回，再执行 `preSteps`，最后正常 `steps`；`schemaVersion` 不变，字段进 `plan_hash`，改后需 `aatpy plan lock`。**trace 边界（M4）**：含 `storage` 的 plan 在 gen 强制 `trace: "off"`、`run` 强制 `--trace=off`（含显式 `--trace on`），避免 env 值随 `addInitScript` 参数写入 `trace.zip`。pytest 栈不支持：gen 报 `content.assert-unsupported`。
- **无锚点快路径（O3）**：断言 `url` / `contains` / `notContains` / `minRows` / `custom` / `inputValueContains` 和动作 `goto` / `waitForResponse` **不需要锚点**；只有当 **case 的全部步骤与断言都无锚点** 时才可以 0 次 `recon`（直接 `plan lint`/`lock`→`gen`→`run`）；任一 `visible`/`hidden`/`text`/`count`/`rowCount`/`value`/`click`/`fill`/`select`/`check`/`press`/`upload`/`hover` 等需要 `anchorId` 时仍必须先 recon；`smoke --pages pages.json` 适合无 plan 的批量页面冒烟（`[{"title":"派工人员","url":"/#/personManage"}]`），也支持带 `targets` 的批量 recon；本工具**不会自动跳过 recon**，只是文档化的快路径
- `minRows`：`{"type":"minRows","expected":1}` = 表格至少 1 行**数据**（v0.9.16 起只数数据行：`table tbody tr` 排除 `.ant-table-placeholder` / `.ant-table-measure-row` / `.el-table__empty-row` / `.v-data-table__empty-wrapper` 与单格 `td[colspan]` 行；`rowCount` 不变；单格 colspan 合法数据行 / 未知组件多格空态用 `custom`）；第 N 个过滤后数据行可见、自动等待——别再写 custom 轮询；**等待型断言（minRows / 轮询 custom）放 assert 数组最前**，`notContains「暂无数据」` 放后面（数组按顺序执行，v0.9.11）
- `contains` / `notContains`：`expected` 必须是非空字符串（页面正文文本）
- `custom`：`snippet` 非空；`language: "python"`（默认，Python 执行器）或 `"js"`（Node 执行器）；同一个 plan 里只能用一种语言（混用报 `assert.custom-language`）；case 必须标 `needsHumanReview: true`；`custom` 不再强制 `anchorId`
- **别过度依赖 `custom`（0.10.1 / #215 P1）**：优先用 `recon` 锚点 + 内置断言（`visible`/`text`/`url`/`contains`/`minRows`/`inputValueContains` 等）；`custom` 只用于接口对比、复杂流程等内置能力覆盖不了的校验。**不许为过测试弱化断言**。
- **custom（Node 栈）可用能力（v0.9.19 docs）**：`language:"js"` 片段在 test 函数体内执行，可用 `require('fs')` 等 Node 内置模块（不是任意 npm 包，不加依赖）、`page.request.get(...)` 做接口层断言、`test.setTimeout(ms)` 调该用例超时（优先用 `cases[].timeoutMs`）、`page.locator(...).click({ force: true })`（`force:true` 跳过可操作性等待；可能点到被遮挡元素，慎用）、generated spec 已 `import { test, expect, shot }`，可 `await shot(page, 'CASE-01', 102, '说明')` 中间截图（99/100/101 是自动截图保留号，102+ 可用）。限制：仅 Node 栈（`language:"js"`）；Python 栈 `language:"python"` 不能照搬 Node API；不保证任意 page API/自定义 fixture；片段错误会让用例失败；不绕过 verify 禁词。
- 旧 plan（单对象、`custom` 不写 `language`）继续有效且 `plan_hash` 不变

### 步骤动作词表（`steps[].action`）

<!-- AATPY:ACTIONS -->
`goto` `fill` `click` `select` `check` `press` `upload` `waitForResponse` `hover`
<!-- /AATPY:ACTIONS -->

## 公司机被应用控制拦 `greenlet` 时

`doctor` 里 `browser-driver` 报"原生扩展被应用控制策略拦截" → 那是 Playwright Python 栈需要的 greenlet 被拦。
新建工程默认就是 Node 栈：`browser.driver=cli` + `runner.kind=playwright-node`（都不需要 greenlet；离线包随包 node/）。
老工程检查 `.aat/config.json`：`browser.driver` 要是 `cli`、`runner.kind` 要是 `playwright-node`；
`browser.cli` 默认 `npx -y @playwright/cli`；随包/离线环境由 `AATPY_NODE` 指向 `node_modules`（离线包/启动器写入，`vendored_cli()` 优先用 `<AATPY_NODE>/@playwright/cli/playwright-cli.js`），**不会自动改 `browser.cli`**；非随包环境才需 Node/npx 或显式把 `browser.cli` 配成本机已装路径。
只有坚持 Python 栈（`runner.kind=pytest`）时才需要 `requirements-pytest.txt` 的依赖：离线包随带 13 个 win_amd64 wheels，需离线 Python 栈时运行包根 `install-python.cmd`（默认 Node 栈不需要；联网环境也可 `pip install -r requirements-pytest.txt`），
公司机被拦时把包根 `IT-WHITELIST.md` 给 IT 按哈希放行 —— 但改走 Node 栈不需要 IT 动作。

## 卡住时的替代路径（别自己写脚本）

工具的价值在于**证据与报告**，不是每一步都必须走完整流程。哪一步走不通，按下面换路，
**不要临时写 JS/Python 脚本绕过工具**——那样产出进不了报告，下次也没法复用。
也**不要手工调 `@playwright/cli`**（`open` / `dialog-dismiss` / `state-save` 都已封装进命令）；
页面 DOM 信息只用 `aatpy recon` / `do snapshot` / `do shot` 取证，**不要用 chrome-devtools 等外部浏览器 MCP 工具**。

| 卡在哪 | 换成 |
|---|---|
| 需要登录（验证码/扫码） | `aatpy login --url <登录页> --session login --user <账号> --password-env <VAR> --save auth-state.json`：**selector 可省略，登录页表单自动识别**（识别不到再补 `--user-selector '#user'` 等）；截验证码并以 exit 4 抛出 `human.captcha-required` + 图片路径；**你是多模态模型：直接读图**，然后 `aatpy login --session login --captcha <答案> --save auth-state.json` 同会话续跑（不重开，验证码不变）；密码用 `--password-env` / `--password-stdin` |
| 页面有弹窗挡住 | `aatpy do dialog dismiss --session <名>`（或 `do dialog accept`） |
| 会话好像断了（`browser is not open`） | `aatpy do attach --url <url> --session <名>` 重新打开，或 `aatpy do goto <url>`；错误不会丢会话 |
| 探不到登录后页面 | CLI 驱动：`aatpy recon --url <url> --session <名>`（复用已登录会话）或 `--auth-state auth-state.json`；pytest 驱动：`aatpy recon --url <url> --auth-state auth-state.json`（或 config `browser.authState`；`--session` 仅 CLI；坏/缺文件分别报 `env.auth-state-bad` / `env.auth-state-missing`） |
| 报 `strict mode violation: locator resolved to N elements` | recon 对 `role + name` 的锚点**默认 `exact: true`**（v0.9.10；隐藏菜单项「诉讼查询」这类不在锚点里的同名也挡得住）——重新 recon 生成事实卡即可；**name 完全相同的重复元素** dedupe 后仍会命中多个（exact 救不了）→ 换更具体的锚点，或用 `exact: true` 的 custom 步骤（写进 plan，别手改生成物） |
| 8 条全红、error 是 `Tearing down "context" exceeded…` / `[safe-delete] …` | 先看断言前截图（断言其实过了）：本机 safe-delete 钩子在 context 关闭时清 trace 临时文件被拦。新工程默认已是安全档（`tracing="off"` + `workers=1`）；老工程按 `run` 的 `提示：` 做：把 `.aat/config.json` 的 `runner.options` 设为 `"tracing": "off"` + `"workers": 1` → `aatpy gen` → `aatpy run`（也可本轮直接 `aatpy run --trace off --workers 1` 重跑，不改 config）；**别手改 `playwright.config.ts`**（下次 gen 覆盖）；`doctor` 不探测 safe-delete |
| Windows 新会话 run 崩 WinError 448 / node_modules 异常 | 0.10.1 已修：Windows 不再建 junction，改 copytree（坏 junction 会清掉重做；probe `is_file` 的 OSError 也兜底）。先 `aatpy version` 确认 ≥0.10.1；旧版别手改工具（硬规则 0），升级/重装；新建会话最稳：`session new` → `login` → `recon` → `gen` → `run` |
| 只想点一下看看 | `aatpy do click "查询" --session <名>` / `do snapshot` / `do shot`，证据落 `.aat/explore/`（v0.9.10：click 精确+可见优先、找不到给候选；fill 多命中给候选、readonly 有提示；`--timeout <秒>` 可缩等待） |
| 就是要跑一批页面 | `aatpy smoke --pages pages.json`（`[{"title":"派工人员","url":"/#/personManage"}]`）；要批量取锚点用 `aatpy recon --from-pages pages.json --session login`（推荐带已登录会话；可加 `--only-text "查询,新增"`；auto dismiss 是兜底） |
| 没有 plan 但要结果 | 用 `smoke`；它自己生成清单、冻结、跑、出报告 |

`aatpy do` 是探索用的**原语**：不冻结清单、不出报告，只做动作 + 留证据。
探索清楚了再去写 plan——这才是两条腿。

## 拿不准的锚点：带截图问人，不许猜

`plan fill` 补不上的锚点会写进 `.aat/questions/questions.json`，并**画好标注图**
（`.aat/questions/<CASE>-NN.png`：候选元素红框编号）。

你要做的：

1. 打开问题清单，把有图的那几条**连同图片一起**发给用户
2. 问法示例：*"CASE-02 的「查询」页面上有两个同名按钮，截图里 1 和 2，点哪个？"*
3. 用户答编号后，按候选的 `anchorId` 把它填进 `plan.json`，再 `plan lint` → `plan lock`

**不许**在同名/近似的情况下自己挑一个——选错了测试照样绿，但测的是另一个按钮。
没有候选的（`anchor-missing`）就照原文问："页面上的「导出报表」在哪一层？"，
必要时让对方截图标位置。

详见本目录的 `USAGE.md`。
"""


def _asset_sources(root: Path) -> list[tuple[Path, str]]:
    """要随包复制的清单/文档：源路径 → 目标文件名。

    包括 `requirements-pytest.txt`：SKILL/doctor/gen/recon 的 fix 会引用它，
    安装后的技能目录必须真有这个文件（R3）。
    """
    requirements = root / "requirements.txt"
    if not requirements.is_file():
        raise content("找不到依赖清单 requirements.txt", code="content.source-missing",
                      fix="在仓库根目录跑 install；或确认 skill 目录里有 requirements.txt")
    req_pytest = root / "requirements-pytest.txt"
    if not req_pytest.is_file():
        raise content("找不到 Python 执行器依赖清单 requirements-pytest.txt", code="content.source-missing",
                      fix="在仓库根目录跑 install；或确认 skill 目录/离线包根目录里有 requirements-pytest.txt")
    usage = next((p for p in (root / "docs" / "09-USAGE.md", root / "USAGE.md") if p.is_file()), None)
    if usage is None:
        raise content("找不到使用说明（docs/09-USAGE.md 或 USAGE.md）", code="content.source-missing",
                      fix="在仓库根目录跑 install；或确认 skill 目录里有 USAGE.md")
    out = [(requirements, "requirements.txt"), (req_pytest, "requirements-pytest.txt"),
           (usage, "USAGE.md")]
    # 数据契约：AI 要自己拼 results.json / plan.json 时得看得到结构，否则只能翻源码
    for src_name, dst_name in (("03-DATA-MODEL.md", "DATA-MODEL.md"),
                               ("02-CLI-CONTRACT.md", "CLI-CONTRACT.md")):
        # 两种来源：仓库里在 docs/ 下；解压后的离线包里就在根目录
        doc = next((p for p in (root / "docs" / src_name, root / dst_name) if p.is_file()), None)
        if doc is not None:
            out.append((doc, dst_name))
    return out


LAUNCHER_SH = """#!/bin/sh
# 由 aatpy install 生成：优先用技能目录自带的 .venv
DIR=$(cd "$(dirname "$0")" && pwd)
if [ -x "$DIR/.venv/bin/python" ]; then
  PYTHONPATH="$DIR" exec "$DIR/.venv/bin/python" -m aatpy "$@"
fi
PYTHONPATH="$DIR" exec python3 -m aatpy "$@"
"""

LAUNCHER_CMD = """@echo off
setlocal
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
rem Mode file written by install: picks interpreter and bundled Node deps
if exist "%~dp0aatpy-mode.cmd" call "%~dp0aatpy-mode.cmd"

rem Probe each interpreter first: app control can block its exe (4551), so skip it
rem Do NOT write `exit /b %errorlevel%` inside an if (...) block: %errorlevel% is expanded
rem at parse time (always 0) and swallows the exit code; use goto + top-level exit instead.
if defined AATPY_DEPS (
  set "PYTHONPATH=%~dp0;%AATPY_DEPS%;%PYTHONPATH%"
  python -c "import sys" >nul 2>nul
  if not errorlevel 1 goto aatpy_run_deps
)
if defined AATPY_PY (
  "%AATPY_PY%" -c "import sys" >nul 2>nul
  if not errorlevel 1 goto aatpy_run_py
)
if exist "%~dp0.venv\\Scripts\\python.exe" (
  "%~dp0.venv\\Scripts\\python.exe" -c "import sys" >nul 2>nul
  if not errorlevel 1 goto aatpy_run_venv
)
python -m aatpy %*
exit /b %errorlevel%

:aatpy_run_deps
python -m aatpy %*
exit /b %errorlevel%

:aatpy_run_py
"%AATPY_PY%" -m aatpy %*
exit /b %errorlevel%

:aatpy_run_venv
"%~dp0.venv\\Scripts\\python.exe" -m aatpy %*
exit /b %errorlevel%
"""


def write_launchers(dest: Path) -> list[str]:
    for name in LAUNCHER_NAMES:
        (dest / name).write_text(LAUNCHER_SH if name.endswith(".sh") else LAUNCHER_CMD, encoding="utf-8", newline="\r\n" if name.endswith(".cmd") else None)
        if name.endswith(".sh"): (dest / name).chmod(0o755)
    return list(LAUNCHER_NAMES)


def run(ctx):
    flags = ctx["flags"]
    pick = "dsh" if flags.get("dsh") else "codebuddy" if flags.get("codebuddy") else None
    root = TARGETS[pick] if pick else (Path(flags["to"]).resolve() if flags.get("to") else None)
    if not root:
        raise usage("要装到哪里？", code="usage.target-required",
                    fix="aatpy install --dsh 或 --codebuddy，或 --to <skills 目录>")

    dest = root / (flags.get("name") or "aatpy")
    if dest.exists() and not flags.get("force"):
        raise content(f"已存在：{dest}", code="content.already-installed",
                      fix="要覆盖加 --force；保留旧版就直接用")

    source_root = Path(__file__).resolve().parents[3]
    src = source_root / "aatpy"   # aatpy/cli/commands/install.py → aatpy/
    if not src.is_dir():
        raise content("找不到 aatpy 源码目录", code="content.source-missing", fix="在仓库里跑这条命令")
    assets_to_copy = _asset_sources(source_root)   # 先校验，别装了一半才发现缺文件

    dest.mkdir(parents=True, exist_ok=True)
    # 只替换我们自己写的内容：保留 .venv 这类环境产物（重建它要联网装依赖）
    same_place = _same(src, dest / "aatpy")
    if (dest / "aatpy").exists() and not same_place:
        shutil.rmtree(dest / "aatpy")
    # 包必须放在 dest/aatpy 下，`python -m aatpy` 才 import 得到
    # 原地安装（源=目标）时绝不能删了再拷：删完 src 就没了 → No module named aatpy
    if not same_place:
        shutil.copytree(src, dest / "aatpy", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # SKILL.md 会引用 requirements.txt / requirements-pytest.txt 与 USAGE.md：必需资产必须真在目标目录里
    assets = []
    for asset_src, asset_name in assets_to_copy:
        if not _same(asset_src, dest / asset_name):
            shutil.copy2(asset_src, dest / asset_name)
        assets.append(asset_name)
    # 工具自身文件的哈希清单：如果目标机上被 AI 手工改过，status 能报出来
    import hashlib as _hashlib
    manifest = {}
    for f in (dest / "aatpy").rglob("*.py"):
        manifest[str(f.relative_to(dest))] = _hashlib.sha256(f.read_bytes()).hexdigest()
    (dest / "aatpy" / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (dest / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
    # 可选辅助技能：源码辅助探索（主 SKILL 在用户同意后才引用）
    aux_src = src / "templates" / "source-explore" / "SKILL.md"
    if aux_src.is_file():
        aux_dest = dest / "source-explore" / "SKILL.md"
        aux_dest.parent.mkdir(parents=True, exist_ok=True)
        if not _same(aux_src, aux_dest):
            shutil.copy2(aux_src, aux_dest)
        assets.append("source-explore/SKILL.md")
    assets += write_launchers(dest)

    # 随包 Node 依赖：有就整目录带过去，技能目录才真自包含（run 需要 @playwright/test）
    node_src = source_root / "node" / "node_modules"
    copied_node = False
    if node_src.is_dir():
        node_dst = dest / "node" / "node_modules"
        if _same(node_src, node_dst):
            copied_node = True
        else:
            if node_dst.exists():
                shutil.rmtree(node_dst)
            node_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(node_src, node_dst, symlinks=False,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.map", "*.md"))
            copied_node = True
    # .deps（系统 Python 模式装的依赖）：有就一起带，技能目录才算自包含
    deps_src = source_root / ".deps"
    copied_deps = False
    if deps_src.is_dir() and any(deps_src.iterdir()):
        deps_dst = dest / ".deps"
        if _same(deps_src, deps_dst):
            copied_deps = True
        else:
            if deps_dst.exists():
                shutil.rmtree(deps_dst)
            shutil.copytree(deps_src, deps_dst, symlinks=False,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            copied_deps = True



    copied_venv = False
    if flags.get("with-venv"):
        src_venv = source_root / ".venv"
        if not src_venv.is_dir():
            raise content("找不到 .venv，无法随包复制", code="content.venv-missing",
                          fix="先跑 install.cmd 建好 .venv（或 python -m venv .venv；Python 执行器依赖见 requirements-pytest.txt；离线包可运行包根 install-python.cmd，联网环境可 pip install -r requirements-pytest.txt）")
        dst_venv = dest / ".venv"
        if not _same(src_venv, dst_venv):
            if dst_venv.exists():
                shutil.rmtree(dst_venv)
            # 复制运行环境：目标机装不了依赖时，这一步让技能目录真正开箱可用
            shutil.copytree(src_venv, dst_venv, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        copied_venv = True

    # 模式文件用 %~dp0 字面量：拷走后仍相对技能目录，不会指向临时解压目录
    mode = ["@echo off"]
    if copied_deps:
        mode.append('set "AATPY_DEPS=%~dp0.deps"')
    if copied_venv:
        mode.append('set "AATPY_PY=%~dp0.venv\\Scripts\\python.exe"')
    if copied_node:
        mode.append('set "AATPY_NODE=%~dp0node\\node_modules"')
    (dest / "aatpy-mode.cmd").write_text("\r\n".join(mode) + "\r\n", encoding="utf-8", newline="")
    assets.append("aatpy-mode.cmd")

    return {"data": {"dest": str(dest), "files": len(list((dest / "aatpy").rglob("*.py"))),
                     "assets": assets, "venv": copied_venv, "node": copied_node,
                     "deps": copied_deps},
            "exitCode": EXIT["OK"]}


def render(d):
    lines = [f"已安装：{d['dest']}", f"  aatpy/*.py：{d['files']}",
             f"  资源：{', '.join(d.get('assets') or [])}"]
    if d.get("venv"):
        lines.append("  运行环境：已随包复制 .venv（技能目录自包含）")
    if d.get("node"):
        lines.append("  Node 依赖：已随包复制 node/node_modules（离线跑用例够用）")
    if d.get("deps"):
        lines.append("  Python 依赖：已随包复制 .deps（系统 Python 模式）")
    lines += ["", "用法（技能目录自带启动器，不用记 python 路径）：",
              f"  Windows      {d['dest']}\\aatpy.cmd <command>",
              f"  macOS/Linux  {d['dest']}/aatpy.sh <command>"]
    if not d.get("venv"):
        lines.append("  （默认 Node 栈：随技能目录/离线包的 node/ 跑用例，核心零依赖；"
                     "没有 .venv 时退回系统 python3；Python 执行器可选：pip install -r requirements-pytest.txt"
                     "（离线包随带 13 个 win_amd64 wheels，可运行包根 install-python.cmd；默认 Node 栈不需要；联网环境可 pip install -r requirements-pytest.txt）；加 --with-venv 可把当前 .venv 一起复制）")
    return "\n".join(lines)


# 启动器名称的唯一代码常量（N6：check_drift 的 INSTALL_ASSET_MAP 从这里取 install 实际；
# 放在文件末尾以保持既有行号引用（如 install.py:448）不漂移）
LAUNCHER_NAMES = ("aatpy.sh", "aatpy.cmd")
