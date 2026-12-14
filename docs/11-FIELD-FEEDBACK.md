# 11 · 公司机实测反馈（v0.7.0）

> 来源：公司机上那一轮真实重跑（8 条查询用例）。**用例没跑成**（pipeline 两次被取消），
> 下面的问题按性质分四类。每条后面标了我们的处置状态。

## 一、工具 bug（6 条）

| # | 问题 | 现象 | 处置 |
|---|---|---|---|
| 1 | **GBK 解码崩溃** | `clidriver._run` 的 `subprocess.run(text=True)` 没指定 encoding；Windows 走 cp936，读 CLI 的 UTF-8 中文输出抛 `UnicodeDecodeError`，随后 `'NoneType' has no attribute 'strip'`。**recon/do/login/smoke 全中招** | ✅ v0.7.2：所有子进程显式 `utf-8, errors=replace`；测试遍历 `aatpy/` 防回退 |
| 2 | **doctor 全绿但实际跑不起来** | 只验 `pytest` 在不在，没验 `pytest-json-report`；Python runner 的 `--json-report` 一跑必挂 | ⬜ **未修**：doctor 应按 `runner.kind` 校验对应依赖 |
| 3 | **站点 alert 挡住操作** | 登录页弹"系统有新版本可用"，`run-code`/`screenshot` 都被 block；`aatpy do` 没有 dialog 动作 | ⚠️ 部分：v0.8.0 `open` 后自动 `dialog-dismiss`；**缺 `do dialog dismiss\|accept`** |
| 4 | **会话异常退出被关闭** | `recon`/`do` 出错退出时关浏览器，下一步 `dialog-dismiss` 报 `browser is not open`，只能手工 `open` 重建 | ⬜ **未修**：需要 `keep-open` / `session attach` |
| 5 | **复合断言做不了** | 单用例只能挂一个 `assert`；`custom` 在 Node 执行器里不支持（Python 代码），而 Python runner 缺依赖 → 三项通过标准只能自动测 URL，正文靠人工核对 | ⬜ **未修**：断言数组 / Node 支持 JS custom / 新增无锚点的 body contains·notContains |
| 6 | **文档缺失** | 技能说明声称本目录带「数据模型」「命令行契约」两份文档，实际包里没有 → 只能读源码猜格式 | ✅ v0.7.1：打包带上两份文档 + `check_install` 必备清单 |

另：`--help` 会真执行（`plan --help` 报 missing、`triage --help` 崩）→ ✅ v0.8.0 修掉；
审计日志记明文 `--password` → ✅ v0.7.2 打码；包内启动器缺 UTF-8 → ✅ v0.8.0 补上；
Node 的 test-results 堆积被 safe-delete 拦 → ✅ v0.8.0 每轮 `--output=<run>/`。

## 二、卡点（环境/人工）

| # | 卡点 | 说明 |
|---|---|---|
| 1 | 验证码往返慢 | 截图 → 读图 → 等密码 → 时效重截，多一轮。**建议一次人工登录后长期复用 auth-state** |
| 2 | `ingest --probe` 扫全目录 | 旧用例也被列出来；要只导 8 条只能手工复制到 `_source`。**建议支持 `--file` 指定单文件** |
| 3 | 登录链无法剪切 | 验证码动态 + 密码不落盘 + 该站点 `storageState` 刷新即失效 → 登录与执行必须在同一个浏览器会话连续完成 |

## 三、AI 脱离 skill 的 6 处（自述）

> 它自己说：技能说明三条硬规则（不许改工具、不许写一次性脚本、plan/scope 需人确认）
> 加上工具的能力缺口，让"纯用 skill 命令完成任务"在多个点变得不可能。
> 原则是"能不改文件就不改，能不写脚本就不写，只用底层现成 CLI 原语顶上，并说明"。

| # | 脱离点 | 工具缺口 |
|---|---|---|
| 1 | 手工 `dialog-dismiss` 处理 alert | `do` 没有 dialog 动作；`recon`/`login` 遇 modal 直接抛错 |
| 2 | 手工 `open` 保持浏览器会话 | 没有 `keep-open`/`session attach`；每次命令"开→做→关"，跨命令状态留不住 |
| 3 | 手工填账号密码 + 点登录 | `login` 的续跑分支只填验证码、不填账号密码；`login` 会重新 open 再次触发 alert |
| 4 | 手工 `state-save` 保存登录态 | `login` 没走成，内置 save_state 自然没执行；无独立的 `login --save-only` |
| 5 | 手工用 Python 读原始 Excel | `ingest` 只映射 id/title/module/expected；**「通过标准」「二级菜单（功能名）」两列进了 unmapped 就被丢掉**（只保留列名，不保留单元格值） |
| 6 | 设 `PYTHONUTF8=1` 环境变量 | 技能说明讲了 driver 切换，但没提 GBK 解码问题 |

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
2. doctor 补依赖检查              ← 未修
3. do 加 dialog 动作 + 会话保持    ← 部分（open 自动 dismiss）
4. login 支持 keepSession / stdin / 续跑补填账号  ← 未修
5. 补文档                          ← 已修 v0.7.1
```

## 六、我们的待办（按它的优先级 + 我们的判断）

| 优先 | 项 | 状态 |
|---|---|---|
| P0 | doctor 按 `runner.kind` 校验依赖（pytest-json-report 等） | 未做 |
| P0 | 跨命令会话：`session attach` / `keep-open`、`do dialog dismiss\|accept` | 未做 |
| P0 | `login` 续跑分支补填账号密码 + `--password-env`/stdin（不落盘） | 未做 |
| P1 | 断言数组 / Node 支持 JS custom / 无锚点 body contains·notContains | 未做 |
| P1 | `ingest` 保留 unmapped 列的**值** + `--file` 指定单文件 | 未做 |
| P1 | `login --save-only`（把已登录会话的 state 存下来） | 未做 |
| P2 | 技能说明补 GBK / 环境变量说明 | 部分（启动器已设，SKILL 未提） |

> 最后核对：v0.8.0 · 2026-12-14 · 对应 aatpy 21 命令 / 310 测试
