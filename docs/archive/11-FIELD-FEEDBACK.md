# 11 · 公司机实测反馈（v0.7.0）与 v0.9.2 处置状态

> 来源：公司机上那一轮真实重跑（8 条查询用例）。**用例没跑成**（pipeline 两次被取消），
> 下面的问题按性质分四类。每条后面标了我们的处置状态（v0.9.2 起全部落地；历史记录保留原文）。
> 2026-12-14 更新：P0/P1/P2 剩余项与四项共同问题设计已在 v0.9.2 实现，见文末「七、v0.9.2 处置对照」。

## 一、工具 bug（6 条）

| # | 问题 | 现象 | 处置 |
|---|---|---|---|
| 1 | **GBK 解码崩溃** | `clidriver._run` 的 `subprocess.run(text=True)` 没指定 encoding；Windows 走 cp936，读 CLI 的 UTF-8 中文输出抛 `UnicodeDecodeError`，随后 `'NoneType' has no attribute 'strip'`。**recon/do/login/smoke 全中招** | ✅ v0.7.2：所有子进程显式 `utf-8, errors=replace`；测试遍历 `aatpy/` 防回退 |
| 2 | **doctor 全绿但实际跑不起来** | 只验 `pytest` 在不在，没验 `pytest-json-report`；Python runner 的 `--json-report` 一跑必挂 | ✅ v0.9.2：doctor 按 `runner.kind` × `browser.driver` 矩阵校验（缺件 exit 3 + 可执行 fix） |
| 3 | **站点 alert 挡住操作** | 登录页弹"系统有新版本可用"，`run-code`/`screenshot` 都被 block；`aatpy do` 没有 dialog 动作 | ✅ v0.9.2：`do dialog dismiss` / `do dialog accept`（映射 `dialog-dismiss` / `dialog-accept`，失败不吞）；v0.8.0 的 `open` 自动 dismiss 保留 |
| 4 | **会话异常退出被关闭** | `recon`/`do` 出错退出时关浏览器，下一步 `dialog-dismiss` 报 `browser is not open`，只能手工 `open` 重建 | ✅ v0.9.2：`recon`/`do`/`login` 成功与失败都不隐式 close；命名会话 `--session` 跨命令续用；`do attach` 恢复、`do close` 收尾（不新增 `session attach`） |
| 5 | **复合断言做不了** | 单用例只能挂一个 `assert`；`custom` 在 Node 执行器里不支持（Python 代码），而 Python runner 缺依赖 → 三项通过标准只能自动测 URL，正文靠人工核对 | ✅ v0.9.2：`assert` 单对象或数组；Node 支持 `custom.language="js"`；新增无锚点 `contains` / `notContains`（旧 plan 兼容、hash 不变） |
| 6 | **文档缺失** | 技能说明声称本目录带「数据模型」「命令行契约」两份文档，实际包里没有 → 只能读源码猜格式 | ✅ v0.7.1：打包带上两份文档 + `check_install` 必备清单 |

另：`--help` 会真执行（`plan --help` 报 missing、`triage --help` 崩）→ ✅ v0.8.0 修掉；
审计日志记明文 `--password` → ✅ v0.7.2 打码；包内启动器缺 UTF-8 → ✅ v0.8.0 补上；
Node 的 test-results 堆积被 safe-delete 拦 → ✅ v0.8.0 每轮 `--output=<run>/`。

## 二、卡点（环境/人工）

| # | 卡点 | 说明 |
|---|---|---|
| 1 | 验证码往返慢 | 截图 → 读图 → 等密码 → 时效重截，多一轮。**建议一次人工登录后长期复用 auth-state**。v0.9.2：验证码三件套 + `question.json` 续跑（不重开页面）+ `login --save-only` 可从已登录会话单独保存 |
| 2 | `ingest --probe` 扫全目录 | 旧用例也被列出来；要只导 8 条只能手工复制到 `_source`。**建议支持 `--file` 指定单文件** → v0.9.2 决定不新增 `--file`：用既有 `--source <单个文件>`（`--probe`/`ingest` 都只处理该文件），文档/SKILL/测试已补齐 |
| 3 | 登录链无法剪切 | 验证码动态 + 密码不落盘 + 该站点 `storageState` 刷新即失效 → 登录与执行必须在同一个浏览器会话连续完成。v0.9.2：同一 `--session` 连续完成 login（续跑）→ recon → do；`run`/`smoke` 仍经 `auth-state.json` 交接（见 docs/04 边界） |

## 三、AI 脱离 skill 的 6 处（自述）

> 它自己说：技能说明三条硬规则（不许改工具、不许写一次性脚本、plan/scope 需人确认）
> 加上工具的能力缺口，让"纯用 skill 命令完成任务"在多个点变得不可能。
> 原则是"能不改文件就不改，能不写脚本就不写，只用底层现成 CLI 原语顶上，并说明"。

| # | 脱离点 | 工具缺口 |
|---|---|---|
| 1 | 手工 `dialog-dismiss` 处理 alert | `do` 没有 dialog 动作；`recon`/`login` 遇 modal 直接抛错 → ✅ `do dialog dismiss\|accept` |
| 2 | 手工 `open` 保持浏览器会话 | 没有 `keep-open`/`session attach`；每次命令"开→做→关"，跨命令状态留不住 → ✅ 默认会话 `default` keep-open + `--session` / `browser.cliSession` + `do attach`/`do close` |
| 3 | 手工填账号密码 + 点登录 | `login` 的续跑分支只填验证码、不填账号密码；`login` 会重新 open 再次触发 alert → ✅ 续跑不 open，按需补填账号/密码；`--password-env`/`--password-stdin` |
| 4 | 手工 `state-save` 保存登录态 | `login` 没走成，内置 save_state 自然没执行；无独立的 `login --save-only` → ✅ `login --save-only`（从已开会话保存） |
| 5 | 手工用 Python 读原始 Excel | `ingest` 只映射 id/title/module/expected；**「通过标准」「二级菜单（功能名）」两列进了 unmapped 就被丢掉**（只保留列名，不保留单元格值） → ✅ `cases[].unmappedValues` 保留每行非空值；`probe` 增 `unmappedSamples` |
| 6 | 设 `PYTHONUTF8=1` 环境变量 | 技能说明讲了 driver 切换，但没提 GBK 解码问题 → ✅ v0.9.2 内嵌技能说明补 GBK / `PYTHONUTF8=1`；启动器早已内置 |

## 四、它总结的共同问题（值得当设计输入）

1. **工具能力是"断点式"的**：一个命令一个断点，任何需要**跨命令状态**的操作（弹窗、登录、
   验证码续跑）都做不了。所有脱离本质上都在补这个断点。
2. **底层 CLI 有能力、工具层没封装**：`dialog-dismiss`、`state-save`、`run-code` 都在
   `@playwright/cli` 里现成，skill 只是没暴露。**成本最低的改进方向——加命令包装即可**。
3. **审计链断裂**：手工做的每一步都不进 `.aat/logs/`，报告里也看不到。
4. **文档缺失放大了问题**：它读了 20 多个源码文件确认格式和行为，"这是最大的时间黑洞"。

## 五、它给的优先级建议

```
1. 修 GBK 解码（一行）            ← 已修 v0.7.2
2. doctor 补依赖检查              ← 已修 v0.9.2
3. do 加 dialog 动作 + 会话保持    ← 已修 v0.9.2（do dialog/attach/close + 默认 keep-open）
4. login 支持 keepSession / stdin / 续跑补填账号  ← 已修 v0.9.2（--password-env/--password-stdin/--save-only）
5. 补文档                          ← 已修 v0.7.1，v0.9.2 补断言/登录/审计/doctor/漂移
```

## 六、我们的待办（按它的优先级 + 我们的判断）

| 优先 | 项 | 状态 | v0.9.2 落点 |
|---|---|---|---|
| P0 | doctor 按 `runner.kind` 校验依赖（pytest-json-report 等） | ✅ 已完成 | `doctor.py` 矩阵（`runner.kind` × `browser.driver`） |
| P0 | 跨命令会话：`session attach` / `keep-open`、`do dialog dismiss\|accept` | ✅ 已完成（命名映射为 `do attach`/`do close`，不新增 `session attach`） | `browser_session.py`、`clidriver.py`、`do.py`、`recon.py` |
| P0 | `login` 续跑分支补填账号密码 + `--password-env`/stdin（不落盘） | ✅ 已完成 | `login.py` |
| P1 | 断言数组 / Node 支持 JS custom / 无锚点 body contains·notContains | ✅ 已完成 | `vocab.py`、`plan.py`、`gen.py`、`gen_node.py` |
| P1 | `ingest` 保留 unmapped 列的**值** + `--file` 指定单文件 | ✅ 已完成（单文件用既有 `--source <文件>`，不新增 `--file`） | `xlsx.py`、`index.py` |
| P1 | `login --save-only`（把已登录会话的 state 存下来） | ✅ 已完成 | `login.py` |
| P2 | 技能说明补 GBK / 环境变量说明 | ✅ 已完成 | 内嵌 `SKILL_MD`（`install.py`） |

## 七、v0.9.2 处置对照（2026-12-14）

> PR #94 首轮代码审查（REVISE）后的修补：R1 登录错误文本清洗（密码/验证码答案/账号）、R2 `do fill` 值 argv 打码与失败文本清洗、R3 `requirements-pytest.txt` 随 install/离线包发布与文案准确化、G2 `run --driver` 真正覆盖 `runner.kind`；G5（旧架构图）登记为延后项。详见 [`CHANGELOG.md`](../../CHANGELOG.md) v0.9.2 的「PR #94 审查修补」与 PR #94。

> PR #94 第二轮复审（REVISE）后的修补：R4 `recon --auth-state` 的 `state-apply` 错误/超时不再泄露 cookie/localStorage/sessionStorage 值与 JS（超时只报子命令名；`addCookies`/`addInitScript` 失败只给步骤摘要）；R5 `login` 会话探测用原始 CLI 文本分类 `is not open`；G8 全部浏览器命令失败文本与 `--json`/stderr/explore/facts URL 凭据统一脱敏（`main` 输出兜底 + 源码清洗）；G9 文档小项对齐。G5 仍按 Owner 接受延后，详见 CHANGELOG 的「PR #94 复审修补」。

> PR #94 第三轮复审（REVISE）后的修补：R6 `recon` 默认 page 名只取 hash 路由 / path 末段（userinfo/query/fragment query 不参与）；R7 `url_secrets` 清洗无 scheme 凭据片段（`net.reachable`/`doctor`/`run`/`do`/`recon`/`login`）；R8 fragment/hash 路由 query 脱敏；R9 explore `click.text`/`fill.label`/`press.key` URL 打码；`run` 的 `results.json` 错误字段与 `report` 文本/HTML 兜底；G10 摘要措辞收敛；G5 仍按 Owner 接受延后。详见 CHANGELOG 的「PR #94 第三轮复审修补」。

> PR #94 第四轮复审（REVISE）后的修补：**R10** 修正 `scrub_text` 顺序/算法（先替换 URL 形态已知敏感值，再对剩余 URL 占位并套用非 URL 变体，保留 R7 host 诊断）——URL 形态 fill 值/密码/验证码答案/auth-state 值/URL 形态 token 回显零泄漏；**N7** 文档补齐 `.aat/runs/<id>/raw/`、`test-results/`、用户 plan/smoke、`shots/index.jsonl`/`shotIndex`/`evidence/shots/index.jsonl` 证据边界（Owner-Agent 接受为 documented residual，不豁免 R10）；CODE-REVIEW-004 非阻断观察登记为 `docs/06` N8；G5 仍按 Owner 接受延后。详见 CHANGELOG 的「PR #94 第四轮复审修补」。

| 反馈条目 | 决策 | 实现落点 | 测试 |
|---|---|---|---|
| 一-2 doctor 假绿 | 按 `runner.kind` × `browser.driver` 阻塞矩阵 | `aatpy/cli/commands/doctor.py` | `test_doctor_matrix.py`、`test_cli.py`、`test_session.py` |
| 一-3 弹窗 / 四-2 原语封装 | 默认会话 keep-open；`do attach/close/dialog dismiss\|accept`；不暴露通用 `run-code` | `do.py`、`clidriver.py`、`browser_session.py` | `test_browser_commands.py`、`test_clidriver.py` |
| 一-4 会话丢失 | `recon`/`do`/`login` 成功失败均不隐式 close；`recon` 复用 `goto` | `recon.py`、`do.py`、`login.py` | `test_browser_commands.py` |
| 一-5 复合断言 | 断言数组、`contains`/`notContains`、`custom.language`（python/js）、同 plan 单语言 | `vocab.py`、`plan.py`、`gen.py`、`gen_node.py` | `test_asserts_multi.py`、`test_parity.py`、`test_plan.py`、`test_gen.py`、`test_node_mode.py` |
| 二-1 / 三-3 登录续跑与密码 | `--password-env`/`--password-stdin`/`--save-only`、三件套、`question.json` 续跑不重开、`--password` 弃用告警 | `login.py`、`audit.redact_argv` | `test_browser_commands.py`、`test_cli.py` |
| 二-2 导入丢信息 / 单文件 | `unmappedValues` / `unmappedSamples`；`--source <单个文件>` 唯一单文件入口 | `xlsx.py`、`index.py` | `test_ingest.py` |
| 三-4 `--save-only` | 从已开会话保存 `auth-state.json` + `state.json` | `login.py` | `test_browser_commands.py` |
| 三-5 / 四-3 审计链 | `browser.session` / `browser.action` / `human.intervention`；`browserSessionId` 与 `runId` 串联；`log --session` | `audit.py`、`do.py`/`recon.py`/`login.py`/`log.py` | `test_browser_commands.py`、`test_browser_session.py` |
| 四-1 / 四-4 文档与漂移 | 契约文档 + 内嵌 `SKILL_MD` + README + CHANGELOG 同步；`tools/check_drift.py` 并入 `check_docs.py` | `docs/**`、`install.py`、`tools/check_drift.py`、`tools/check_docs.py` | `test_drift.py` |
| 五 优先级 2/3/4/5 | 全部落地（P2 的 SKILL 补 GBK 也落地） | 见上 | 1126 项 unittest 全绿 |

> 最后核对：v0.9.19 · 2026-12-23 · 对应 aatpy 22 命令 / 1126 测试
