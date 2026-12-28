# 更新记录

本项目按 [SemVer](https://semver.org/lang/zh-CN/) 打 tag：`0.x` 阶段 **次版本号**用于新能力，**修订号**用于修 bug。

## v0.10.3（2026-12-28，已发布）· 探索提速 v2：项目清单复用 + 增量/并行 recon + 残差收口

> **发布资产**：tag `v0.10.3` + GitHub Release + 离线包 `agent-auto-test-v0.10.3-python-3.12-win_amd64.zip`（**8,972,398 bytes / 8.6 MB / sha256 `0ee02413005ae390fbb3a154af70ad74656d14b0151f032bbab0cbeaa59ca2b6`**；check_dist OK + check_install OK；只带 Node 依赖）。

> Mission ATO-2026-029（issue #240；Owner 批准「全部 R1–R9 收口」；前序 ATO-2026-028 / #238）。**零新增 surface**：无新命令/flag/动作/断言/事件/错误码/依赖（命令 22 / flags **86** / 断言 12 / 动作 10（含 custom）/ 事件 6 不变）；不改 `plan_hash`/lock/`anchorDigest`/facts 既有字段/锚点算法；不自动改 plan/lock；**已随 v0.10.3 发布**（2026-12-28）；测试 **1104 → 1132**（30 个测试文件，+28；含 REV-29 复审返工 +10 与二轮收尾 +2）。

### R1/R2/R4 · 复用安全与凭据行（`aatpy/core/pages_manifest.py`、`aatpy/cli/commands/recon.py`）

- **R1 auth/过期/会话指纹**：增量行指纹纳入 `auth`（auth-state 文件内容 sha256 + 过期状态 `ok`/`expiring`/`expired`/`unreadable`）与 base `session` 名；相同 auth/session 且页面未变可复用；auth 内容变化、增删 auth、session 名变化必重探；`auth == "unreadable"` 或 `expired` **永不复用**；`expiring`（24h 内未过期）指纹一致可复用。**行为变化**：全 unchanged 但显式换/删不可读 `--auth-state` 不再静默 all-skip，而是重探并在 auth 文件缺失时按既有 `env.auth-state-missing` 失败（仍不启浏览器；既有全 unchanged 测试按新口径更新）。预登录会话的登录/登出/换账号在浏览器外不可观测 → 仅 session 名入指纹（文档化边界）。
- **R2 密钥 HMAC 指纹**：`lastRecon.fingerprint` 由无盐 `sha256:` 改为项目密钥 `hmac-sha256:`；密钥 `.aat/pages.key`（32 字节随机 hex，0600，不进清单/不被 assets export 携带；不同项目密钥不同）；旧 `sha256:` 指纹/缺失 key 一次重探后刷新；`read_pages_key`/`ensure_pages_key`/`write_pages_key` 拒绝 symlink/非普通文件。
- **R4 凭据行不落清单**：URL 或 `targets` 含疑似凭据（`redact_url`/`redact_text` 会改写）的行**不落 `.aat/pages.json`**（写回时移除同名旧行；仍照常运行）；stderr 只提示页名、不回显任何值；项目清单里的凭据行强制运行（**即使行内 `needsRecon:false`**）并在写回时移除；按**最终生效行**判定（本次输入同名行覆盖旧 base 行时只看当前行：旧凭据行被新干净同名行替换 → 新行正常落盘且不误警告）；普通行仍保持可读可复用。清单/密钥/锁新文件 0600（保留既有更严 mode）。

### R3/R5/R6 · 清单加固与并行会话（`pages_manifest.py`、`recon.py`、`aatpy/core/clidriver.py`）

- **R3 清单并发/原子/符号链接**：`.aat/pages.json` 原子写（同目录 `.pages-*.tmp` + fsync + `os.replace`）、残留 `.pages-*.tmp` 清理；`.aat/pages.lock` 跨进程锁（POSIX `fcntl.flock` / Windows `msvcrt.locking`，0600）串行化清单**读取**→合并→决策→写回（并发两进程不丢行/不坏 JSON）；**项目清单输入在锁内读取/校验**（REV-29 M1：锁外旧快照不再覆盖并发追加行；普通/稀疏 pages 文件仍在取锁前预检，坏输入不产生锁副作用）；`.aat` 目录本身、`.aat/pages.json`/`pages.key`/`pages.lock` 为符号链接 → `content.pages-missing`（拒绝跟随/覆盖/写到项目根外；**仅覆盖 `--from-pages` 批量流程的 pages 状态文件**——默认 `.aat/logs/` 与单 `--url` recon / `do` / `login` 仍沿用既有 `.aat` 行为）；`.aat/pages.lock` 不是普通文件（如目录）→ `content.pages-missing`；只读 `.aat`/无法写锁 → `content.pages-missing`（不落 `internal.unexpected`）；既有更严权限（如 0400）写回保留、更宽收紧到 0600（POSIX；Windows 不映射 ACL；owner 不可读的 0000 不保留）。
- **R5 worker 会话命名**：worker 0 仍复用 base，其余由 `<base>-wN` 改为 **`<base>-aat-wN`**（降低与用户自建会话误撞）；派生长度校验随新后缀（base 57 字符 + `-aat-w2` = 64 边界，e2e 覆盖 57 成功/64 拒绝）；超长 `usage.bad-value` fix 按来源提示 `--session` 或 `browser.cliSession`。
- **R6 `browser.cli` 参数数组注入会话**：`CliDriver` 收到 list 命令时此前静默丢弃 `-s=<session>` → 现同样注入（`node`/`python`/`npx -y`/通用脚本位置识别；字符串命令行为不变）；**配置命令已显式含 `-s=`/`-s <name>`/`--session[=]<name>` 时以配置为准、不再重复注入**（硬编码会让并行 worker 共用会话；隔离用 `--session`/`browser.cliSession`）；e2e 覆盖 `browser.cli` 数组 + `--workers 2` 独立会话。

### R7/R8/R12 · 真实 Chrome 验证与 cwd 对齐

- **R7 opt-in 真实冒烟**：新增 `RealChromeReconSmokeTest`（`AAT_REAL_CHROME_SMOKE=1`；默认/CI skip，本机手动跑）。覆盖：`--workers 2` 真实独立会话/顺序（**真实 CLI daemon 目录出现 `default.session` 与 `default-aat-w2.session` 两条会话记录**，且逐页 `title` 来自真实页面）；`--auth-state` 双 worker 都读到注入的 localStorage/sessionStorage；项目清单第二次全 unchanged（仅 `command.start`/`command.end`，无 `browser.session`/页面动作）；auth 内容变化与过期 JWT 必重探；挂起页真实超时隔离（断言错误码 `env.cli-timeout`、其他页 ok、errors 顺序、exit 3）。
- **本机真跑证据**：macOS + 系统 Chrome + `@playwright/cli 0.1.26` + 本地演示站，`AAT_REAL_CHROME_SMOKE=1 AAT_REAL_CLI="<repo>/.cache/node/node_modules/@playwright/cli/playwright-cli.js" ... RealChromeReconSmokeTest` → **Ran 2 tests in 43.818s OK**（skipped=0；macOS 27.2.1 / Chrome 159.0.8154.113 / Node v20.20.2 / @playwright/cli 0.1.26；完整命令与环境记录在 `missions/ATO-2026-029/evidence/real-chrome-smoke.log` 头部）。
- **R12 真跑发现并修复**：`CliDriver` 起真实 CLI 子进程时未传 `cwd=项目根`，`--cwd`/项目外调用时真实 CLI 按调用者 cwd 找 `.playwright/cli.config.json`/派生 workspace hash/daemon 会话 → 实测 `Target crashed`/会话串 workspace。修复：`CliDriver(..., cwd=...)`，`recon`/`do`/`login` 构造均传 `cwd=root`（`cwd=None` 保持旧默认，fake CLI 测试不变）。
- **R8 测试缺口**：新测试 +28 = `ReconResidualsTest` 10 + `ReconManifestHardeningTest` 11（symlink 清单/密钥、0600+锁+tmp 清理、跨进程锁 sparse 合并不丢行、`.aat` 目录 symlink、锁非普通文件、更严 mode、全 unsafe 删清单、`do._client` cwd、项目清单输入并发读锁、只读 `.aat` 缺清单、owner 不可读 key mode）+ `ParallelReconTest` +3（`-aat-wN` 命名与长名 config 提示、`browser.cli` 数组注入会话、57 字符边界成功）+ `CliDriverSessionTest` +2（list/字符串注入与已有 `-s=` 不重复、cwd 透传）+ `RealChromeReconSmokeTest` 2。

### REV-29 复审修复（Loop 4 返工，仍本 PR）

REV-29 首轮 **REVISE**（自动化门禁全绿，但发现 R3 并发读锁缺口与若干边界问题），本轮修复并加回归：

- **M1（Major）项目清单输入的读取未在锁内**：`_run_from_pages` 原在取锁前读 `.aat/pages.json`，并发 sparse 追加行可被旧快照覆盖。现项目清单输入「取锁 → 读取/校验 → session/auth → 合并/决策/写回」全在锁内（普通/稀疏 pages 文件预检仍在锁外、坏输入无锁副作用）；新增跨进程回归 `test_cross_process_lock_covers_project_manifest_read`（持锁追加 parent 行后子进程仍保留两行）。
- **m1** 项目清单凭据行 `needsRecon:false` 未强制运行 → 现凭据行优先强制运行并移除；新增回归。
- **m2** 旧凭据行被同名干净行替换时误删/误警告 → 按最终生效行判定 unsafe；新增回归。
- **m3** 「保留既有更严 mode」未实现 → `_stricter_mode()` 写回保留 0400 等更严权限（清单/密钥/锁），更宽收紧 0600；新增回归。
- **m4** `.aat` 目录 symlink 被跟随 → `_reject_aat_symlink()` 在清单/密钥/锁读写入口拒绝；新增回归。
- **m5** `.aat/pages.lock` 为目录时走 `internal.unexpected` → 现 `content.pages-missing`；新增回归。
- **m6** 配置命令已含 `-s=` 时重复注入 → `_has_session_flag()` 检测后不再注入；新增单测。
- **m7** 真实 Chrome 测试证明力弱/超时断言过宽 → 增加 daemon 双 session 文件断言、逐页真实 `title` 断言、错误码严格 `env.cli-timeout`；重跑 2 tests 43.818s OK（skipped=0）。
- **n1/n3/n4** 证据记录完整命令与 Chrome/Node/CLI 版本、`skipped=0`；修正 docs/02 符号链接/警告措辞（普通 pages 文件 symlink 既有行为跟随读取；警告改为「写回时移除同名旧行；普通 pages 输入文件原样保留」）；补充 POSIX 0600 与 Windows 语义、`msvcrt` 锁属 T14；契约 R1「expiring」措辞归档统一（`.aat/pages.json` 普通行 0600）；**n2** 测试补充 57 边界/更严 mode/`.aat` symlink/锁目录/全 unsafe 删清单/旧凭据→干净同名行/`do._client` cwd/项目清单并发读锁。
- **二轮 APPROVE 后收尾（仍本 PR）**：按 REV-29 非阻塞意见收窄文档口径（`.aat` symlink 拒绝仅 `--from-pages` pages 状态文件；默认日志/单 URL 沿用既有行为）、只读 `.aat`/锁不可写映射 `content.pages-missing`（不再 `internal.unexpected`）、`_stricter_mode` 不保留 owner 不可读的 0000（+2 测试：只读 `.aat` 缺清单、0000 密钥收紧；测试 1132）；REV-29 复查见 CODE-REVIEW-001 Round 3。
- **三轮 APPROVE 后收尾（仍本 PR）**：锁 `open` 的 `PermissionError` 放宽为 `OSError`（只读挂载 `EROFS` 也映射 `content.pages-missing`，仍保留 0400 只读锁的 POSIX `rb` 回退）；文档注明「更严权限保留」以 owner 可读为前提（0000/0200/0100 收紧 0600）；证据补记 `@playwright/cli 0.1.26` 实测版本与完整命令；REV-29 Round 4 短 delta 见 CODE-REVIEW-001。
- **二/三/四轮复审**：REV-29 Round 2 **APPROVE**（M1 以旧快照回归失败验证闭合）→ 二轮收尾 → Round 3 **APPROVE** → 三轮收尾 → Round 4 **APPROVE**（余非阻塞：非权限 `OSError`（EMFILE/ENOSPC/EIO）也归 `content.pages-missing`，未按 errno 白名单收紧，登记为已文档化残差）。

### 文档 / 验证 / 边界

- **R9 文档**：docs/00、01、02、03、06、09、13 + README（#238 节、状态块 1132）+ 内嵌 `SKILL_MD` + 本 CHANGELOG + `DELIVERY-PROFILE.md` + DOC-SYNC 矩阵；docs/06 新增「#238 残差（ATO-2026-029）」关闭行并更新 T14/已知欠账口径。
- **验证**：`python3 tools/check.py` Ran **1132** tests OK（skipped=22）；`check_docs` 0 error；`check_drift` OK（flags 86）；`check_labels` OK；真实 Chrome 冒烟 2/2（skipped=0）。单 PR + REV-29 复审 APPROVE + DOC-SYNC + PR/main CI 绿 + main 回归 + MISSION-EVIDENCE。
- **边界 / residual**：**R10 不修**——`unchanged` 只是本地清单 + facts 摘要自洽，**不检测线上 DOM/JS 改版**（强制重探用行内 `needsRecon:true`）；预登录会话登录/登出不可观测（仅 session 名入指纹）；`.aat/pages.json` 普通行仍镜像用户页面 URL/targets 原文（0600/POSIX；含凭据的行不落清单，但不要把凭据写进页面清单）；**T14 仍余**：Windows/Edge、真实公司站点/SSO/验证码、真实多账号权限差异、真桌面 `--headed`、`run`/`smoke`/`do`/`login` 真实端到端（Windows 0600 ACL/`msvcrt` 锁/`npx.cmd` 注入未真机验证）；**R11 已随 v0.10.3 发布**（2026-12-28，tag/Release/离线包）。

### （#238，ATO-2026-028）· 探索提速 v2：项目清单复用 + 增量 recon + 并行 workers

> Mission ATO-2026-028（issue #238；A+B+C 全部；Owner 批准 0.10.0 冻结令例外：仅新增 `recon --workers` 与 `.aat/pages.json`）。**已随 v0.10.3 发布**（2026-12-28）；命令 22 / flags **86** / 断言 12 / 动作 10（含 custom）/ 事件 6；测试 **1079 → 1104**（30 个测试文件，+25）；无新依赖/命令/动作/断言/事件/错误码；不改 `plan_hash`/lock/`anchorDigest` 语义；不自动改 plan/lock；`plan` 仍是唯一必须人确认的关。

### A · 项目级探索清单（`.aat/pages.json`）

- **`recon --from-pages <file>` 沉淀项目清单**：通过预检后把本次页面行按 `name` upsert 进 `.aat/pages.json`（`{"schemaVersion":1,"pages":[...]}`；行保留 `name`/`url`/`targets`/`needsRecon` + 用户额外字段，`url` 统一为输入里生效的 `url`/`href` 原文、相对 URL 保持相对；`lastRecon` 由工具维护）；全跳过在短路前写回，其余在 auth 文件加载成功后、逐页前写回（auth 文件缺失/坏不写回），成功页再刷新 `lastRecon`；清单写盘用同目录临时文件 + `os.replace` 避免半写。已有行原位更新、新行追加、未列出的行保留——**稀疏/普通 pages 文件只更新并只运行列出的行**；下一次直接 `--from-pages .aat/pages.json` 复用。CLI `--only-text` 原文/auth-state 不进清单；普通 pages 文件运行的既有 stdout/`pages[]`/facts/审计顺序不变。坏 JSON/不可读/不是普通文件/根形状错 → `content.pages-missing` 且不覆盖；空 → `content.no-pages`；新增 `aatpy/core/pages_manifest.py`。

### B · 增量 recon（仅输入是 `.aat/pages.json` 时默认）

- **unchanged 本地复用**：`needsRecon:false` 仍跳过；`needsRecon:true` 强制重探；否则行指纹（page、解析后 URL、有效 targets+source、aria 脚本、采集器摘要）+ facts `collectedAt`/脱敏 URL/`anchorDigest`（与 `lastRecon` 及现算 `anchor_digest(anchors)` 三方一致）全部通过 → `status:"skipped", reason:"unchanged"` + `reusedFrom`/`anchors`/`anchorDigest`/`collectedAt`，**不建 `browser.session`/不校验或注入 auth/不启浏览器/不访问该页**（既有 auth 过期预警仍可能读取现有文件）；全 unchanged 也短路（exit 0，`warnings:["all-pages-skipped"]`）。url/targets/CLI `--only-text`/aria 变化、facts 缺失/旧字段/摘要不符、`needsRecon:true` 必重探；成功后刷新 `lastRecon`，失败/跳过不写不覆盖 facts。`summary.anchors` 计入 unchanged 复用锚点（`needsRecon=false` 不计）；`render` 显示 `[SKIP] <page> unchanged（复用 .aat/facts/<page>.json，锚点 N）`。**边界**：`unchanged` 是本地清单 + facts 摘要自洽，**不是**线上 DOM 改版检测；强制重探设行 `needsRecon:true`；无 `filtered` 跳过原因。

### C · 并行 recon（`--from-pages --workers <n>`）

- **`--workers <n>`**：仅 `--from-pages`；默认 1；无值/非十进制正整数/0/单 `--url` 配 workers/派生 worker 会话名超 `--session` 64 字符上限 → `usage.bad-value`（浏览器动作前，且不写项目清单）。`workers=1`（或只有 1 个可执行页）走既有串行路径，输出/facts/CLI 调用顺序不变；`n>1` 时有效 worker 数 = min(n, 可执行页数)，按输入顺序轮询分配 slot，**每个 slot 是顺序单元**：同一 slot 的页面严格串行驱动同一会话，不同 slot 并行且各有独立会话（修复 REV-28-B1 的共享队列/同会话并发风险；`test_workers_slot_pages_are_sequential_no_same_session_overlap` 回归）；worker 0 复用 base 会话、其余 `base-w2`/`base-w3`…，各 worker 独立 CLI 会话/page 状态与独立 `browser.session`/`browserSession` 审计；单页 `AatError` 隔离，`pages[]`/`errors[]` 仍按输入顺序，exit 3/summary 同义；`Logger._write` 加锁保证并行审计 seq 连续。auth 整批只加载一次、每 worker 各自注入；已有登录会话仅 base worker 复用（并行推荐 `--auth-state`）；并行保持 keep-open（`do close --session <名>` 收尾）。`tests-py/fake_cli.py` 支持 `AAT_FAKE_CLI_PER_SESSION` 独立会话状态 + `AAT_FAKE_CLI_LEDGER_DIR` 按调用独立文件（仅测试用；修 Windows 并行追加 ledger 损坏）。

### 文档 / 验证 / 边界

- **文档**：docs/01、02、03、06、09、13 + README（新节 + 命令表 + 状态块 1104/flags 86）+ 内嵌 `SKILL_MD` + 本 CHANGELOG + DOC-SYNC 矩阵；docs/06 记录 #238 完成与 O4/#141 边界更新。
- **测试**：`ReconPagesManifestTest` 8 + `ReconIncrementalTest` 7 + `ParallelReconTest` 10 = +25（1104 tests / 30 文件）；`test_drift` flags 85→86。新增覆盖：同 slot 串行/无同会话并发回归（REV-28-B1）、workers=3（base-w2/w3）、长 session 名拒绝、空项目清单输入/sidecar 不覆盖、auth 文件失败不写回清单。`python3 tools/check.py`（CI PATH 用 Node 20；本机 homebrew node 的 simdjson 动态库损坏时需换 nvm node）Ran 1104 tests OK；check_docs 0；check_drift OK；check_labels OK。Windows CI 首轮暴露测试辅助并发写 ledger/随机临时文件名问题 → `5f5f16a` 测试基础设施修复（`aatpy/**` 未改）。
- **边界 / residual**：并行用 fake CLI 离线单测（真实 Chrome/多登录态未真跑，T14）；`unchanged` 不检测线上 DOM 改版；`.aat/pages.json` 镜像用户页面 URL/targets 原文（不含 auth/CLI `--only-text`），不要把凭据写进页面清单；不做多页 JS/单次跨页 collect、#141、O4、并行扩到 login/do/smoke/run；不改 facts 既有字段/锚点算法。

## v0.10.2（2026-12-26，已发布）· Node-only：移除 pytest 栈 + #186 plan 变量 / custom step / 凭据 warning

> **发布资产**：tag `v0.10.2` + GitHub Release + 离线包 `agent-auto-test-v0.10.2-python-3.12-win_amd64.zip`（**8,946,678 bytes / 8.5 MB / sha256 `9e404f13f31f9fc5bb397c76d7a2c03d171d1479760c78338d75a60525b699c1`**；check_dist OK + check_install OK；只带 Node 依赖，不再带 Python wheels）。

### （#186，Node-only）· plan 变量 / custom step / 凭据 warning

- **plan 变量**：`steps[].value` 与 text/value/contains/notContains 断言的 `expected` 支持 `${env:NAME}`（`^[A-Z_][A-Z0-9_]*$`）与 `${workspace}`；Node 运行期取值（`process.env.NAME` / `AAT_WORKSPACE || process.cwd()`），生成物**不写 env 值**，未定义 env 显式 throw；旧 plan 无变量输出逐字节不变。其他 `${...}` / 不支持字段 → `plan.variable`。
- **step 级 custom**：`steps[].action:"custom"`（`language:"js"` + `snippet` + `needsHumanReview:true`）两处必填；gen 原样插入 snippet，失败含「第 N 步（custom）失败」，前后截图照常；`ACTIONS` 9→10；lint 规则 `step.custom.language/snippet/needsHumanReview`。
- **凭据 warning**：`plan lint` 新增 `data.warnings`（rule `plan.credential`）扫描 `steps[].value` 与 snippet 中的明文 token/password/Authorization；**非阻断**、不回显值、不改 plan_hash/lock；`token=${env:NAME}` 与 tokenCount/passwordPolicy/account 不误报。
- **测试**：新增 `test_186_plan_nodes.py` 13 条；全量 1066→1079 tests（30 文件）；docs/03、SKILL_MD、README status 同步；check_docs / check_drift 全绿。

### · 移除 pytest 执行器栈（Node-only）

- **彻底移除 pytest 执行器栈**：`runner.kind=pytest` / `browser.driver=pytest` 不再支持（gen/run/recon 给出 `content.config-bad`；doctor 给出阻塞探针）。删除 pytest 生成器 `plan_files`/pytest render 路径、pytest 执行器（`runner.build_command`/`parse_report` 等）、`aatpy/templates/evidence.py`、`requirements-pytest.txt`；`gen` 固定走 Node 生成器，`run` 固定走 `run_node`。
- **CLI/配置 surface 收敛**：移除 `run --driver` / `recon --driver`（flags 87→85）；移除 doctor 的 pytest/playwright-python 探针；init/session 脚手架不再写 pytest.ini/conftest.py/tests/test_example.py/support/evidence.py，只写 Node 栈配置与 example。
- **离线包**：不再随带 Python 栈 wheels / install-python.cmd；`check_dist`/`check_install`/`build-offline-bundle.py` 去掉 Python 栈资产与校验。旧 pytest 项目请固定 0.10.x；新能力只面向 Node 栈。
- **验证**：pytest 专用旧测试删除/改写；`check.py` 1066 tests OK（本地 Node 动态库损坏的 4 个真实 Node 子进程用例除外，CI 验证）；check_docs / check_labels / check_drift 全绿（Windows + ubuntu CI 以本轮 PR 结果为准）。

### （#194）· recon facts `matchCount`

- **anchor additive `matchCount`（#194）**：`recon` facts 的每个 anchor 新增 `matchCount` = dedupe 前同 `locator` 候选 anchor 数（1..N）；帮助 plan 作者选择 `steps[].nth`。计在 `_anchors_with_filter`（CLI/批量/pytest 共用），`--only-text` 过滤后保留；不进 `anchor.id`/`anchorDigest`/lock/plan_hash；旧 facts 无字段照常。无新命令/flag/错误码/依赖；测试 1303→1308（31 文件）。
- **验证**：`ReconMatchCountTest` 4 + `ReconMatchCountE2ETest` 1（重复→N、单个→1、only-text 过滤保留、anchorDigest 忽略 matchCount、fake CLI recon e2e）；check / check_docs / check_drift 全绿。

### （#192）· plan click `force` 稳定性逃生口

- **`steps[].force`（#192，仅 click，opt-in）**：boolean，默认 false；true → Node `.click({ force: true })` / 有 timeout `{ timeout: N, force: true }`，pytest `.click(force=True)` / `timeout=N, force=True`；跳过 Playwright 全部 actionability，可能误点，先看 #187 的遮挡诊断再用。lint 新规则 `step.force`（非 bool/非 click 违规）。**不提供 `steps[].waitStable`**（Playwright 无只跳 stable 的 API；lint `step.waitStable` 拒绝并指引 force）。无字段旧输出逐字节不变、force 进 plan_hash。无新命令/flag/动作/断言/事件/错误码/依赖；测试 1291→1303（31 文件）。
- **验证**：#192 单测：lint `step.force` / `step.waitStable`（6）、pytest force/timeout 渲染（3）、Node force/timeout 渲染（3）；无字段 golden 不变；check / check_docs / check_drift 全绿。

### （#187）· do click/fill 遮挡快速诊断

- **可操作预检（#187）**：do click（文字 / `--selector` / `--nth`）与 do fill（placeholder / `--selector` / `--nth`）选中目标后：`scrollIntoViewIfNeeded` → rect 中心 `document.elementFromPoint`（`el.getRootNode().elementFromPoint` 支持 open shadow root）→ 不满足则先宽限约 1.5s（`--timeout` 更小时跟随）后抛 `do click|fill 目标不可操作：{...}`：`blockedBy{tag,id,className}`、`visible`、`enabled`、`stable`、`inView`、`matchCount`（不新增错误码/flag）。**click 要求 visible/enabled/stable/无遮挡；fill 只要求 visible/enabled**（fill 不要求 pointer events / stable，遮罩或动画下仍可填）。正常/无命中路径与 `--selector`/`--nth`/`--timeout` 语义不变。无新命令/flag/动作/断言/事件/错误码/依赖；测试 1280→1291（31 文件）。
- **验证**：真实 Chromium DOM 矩阵（overlay → blockedBy；display:none → visible:false；disabled → enabled:false；不在视口 scroll 后成功；normal click/fill；overlay/animated fill 仍成功不误报；open shadow root 目标可点）；六条路径 JS 字段 + Node 语法检查；check / check_docs / check_drift 全绿。

### （#193）· do click 文字空白归一

- **空白宽松兜底（#193）**：`do click <文字>` 在既有 4 级优先级（exact+visible → exact → 包含+visible → 包含）全不中后，追加「忽略字符间空白」的 anchored JS RegExp 兜底（visible → 全体）：去空白后的文字逐字用 `\s*` 连接、`^\s*…\s*$` 锚定（含两端空白）并转义 regex 特殊字符（`_whitespace_regex_source`）；`do click 关闭` 能点到 DOM 文本 `关 闭` 的按钮。旧成功路径优先；`--nth`/`--selector` 不变；不做大小写/同音/模糊匹配；空 compact 不生成兜底。无新命令/flag/动作/断言/事件/错误码/依赖；测试 1272→1280（31 文件）。
- **验证**：单测（4 级顺序、转义/锚定、空安全、node RegExp 语义）；真实 Chromium DOM 矩阵（关 闭/首尾空白/多空白换行/特殊字符可点；normal 仍 exact；关 闭中/关-闭 不误点）；docs/02·09·13 与 bench 旧 gap 备注同步。

### （#191）· 深链上下文 `preSteps` / `storage`（Node-only）

> Owner 显式指定的冻结令例外（见 `docs/06`）；分支 `feat/191-plan-presteps`，PR 关联 `Closes #191`，**随 v0.10.2 发布**。

- **additive plan 字段**：`cases[].preSteps`（step 对象数组，复用 `ACTIONS` 与 `step.waitUntil`/`timeout`/`nth` 规则；不插 shot；`anchorId` 纳入 `anchorDigest`/lock 引用）与 `cases[].storage`（`{"localStorage"|"sessionStorage": {"<键>":{"env":"VAR"}}}` + 可选 `origin`，值禁字面量以免 secret 落盘）。`schemaVersion` 仍 1；`plan_hash`/lock/`anchorDigest` 算法不变；旧 plan 字节不变。
- **Node 生成**：`gen_node` 在 `try` 内、正常 steps 前生成 `page.addInitScript`（origin 限定，Node 侧 `process.env[VAR]` 缺失显式抛错，不吞失败）→ `preSteps` → 正常 `steps`。pytest 栈按 `cases[].timeoutMs` 先例在 gen 报 `content.assert-unsupported`。
- **校验/文档/验证**：`plan.lint` 新增 `case.preSteps`/`case.storage` 规则（复用 `step.*` 规则）；SKILL_MD、docs/02·03·06·09·13、离线 replay 深链 fixture 同步；新增单测覆盖 lint、Node 生成、pytest 拒绝、旧 plan 固定 hash 与 secret 不泄漏。无新命令/flag/动作/断言/事件/错误码/依赖。
- **验收返修（PR #224 REQUEST CHANGES → 修复）**：M1 `assets` 凭据扫描对 `cases[].storage` 子树做上下文 allowlist（仅放行合法 `origin` + `{"env":"VAR"}`，不全局删后缀）；M2 `gen.needs_anchors` 与 `setup_refs._plan_anchor_ids` 统一用 `referenced_anchor_ids`（steps+preSteps+asserts），`step_options`/`step_nth` 补 `preSteps` 前缀；M3 `normalize_origin`（`urlsplit` 拒 userinfo/校验端口/去默认端口/保 IPv6 方括号）供 `storage.origin` 与 `_origin_from_base_url` 共用，要求至少一 store 键；M4 含 `storage` 的 plan 在 gen 强制 `trace: "off"`、`run` 强制 `--trace=off`，避免 env 值经 `addInitScript` 参数写入 `trace.zip`；M5 补强 secret 非泄漏与 M1–M3 回归测试。

## v0.10.1（2026-12-25，已发布）· #215 0.10.0 UAT 全量回归热修

> 依据 2026-12-24 的 UAT 全量回归（Windows / CodeBuddy / 0.10.0 / Node v24.21.0）。终轮 11/11、report --check ok，但过程中暴露 P0 阻断与 P1 摩擦；本版全修。**未新增**命令/flag/断言/动作/事件/错误码；测试 1204→**1249**（31 文件）；docs 7 受控（+9 archive）。
- **发布资产**：tag `v0.10.1` + GitHub Release + 离线包 `agent-auto-test-v0.10.1-python-3.12-win_amd64.zip`（**53,864,887 bytes / 51.4 MB / sha256 `3843b9a08fb342341db526b1f9b3e06bb3cfdeb6798d651bb105d2e416ee7d26`**；`check_dist` OK + `check_install` OK；Windows 真机 / Device Guard 未验证，T14）。
- **P0 · Windows 全新会话（1a/1b）**：`_ensure_node_modules` 在 Windows 不再 mklink /J（WinError 448）→ 直接 `copytree`；probe/is_file 的 OSError 兜底、旧坏 junction 清理重做。`aatpy.cmd` / `AATPY_CMD` 模板中文 `rem` 全改英文 → 纯 ASCII（去掉 `'写' is not recognized` 噪音），保留 chcp/PYTHONUTF8/退出码结构。
- **P0 · 旧 spec / 新鲜度（2a/2b）**：gen 清理旧 manifest 里不在新清单的 `tests/`、`support/` 生成物（sha 匹配才删，手改保留→stale + verify `gen.hand-edited`；`data.removed`）。run 前置校验 lock hash（`content.plan-changed`）与 gen 文件 sha/`planHash`/stale（`content.not-generated`），失败不建 run 目录/不执行旧 spec；旧无 lock/gen 的 fixture 不误报；`gen.json` additive `planHash`/`stale`。
- **P0 · recon（3a/3b）**：`_retry_after_dialog` 最多 3 次（每次 dismiss + 0.3s），只对 dialog_blocked 重试。`apply_storage_state` 在 goto 后显式 `page.reload()` 确保 addInitScript 执行；新增 `looks_like_login_page`：带 auth-state 疑似登录页 → 不写 facts、按 `env.cli-failed` 失败（无 auth 只 warnings）；批量为该页 failed 其余继续。
- **P1 · captcha**：`_captcha_image_candidate` 置信门槛：hint 优先；无 hint 须 ≤300px、≥40×20 且面积≥800、y≥80、宽高比≤6；不满足 → captcha=None，按 `usage.missing-arg` 明确提示 `--captcha-selector` + `do shot loginpage`；缺 rect 旧数据保留 nearest 600 兜底。
- **P1 · headed**：`latest_scope_decision`；优先级 `--headed` > 最新 scope payload.headed(bool) > `--no-ask` > runner.options.headed > TTY 询问（仅 TTY 且非 --json）。`scope.example.json` 补 `headed:false`。
- **P1 · actionTimeout / coverage / SKILL**：actionTimeout 文档澄清**单位是秒**（`actionTimeout: 15`→15000ms；写 15000 会被当 15000 秒），未配维持 0，不建议改旧生成物；探査型/单条 plan 也要写齐 `notCovered` 的 7 类（不改 coverage 门禁，只补 fix 文案/文档）；SKILL 补禁脚本或 heredoc 生成 plan、`| tail` 吞退出码、WinError 448 排障、placeholder 需 `--selector`、doctor PYTHONPATH/AATPY_NODE、exit 3/4 边界、custom 不要过度依赖。
- **验证**：`python3 tools/check.py` → Ran **1249** tests OK；check_docs 0；check_drift OK；replay 4/4 custom=0。PR CI 全绿（#216/#217/#218/#219）；main CI 各次 success；新增/改测试 +45（1204→1249）。
- **未做 / 边界**：真实 UAT 站点未复测（Windows / 10.0.0 上需要再跑 11 条确认；apply_storage_state 多一次 reload 的性能/行为需真站点量测）；pytest 仍冻结；不新增 surface。

## v0.10.0（2026-12-24，已发布）· 架构收敛：Target / Query·Op / Wait 统一模型

> Mission 来源：独立架构师评审（2026-12-23）；issue #196（阶段 0）、#199 / #205 / #207 / #209（阶段 1）。**已于 2026-12-24 发布**（Human Owner「发布」授权（A3）；PR #211 → `3989f57`；tag `v0.10.0` + GitHub Release + 离线包 `agent-auto-test-v0.10.0-python-3.12-win_amd64.zip`（**53,849,775 bytes / 51.4 MB / sha256 `f050e94608e82ebf1ee261fd65c16c35ff125539d5485e73b7a0548701e6f230`**；`check_dist` OK（22 命令与 aatpy version 一致）+ `check_install` OK；Windows 真机/Device Guard 未验证，T14））；冻结令仍生效（不加新 surface）。
> 命令 22 / flags 87 / 断言 12 / 动作 9 / 事件 6 **不变**；测试 1201 → **1204**（31 个测试文件）；docs 16 → **7 篇受控** + 9 篇 archive 历史；v0.10.0 已发布（2026-12-24）。

- **发布资产（v0.10.0）**：tag `v0.10.0` + GitHub Release + 离线包 `agent-auto-test-v0.10.0-python-3.12-win_amd64.zip`（**53,849,775 bytes / 51.4 MB / sha256 `f050e94608e82ebf1ee261fd65c16c35ff125539d5485e73b7a0548701e6f230`**；完整含 Node 构建成功；`check_dist` OK + `check_install` OK；默认 install.cmd 仍只装 Node 栈；Windows 真机/Device Guard 未验证，T14）。
- **S1 ADR**：新增 `docs/15-ADR-010-CORE-MODEL.md`（已归档 docs/archive/15-ADR-010-CORE-MODEL.md）：Target / Query·Op / WaitPolicy 统一模型、兼容映射、切片与不变量；`docs/06` 冻结令。
- **S2 Target 单解析器**：新增 `aatpy/core/targets.py`（Target / target_from_locator / target_from_anchor / with_nth / render_node / render_python / render_do / render_do_selector）。`gen.py` / `gen_node.py` 的 anchor / nth 渲染不再正则反解、不再各自拼 nth；`do` 六个 click/fill JS 生成函数从同一 renderer 取 locator；旧 16 anchor 表达式与两栈全文件 golden 逐字节不变。
- **S3 Query/Check + WaitPolicy**：新增 `aatpy/core/queries.py`（Query(field,op,expected) / Check / check_from_assert 覆盖 12 种 legacy 断言 / 无锚点 5 种 + 带锚点 6 种的 `render_check_python/node` 共享渲染；EXPECT_RE 由单源 EXPECT_MARKERS 生成）。新增 `aatpy/core/wait.py`（case / step / runner.options / run --timeout 解析与 `resolve_test_timeout_ms` 优先级、`validate_pytest_case_timeouts`）；`pytest` 下 `cases[].timeoutMs` 改为 gen 直接报错（不再 warning 后忽略）；`UnsupportedAssert` 移 errors.py。**12/12 断言经 check_from_assert，11/11 非 custom 经 render_check**。
- **E1 栈政策**：README / docs 01·02·09·13·06 / SKILL_MD 写「执行器支持矩阵（0.10.0 起）」：**Node 唯一主栈**（playwright-node + CLI 驱动）；**pytest 栈冻结**（旧项目可跑；只修崩溃/安全，不新增字段/不追 parity；0.11 再评估移除）。
- **E2 文档治理**：docs 16 → 7 篇受控（00,01,02,03,06,09,13）+ archive 9 篇历史（04,05,07,08,10,11,12,14,15）；链接/README/CHANGELOG/DELIVERY-PROFILE/tools/tests/aatpy docstring 全部改 archive；`check_docs` 编号允许缺号 + 链接/正文引用扫描 archive；`check_drift` 的 docs/04 事件表 + docs/05 driver 契约仍覆盖（读 archive）；tests 1201→1204。
- **阶段 0（2026-12-23）**：#196 → PR #197 / #198（冻结令、`gen_status` 生成式 README status 块 / 删全局计数正则、benchmark 账本 + 离线 replay 4/4 custom=0）。
- **兼容性**：无新命令/flag/动作/断言/事件/错误码/依赖；旧 plan / config / 生成物 / results 逐字节不变（new 字段仍 additive）；`plan_hash` / lock / `anchorDigest` 算法不变；`do --selector/--nth` CLI 契约不变。
- **不做**：新 surface（冻结）；0.10.0 发布（A3 另批）；真机 13 条 benchmark 复跑/Windows safe-delete 实测；0.11 是否移除 pytest 待评估；#186/#187/#191–#194 backlog 不动。

## v0.9.19（2026-12-23，已发布）· #189 0.9.17 OCR 实测反馈

> Mission `ATO-2026-021`（issue #189）。**已于 2026-12-23 发布**（Human Owner「发布」授权（A3）；PR #190 → `1d641a2`；tag `v0.9.19` + GitHub Release + 离线包 `agent-auto-test-v0.9.19-python-3.12-win_amd64.zip`（**53,839,386 bytes / 51.3 MB / sha256 `23085d3de707ef830a7e193f8409af6586b1b1c9e4635fc9a837260651ff0ec9`**；`check_dist` OK（22 命令与 aatpy version 一致）+ `check_install` OK；Windows 真机/Device Guard 未验证，T14））。**R1 四项 + R2 两项纯文档**；无新命令/flag/动作/事件/错误码/依赖；命令 22 / flags 87 / **断言 11 → 12** / 动作 9 / 事件 6；测试 **1085 → 1126**（**28** 个测试文件不变）；docs 15 篇不变；版本 0.9.19 候选（4 文件 5 处）；旧 plan/config/生成物/results 默认逐字节兼容（新字段 additive）。

- **R1-1 P0-1 safe-delete 默认稳定化**：`init.CONFIG` 的 `runner.options = {"tracing":"off","workers":1}`（`init`/`session new` 无 profile 即安全档；`--profile batch-smoke` 兼容保留且等价）；`DEFAULTS`/`config_ts` 缺省不动（旧 config 输出 `trace: "retain-on-failure"`、无 workers，逐字节兼容）。`triage.safe_delete_hint(run_doc)`（仅 failed 且 error 文本含 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` 或匹配 `Tearing down .*exceeded` 的 case）；`run` Node/pytest 两路径写 results 前算 hint → results 顶层 additive `hints:[{code:"safe-delete-fix",cases,message}]` + `--json` data 同一 `hints` + render「下一步」后 `提示：<message>`；无命中输出不变、旧 results 不迁移。`triage.teardown-timeout.why` 改为 `runner.options.tracing="off"` + `workers=1` → `aatpy gen` → `aatpy run` 的修法；`doctor` 不探测 safe-delete。文件：`aatpy/cli/commands/{init,session,triage,run}.py`、`aatpy/core/triage.py`。
- **R1-2 P0-2 plan 级同名锚点 nth**：`steps[].nth` / `asserts[].nth`（1-based）；steps 限 `fill/click/select/check/upload/hover` 且带 `anchorId`；asserts 限 `visible/hidden/text/value`（`count`/`rowCount` 不接受）；两栈渲染 `.nth(n-1)`（在动作 options 之前）；新 lint 规则 `step.nth` / `assert.nth`；绕过 lint → `content.assert-unsupported`；不改 `anchor.id`/`anchorDigest`/lock 语义（字段进 `plan_hash`，需重新 lock）；无 nth 输出逐字节不变。文件：`core/plan.py`、`core/gen.py`、`core/gen_node.py`。
- **R1-3 P0-3 input value 断言**：`vocab.ASSERTS["inputValueContains"] = {"anchor":False,"expected":True,"pattern":False}`（末尾，断言 11→12）；整页 `input, textarea, select` 的 DOM `.value` 任一 includes（含 hidden/disabled，不按可见性过滤）；固定 5000ms；Node `expect.poll(...timeout: 5000)` / pytest `page.wait_for_function(..., arg=expected, timeout=5000)`；失败文案 `inputValueContains 失败：5s 内页面没有任何 input/textarea/select 的 value 包含 "<expected>"`（只回显 expected）；无 `anchorId` scope、不接受 `nth`（`assert.inputValueContains` / `assert.nth`）；`verify.EXPECT_RE` 认 `expect.poll(`/`wait_for_function(`；triage `assertion-failed` 关键词加 `inputValueContains`；`contains` 旧语义不变。文件：`core/vocab.py`、`core/plan.py`、`core/gen.py`、`core/gen_node.py`、`cli/commands/verify.py`、`core/triage.py`。
- **R1-4 P1-4 `cases[].timeoutMs`**：1–3600000 整数毫秒（bool/float/str/0/负/超界拒，lint `case.timeoutMs`）；Node 在 test 函数体 `try {` 之前生成 `test.setTimeout(ms);`；pytest 校验后不消费（gen stderr `warning: cases[].timeoutMs 只在 Node 执行器生效（pytest 栈忽略；慢步骤可用 steps[].timeout）`）；gen 校验 helper `case_timeout_ms`（非法 → `content.assert-unsupported` 不写）；优先级 `cases[].timeoutMs` > `run --timeout` > `runner.options.timeout` > Playwright 30s 默认；无字段旧输出不变。文件：`core/plan.py`、`core/gen.py`、`core/gen_node.py`、`cli/commands/gen.py`。
- **R2 纯文档**：docs/09 + SKILL_MD 写清 custom（Node）可用 `require('fs')`、`page.request`、`test.setTimeout`、`click({force:true})`、`shot(page,id,102,'说明')`（99/100/101 保留号）与限制；docs/09 写 warm-up（深链前先 goto 业务页两步 goto；当前没有 `preSteps`/`storage`/`init` 字段）。无代码行为变化。
- **文档/计数/资产**：docs/01/02/03/06/09/13 + 页脚/计数 + README + 本 CHANGELOG + `DELIVERY-PROFILE` + 内嵌 SKILL；`tools/check_drift.py` `VOCAB_TOKENS` 加 `inputValueContains`、`SKILL_TOKENS` 加 `inputValueContains`/`timeoutMs`/`steps[].nth`/`cases[].timeoutMs`、`SECTION_TOKENS["run"]` 加 `cases[].timeoutMs`；docs/assets 经 `render_arch.py` 重生成（0.9.19 / 22 / 1126 / 28，两次 sha 相同）；docs 15 篇不变。
- **兼容性**：旧 config（无 options 或 `options:{}`）→ 旧 `config_ts` 输出；旧 plan（无 nth/timeoutMs/inputValueContains）→ lint/`plan_hash`/两栈生成物逐字节同 v0.9.18；旧 facts/旧 results 不迁移；不改 `plan_hash` 算法、`anchor_digest` 算法、`report --check` 判定集合；不新增 flag/命令/动作/事件/错误码/依赖。
- **follow-up（不做）**：P1-5 代码（`preSteps`/`storage`/`init` 深链上下文）、P1-6 force/waitStable、P1-7 「关闭」与「关 闭」空白归一、recon `matchCount`（Packet §8 FOLLOWUP-189-A/B/C/D，另开）；P2、#180/#141/#186/#187 不做。residual：默认安全只对新工程生效（老 config 不自愈）；真实 Windows safe-delete 机器未验证（结构/fake 测试）；`inputValueContains` 只整页/无 scope/固定 5s/隐藏 input 也算；`cases[].timeoutMs` 仅 Node。
- **测试**：新增 41 条（1085 → 1126，28 文件不变）：`test_session/test_node_mode/test_plan/test_gen/test_asserts_multi/test_verify/test_triage/test_run/test_commands/test_drift`。`python3 tools/check.py` → Ran 1126 tests / OK；`check_docs.py` 0 问题；`check_drift.py` OK（命令 22 · 参数 87 · 断言 12 · 动作 9 · 事件 6 · SKILL 同步）；见 `missions/ATO-2026-021/evidence/EVIDENCE-001.md`。

## v0.9.18（2026-12-23，已发布）· VEHCLAIM-8591 实测反馈（#184）

> Mission `ATO-2026-020`（issue #184）。**已于 2026-12-23 发布**（Human Owner「发布」授权（A3）；PR #185 → `034cf73`；tag `v0.9.18` + GitHub Release + 离线包 `agent-auto-test-v0.9.18-python-3.12-win_amd64.zip`（**53,829,502 bytes / 51.3 MB / sha256 `f0e81bba81d8bb35bdbc1385e53894072decafea0e88d4e8122f059521874d74`**；`check_dist` OK（22 命令与 aatpy version 一致）+ `check_install` OK；Windows 真机/Device Guard 未验证，T14））。**无新命令/断言/动作/事件/错误码/依赖；命令 22 / flags 83 → **87**（`run --timeout`、`do --selector`/`--nth`/`--all`；`BOOL` 增 `all`）/ 断言 11 / 动作 9 / 事件 6；**测试 990 → 1085（28 个测试文件，新增 tests-py/test_vehclaim.py）**；版本 4 文件 5 处 0.9.18；`plan_hash`/lock/`anchor.id`/`anchorDigest`/assets 摘要语义不变；旧 config/plan/生成物/results 默认逐字节兼容（新字段 additive）。

- **R1-1 AUTH_TS 接回 evidence auto fixture**：`gen_node.AUTH_TS` 改 `import { test as base, expect, shot } from './evidence'`（删 `@playwright/test` 的 test 导入与单独 shot 导入）；`aria_source(..., auth_state=True)` 仍 `./auth`（spec→aria→auth→evidence 祖先链）；无 authState 输出逐字节不变；旧生成物不迁移（重跑 gen）。
- **R1-2 超时/等待**：`steps[].waitUntil`（仅 goto：`domcontentloaded|load|networkidle`）与 `steps[].timeout`（毫秒 1–600000；goto/fill/click/select/check/upload/hover/waitForResponse）两栈同语义渲染；新 lint rule `step.waitUntil`/`step.timeout`（旧 plan lint 不变）；绕过 lint → `content.assert-unsupported` 不写生成物。`runner.options.{timeout,actionTimeout,navigationTimeout}`（**秒**、非 bool、≤86400、Node-only）→ `runner_timeout_ms` 校验并转毫秒写 `playwright.config.ts`（顶层 `timeout` / `use.actionTimeout` / `use.navigationTimeout`；缺省不写、旧输出逐字节不变；非法 `content.config-bad` 不写文件；pytest 只校验不消费）；`assets.CFG_RUNNER_OPTIONS` 白名单增 3 键。`run --timeout <秒>`：正数 ≤86400，Node 追加 `--timeout=<round(sec*1000)>`，只覆盖 test 级、不改 config/生成物；pytest 栈 `usage.bad-value`（启动前拦）；与子进程 `env.node-timeout`（1800s）是两个旋钮。`main.py --help` 自动追加 `参数：<allowed_flags(command)>`（排序、含全局；不执行命令）。
- **R1-3 error 多行 + triage**：`_error_doc` 旧 3 键 `message/stackFirstLine/signature` 不变；去 ANSI 后出现 `Call log:` 行时 additive `detail`（`\r\n→\n`、strip、≤2000）与 `callLog`（下一行起至空行/`# ` 小节；每行 rstrip；≤30 行、`\n`.join ≤1500，尾部截断）；`run._scrub_run_doc` 对 `detail`/`callLog` 逐项 `scrub_text`。新规则顺序：`test-timeout`(A .4)、`test-timeout-env`(C .3)、`locator-timeout`(A .8) 插在 `rate-limit` 后、`locator-missing` 前；`timeout-no-network` 的 why 删「没有请求记录」；`triage_run` 用 `detail` 分类（否则旧 `message + " " + stack`）、`errorSignature` 不变；`TIMEOUT_RULE_IDS`。
- **R1-4 auth-state 过期预警**：新增 `aatpy/core/auth_expiry.py`（纯函数 `JWT_RE`/`jwt_exp`/`document_exp`/`expiry_iso`/`expiry_from_file`/`warning_for`/`parse_iso`、`EXPIRY_WARN_HOURS=24`；只读 cookies/localStorage/sessionStorage 的 JWT exp，多个取最早，无 exp/坏数据静默；不写 token）；`login` 的 `.aat/login/state.json` additive `expiresAt`（紧跟 savedAt；无 exp 时逐字节同旧；不写 token）；`run`（读 `browser.authState`）、`recon`（单页+批量，解析 auth 目标后）、`do`（读 login/state.json 的 `expiresAt`）在启动浏览器/子进程前 stderr `warning:`（过期/24h 内临期；`auth-state-expired`/`auth-state-expiring` 文案；不改 exit code/results/`--json` stdout）。
- **R1-5 BOM**：`recon._load_pages_file`、`plan.load_plan`/`load_plan_lock`、`config.load_config`、`verify` 读 plan → `utf-8-sig`。
- **R2-1 dialog 幂等 / `--all` / 文案**：`CliDriver.dialog(mode) -> bool`（`requires an open dialog`/`no dialog is open` 大小写不敏感剥 ANSI → 返回 False 不抛；其它 CliError 照抛；`dismiss_dialog()` 不变）；`do dialog` 无弹窗 `ok:true, handled:0, dismissed:false, accepted:false`（exit 0、不再 `env.do-failed`；render「当前没有待处理的弹窗（无操作）」）；`--all` 循环排空（`MAX_DIALOGS_PER_CALL=20`，到上限 `truncated:true` + stderr warning）；data 增 `all/handled/dismissed/accepted/truncated`；audit `ACTION_FIELDS` 增 `handled`/`dialogType`/`dialogMessage`（`--all` 一条 aggregate）；被挡错误解析 `"type" dialog with message "…"`（各截 ≤300）写进该次失败 `browser.action` 与 explore `error` 行；explore `record("dialog", mode, handled, all, truncated)`；`--all` 非 dialog → `usage.bad-value`。
- **R2-2 截图 url/title + 空白识别**：`evidence.ts`/`evidence.py` 的 `EVIDENCE_VERSION` 1→2；shot() 在 waitPageReady 后、screenshot 前 evaluate 取 `url`（TS `redactUrl` / Python `redact_url` 同词表，≤500）、`title`（≤200）、`textLength`、`visibleElements`（宽高>0 且 visibility/display/opacity 可见；cap 9999）；index 行 additive `url/title/textLength/visibleElements/blank`，仅 `blank:true` 加 `warnings:["shot-blank"]`；`blank = (textLength===0 && visibleElements===0)`；evaluate 抛错 → 空/null 且 `blank:false`。`node_runner._shot_index` 与 `run._evidence` 透传新键（旧 index 不变）；`_scrub_run_doc` 洗 `shotIndex[].url/title`；`report` Markdown 证据行 blank 时行尾 ` · 疑似空白（可能未渲染/登录态过期）`（不改 `report --check`、HTML/xlsx）。
- **R2-3 SKILL / `--help` / drift**：`SKILL_MD` 改 `decide --kind scope --file .aat/scope.json --json`（平铺字段 + `scope.example.json` + rationale≥20 字；删 `--payload` 诱导）、补 `--selector/--nth/--all`、`run --timeout`、`runner.options.*`、`steps[].waitUntil/timeout`、`auth-state-expired`、`shot-blank`、snapshot/fill 回读；`check_drift` `SECTION_TOKENS` 增 `run` 与 `do` tokens、`SKILL_TOKENS` 增 `--selector/--nth/--timeout`。
- **R2-4 triage traceHint**：`triage_run(..., tracing=None)`；`tracing=="off"` 且 `ruleHits ∩ TIMEOUT_RULE_IDS` → additive 顶层 `traceHint{code:"trace-off",cases,message}`；cli triage 读 config `runner.options.tracing`（旧键 `trace` 也算，只认显式 `off`）；render 打 `提示：<message>`；其它情况无该键。
- **R3-a `do --selector/--nth`**：仅 click/fill；`--selector` 与文字/标签互斥、`--nth` 正整数 1-based；click selector → `page.locator(css)`（无 nth `.first()`，有 nth `.nth(n-1)`，不做 getByText 启发式）；click 文字+nth → `getByText(text,{exact:true}).nth(n-1)`；fill selector → positional 只剩值、`locator(css).first()/nth`；fill 标签+nth → `getByPlaceholder(label).nth(n-1)`（仍校验可见/readonly）；统一报错文案；data additive `selector`/`nth`，audit target/explore selector；其它动作/非法值 → `usage.bad-value`。
- **R3-b snapshot 7 字段 + fill 回读**：snapshot 每节点 additive `value/placeholder/id/name/href/role/disabled`（截断；href Python 侧 `redact_url`）；`_fill_js` 返回 `{filled, actual}`（selector/nth 同）；do data additive `actual`（≤200）/`valueMatched`，不一致 `warnings:["fill-mismatch"]` + stderr warning（不回显值）；**actual 只进 stdout data（`--json`），不落 explore/audit**（仍 `value:"***"`）。
- **测试/文档/资产**：新增 `tests-py/test_vehclaim.py`（auth exp/JWT、login expiresAt、run/recon/do warning、BOM、7 条真实 error）；改 test_node_mode/test_gen/test_plan/test_triage/test_cli/test_browser_commands/test_clidriver/test_evidence/test_run/test_report/test_verify/test_commands/test_drift/test_parity + `fake_cli.py`（no_dialog、dialog_remaining、fill_actual；fail_dialog 改为真错误）；docs/01/02/03/04/06/09/13 + 其它页脚/计数 + README + 本 CHANGELOG + `DELIVERY-PROFILE` + 内嵌 SKILL；docs 15 篇不变；docs/assets 经 `render_arch.py` 重生成（0.9.18 / 22 / 1085 / 28，两次 sha 相等）。
- **发布资产（v0.9.18）**：tag `v0.9.18` + GitHub Release + 离线包 `agent-auto-test-v0.9.18-python-3.12-win_amd64.zip`（**53,829,502 bytes / 51.3 MB / sha256 `f0e81bba81d8bb35bdbc1385e53894072decafea0e88d4e8122f059521874d74`**；完整含 Node 构建成功；`check_dist` OK（22 命令与 aatpy version 一致）+ `check_install` OK；默认 `install.cmd` 仍只装 Node 栈，可选 `install-python.cmd` 装 13 个 Python 栈 wheels；Windows 真机/Device Guard 未验证，T14）。
- **发布资产（v0.9.19）**：tag `v0.9.19` + GitHub Release + 离线包 `agent-auto-test-v0.9.19-python-3.12-win_amd64.zip`（**53,839,386 bytes / 51.3 MB / sha256 `23085d3de707ef830a7e193f8409af6586b1b1c9e4635fc9a837260651ff0ec9`**；完整含 Node 构建成功；`check_dist` OK（22 命令与 aatpy version 一致）+ `check_install` OK；默认 `install.cmd` 仍只装 Node 栈，可选 `install-python.cmd` 装 13 个 Python 栈 wheels；Windows 真机/Device Guard 未验证，T14）。
- **不做 / follow-up / residual**：R3-c（plan 变量/custom step/凭据 warning，FOLLOWUP-184-A）、R3-d（遮挡快速诊断，FOLLOWUP-184-B）不做；P2 全不做（250 条 Excel、report --append、do batch、login --interactive、log stats、command.end 补写）；#180 R2–R5/#141 不做；不改 `plan_hash`/`anchor.id`/lock/assets 摘要/`report --check` 判定集合；不发版。residual：test 级超时仅 Node（pytest 用 step 级）；`--timeout` 与 `env.node-timeout` 两个旋钮；`networkidle` verify 只剥两种 goto 写法（自定义 snippet 里同写法也豁免）；`blank` 保守（骨架屏/图片页不标；evaluate 失败不标）；JWT 只解三类存储的标准 JWT（不透明 token 不提示）；`detail`/`callLog` 可能含页面文本但已 `scrub_text`；detail 仅 `Call log:` 出现时新增；dialog 文案只在被挡错误里可得；`--selector` 不做可见优先、`--nth` 文字只走 exact；`fill actual` 在 stdout（调用方保存整个 stdout 仍需自审）；v0.9.18 已发布（2026-12-23）。

## v0.9.17（2026-12-22，已发布）· ARIA 语义适配层（#180 R1；含 v0.9.16 全部内容）

> Mission `ATO-2026-019`（issue #180 **仅 R1**）。**已于 2026-12-22 发布**（Human Owner「发布 0.9.17」授权（A3）；含 v0.9.16 全部内容）；tag `v0.9.17` + GitHub Release + 离线包 `agent-auto-test-v0.9.17-python-3.12-win_amd64.zip`。**无新命令、无新 CLI flag、无新断言/动作/事件/错误码/warning code、无新依赖**；命令 22 / 参数 83 / 断言 11 / 动作 9 / 事件 6 不变；`plan_hash` / lock / assets 语义与摘要不变；测试 **943 → 990**（**27 个测试文件**）。

- **配置（opt-in，默认关）**：`.aat/config.json` 的 `browser.aria` 精确形状 `{"enabled": true, "presets": ["gwt"]}`；缺省 / `null` / `enabled:false` = 关；`enabled` 只接受 JSON bool；`presets` 为字符串数组、当前只支持 `"gwt"`、按首次出现去重；`enabled:true,presets:[]` = 只核心规则；只要 `browser.aria` 是对象就做结构校验（未知键/未知 preset/类型错 → 既有 `content.config-bad`，exit 1，字段路径、不回显整个 config）。不写进 `DEFAULTS`；只在 `recon`（单页 + `--from-pages`，`load_config` 后、任何浏览器动作前）与 `gen`（写生成物前；`--dry-run` 同样拒绝）校验；`run`/`verify`/`doctor` 不读，改配置需重跑 `gen`。assets config 白名单放行 `browser.aria.enabled`/`presets`（仍不做 aria 行为校验）。
- **核心补丁 + 最小 gwt preset（原创、clean-room）**：新增 `aatpy/templates/aria/core.js`（ES5 IIFE，只给原本没有 role 的可见控件加 `role` + `data-aat-aria-patched="1"`；不写 `aria-label`、不改文字/class/style/事件/结构；共享守卫：已有 role / 原生语义元素 / `aria-hidden` / 不可见 / 含子交互 / 空名等跳过；通用伪按钮仅 div/span/li，class token / onclick / cursor:pointer，cursor-only 在 table 内保守跳过；MutationObserver 仅 childList+subtree 合并 setTimeout(0) 重扫；窗口版本标记幂等；核心零站点类名）。新增 `presets/gwt.js` 仅 3 条 selector：`.gwt-FilterPopupPanel`→`listbox`、`.gwt-FilterPopupPanel .gwt-Label`→`option`、`.gwt-StackPanelItem`→`button`（只追加 `window.__aatAriaConfig.rules`，不碰 DOM）。新增 `aatpy/core/aria.py`：`aria_init_script(config)` 校验并把 preset(s) 在前、core 在后用 `";\n"` 拼成**一个**字符串。参考 runtime-aria-patch 2.0.0 只有思想借鉴（其 zip 无 LICENSE）；来源/许可边界见 docs/14 与 JS 头注，未复制源码、不声称获得上游授权。
- **recon 注入**：启用时以单一组合脚本一次 `addInitScript`（全帧；preset→core 由同一脚本内顺序保证，不依赖多次 addInitScript 的未定义顺序）。CLI：在既有 open / `apply_storage_state` 成功后 `cli.add_init_script(aria_script)`（`page.context().addInitScript({content})`）并**再 `goto` 一次**（已有 page 也重载；审计沿用 `state-apply`/`open`/`goto`，不新增 action）；pytest：无 auth 在 `new_page` 后、`goto` 前 `page.add_init_script`；有 auth 在 context 的 sessionStorage init 后、`new_page`/`goto` 前 `context.add_init_script`（与 auth init 无执行顺序依赖，两者都注册）；失败沿用既有错误码，不写/不覆盖 facts。`COLLECT_JS` 节点增内存 `ariaPatched`（选择器不扩）；仅启用时 anchor 在 `stability` 后写 `semanticSource: "native" | "patched"`（按元素 marker），关闭时无新键；`anchor.id`/`anchorDigest` 仍只取 `{id: locator}`，locator 变化 `anchor.stale`/`content.anchor-stale` 照常。启用时多一次导航、CLI 会话后续页面持续生效（`do close` 清）等边界见 docs/09。
- **gen 双栈同注入**：Node 启用时生成 `support/aria.ts`（`ARIA_SCRIPT` 可逆等于同一 `aria_init_script(config)` 原文；auto fixture `page.addInitScript({ content: ARIA_SCRIPT })`；spec 改从 `../support/aria` 导入，aria.ts 按 authState 从 `./auth`/`./evidence` 继承；`support/auth.ts` 仍生成且内容不变）；pytest 启用时生成 `support/aria.py`（同一 `ARIA_SCRIPT` + `@pytest.fixture(autouse=True)` 的 `aat_aria_patch(page)` 调 `page.add_init_script(script=ARIA_SCRIPT)`），测试模块多 `from support.aria import aat_aria_patch  # noqa: F401`。默认关不生成文件/不改 import/输出逐字节不变；`--dry-run` 不写盘。
- **文档/计数/资产**：docs/01、02、03、06、09、13、14 + README + 本 CHANGELOG + 内嵌 `SKILL_MD`（browser.aria opt-in 与 R1 边界）；版本 0.9.17（4 文件 5 处）；页脚 16 处 `v0.9.17 · 2026-12-17 · 990 测试`；新增 `tests-py/test_aria.py`（27 文件）；`tools/check_drift.py` 加 aria 配置契约 tokens；`docs/assets` 经 `render_arch.py` 重生成（两次 sha 相等：v0.9.17 / 22 命令 / 990 测试 / 27 个测试文件）；`DELIVERY-PROFILE` 0.9.17 已发布。
- **发布资产（v0.9.17）**：tag `v0.9.17` + GitHub Release + 离线包 `agent-auto-test-v0.9.17-python-3.12-win_amd64.zip`（**53,804,576 bytes / 51.3 MB / sha256 `0259247b8c2e1906ec6cf10ac43821addf5c282099817a377e0044caa740e294`**；完整含 Node 构建成功；`check_dist` OK（22 命令与 aatpy version 一致）+ `check_install` OK；默认 `install.cmd` 仍只装 Node 栈，可选 `install-python.cmd` 装 13 个 Python 栈 wheels；Windows 真机/Device Guard 未验证，T14）。
- **不做 / residual**：**只做 #180 R1**——R2（失败 DOM 快照/证据前移）、R3（vue/jsp preset、playbook、keepFrames/name 清洗）、R4（frame anchor/`frameLocator`/跨帧采集）、R5（retries/flaky）、#141 均不做；不改 plan/lock/assets 语义；无新命令/flag/依赖。启发式可能误伤/漏检；无 name 不转正；不补 label（规则 A/C）、不写 `aria-required`；不监属性变化、不刷新已变文案；全帧注入但 `COLLECT_JS` 仍只主文档；启用时 CLI 多一次导航、init script 对该会话持续生效；页面自带 `data-aat-aria-patched` 可能误判 patched；真实 GWT 站点未验收（离线 GWT-style fixture + 合成 DOM 真实 Chromium 矩阵；缺环境 skip）。v0.9.17 已发布；R2–R5 仍不做。

## v0.9.16（2026-12-17，已并入 v0.9.17 发布）· 截图证据与判定一致：成功用例断言后截图 + minRows 排除空态占位行 + draft 默认空态防护 + 文档

> Mission `ATO-2026-018`（issue #176「截图证据与判定一致」；来源 2026-12-17 用户 bug 报告）。**0.9.16 为候选版本号，无单独 tag/Release，已并入 v0.9.17 发布。**无新命令、无新 flag、无新错误码、无新事件/动作/断言、无新依赖**；命令 22 / 参数 83 / 断言 11 / 动作 9 / 事件 6 不变；**无新 lint 规则 / warning**；测试 **908 → 943**（26 个测试文件，+35）；`report --check` 不加规则、`plan_hash`/lock 语义不变、`rowCount` 不变、`plan fill` 不改。

- **A · 成功用例「断言后」截图**：`aatpy/core/vocab.py` 新增保留步号 `SHOT_STEP_BEFORE=99` / `SHOT_STEP_FAILURE=100` / `SHOT_STEP_AFTER=101`；`gen.py` 新增 `SHOT_AFTER_LABEL="断言后：全部断言通过"`（单一来源，`gen_node` 导入）；两渲染器在 `try` 内、全部断言通过之后追加 `shot(page, caseId, 101, "断言后：全部断言通过")`（Node 为 `await shot(...);`）——每条通过用例恰好一次；**99=断言前、100=失败语义不变**；断言失败走 except/catch 的 100、无 101；动作就抛错时只有 100；`custom` 片段之后依次拍。`report.py` 新增 `shot_step_label(step)`（99→「断言前」、101→「断言后」、其它含 100→「第 N 步」）；`report_markdown` 与 `report_html` 共用（100 仍显示「第 100 步 · 失败」；standalone 继承）；xlsx 不改（step 数字 + label）；证据按 `shotIndex`（执行序）渲染，不按文件名字典序；`shot()` 模板 / `results.json` / `shotIndex` 形状不变。**`report --check` 不加闸门**：通过用例只有 99 的旧 run 照常通过；旧生成物重跑 `gen` 即得 101（不用改 plan / 不用重新 lock）；旧 run 不补 101。代价：每条通过用例多一次 `shot()`（最长约 3 s 等待预算 + 截图；把 `evidence.shotWaitMs` 设为 0 仍可关等待——config 优先于同名环境变量 `AAT_SHOT_WAIT_MS`）。
- **B · `minRows` 只数数据行**：`gen.py` 新增共享 `MIN_ROWS_SELECTOR`（`gen_node` 导入，单一来源）= `table tbody tr:not(.ant-table-placeholder):not(.ant-table-measure-row):not(.el-table__empty-row):not(.v-data-table__empty-wrapper):not(:has(td[colspan]:only-child))`；两渲染器 `minRows` 都用它 + 仍 `.nth(N-1)`（作用在过滤后的数据行上）；`rowCount` 不变（仍 `getByRole('row')` 数所有 row）。排除已知空态/占位/测量行 + 单格 `td[colspan]` 行；正常多列/单列/`rowspan`/多格 `colspan` 数据行仍计入；**单格 `td[colspan]` 的合法数据行（合计/合并/分组）会被排除**（偏保守，文档写清 → `custom`）；未列出的组件多格空态仍可能被数 → `custom`。测试：静态选择器/共享常量/`nth`/`rowCount` 不变 + 真实 Chromium 合成 DOM 矩阵（`MinRowsSelectorBrowserTest`；缺 node/node_modules/Chrome 时 skip，本机实跑通过）。
- **C · `plan draft` 默认空态防护**：`aatpy/core/draft.py::draft_asserts` 从「至少 N 条数据行」抽到 `minRows` 且 `expected` 原文没提「暂无数据」→ 紧跟 `minRows` 补 `{"type":"notContains","expected":"暂无数据"}`；原文提到「暂无数据」不自动补/不重复/不自相矛盾；`至少 0 条` 不抽不补；仍 `draft:true`（可改/删）。**只做 draft**：`plan lint` 不加规则/warnings、`plan fill` 不改（仍按旧 `expected_to_assert` 重写 `assert`，要保留 draft 断言数组就别用 fill 覆盖）、`plan_hash`/lock 语义不变、旧 plan/draft 不迁移。
- **D · 文档/计数/资产**：docs/01、02、03、06、09、13 + README + CHANGELOG + 内嵌 SKILL_MD 写清 99/100/101 截图时机、`minRows` 数据行口径与边界、draft 自动补与 `plan fill` 边界；`#176` 关闭行；版本 0.9.16（4 文件 5 处）；页脚 16 处 `v0.9.16 · 2026-12-17 · 943 测试`；`docs/assets` 经 `render_arch.py` 重生成（两次 sha 相等：v0.9.16 / 22 命令 / 943 测试 / 26 个测试文件）；`DELIVERY-PROFILE` 并入 v0.9.17 发布。
- **不做 / residual**：不判定 CASE-03 / CASE-13 当时最终态（0.9.13 run 无断言后截图，不追溯、不重跑真实环境）；旧 run/旧生成物不迁移、不补 101；`report --check` 不要求 101；`minRows` 不是空态检测器（未知组件多格空态、单格 colspan 合法行 → `custom`）；`rowCount` 不改；`plan fill` 不改；`plan lint` 无 warnings；0.9.16 当时为候选（已并入 v0.9.17 发布）；真实站点「数据延迟返回 → 断言通过 → 101 截图有数据」的完整链路未重放（离线只做合成 DOM 验证）。

## v0.9.15（2026-12-17，已发布）· 测试资源新鲜度：plan lock 绑 facts 锚点摘要 + facts collectedAt/anchorDigest + Excel sha 提示 + assets verify 自洽文案（含 v0.9.14 全部内容）

> **v0.9.15 已于 2026-12-17 发布（含 v0.9.14 全部内容；后续 v0.9.16 → v0.9.17）**：Mission `ATO-2026-017`（issue #168；测试资源新鲜度）+ Mission `ATO-2026-016`（#163；0.9.13 实测三坑）。由 Human Owner 2026-12-17 新指令「发布 0.9.15」授权发布（A3）：tag `v0.9.15` + GitHub Release + 离线包 `agent-auto-test-v0.9.15-python-3.12-win_amd64.zip`；历史已发范围 **v0.1.0–v0.9.15（37 tags / 37 Releases）**。**无新命令、无新 flag、无新事件/动作/断言、无新依赖**；命令 22 / 参数 83 / 断言 11 / 动作 9 / 事件 6 不变；新增 1 条 lint 规则 `anchor.stale`、1 个 content 错误码 `content.anchor-stale`、1 个 warning code `sources-stale`；测试 **871 → 908**（26 个测试文件，+37）；**D `--require-fresh` 不做**。

- **A · `plan lock` 绑 facts 锚点摘要（被引用锚点快照）**：`_canon`/`anchor_digest` 原样搬到 `aatpy/core/anchors.py`（`assets.anchor_digest is anchors.anchor_digest`，同一算法）；`.aat/plan.lock.json` additive `anchorDigest`（被引用锚点 `{id: locator}` 规范 JSON sha256，`sha256:` 前缀）+ `anchorCount`（去重后的被引用锚点数）——仅当 plan 引用了 ≥1 个锚点且每个被引用锚点在当前 facts 都能解析到非空 `locator` 才写两字段，否则都不写（旧 lock 同形）；`hash` 仍只算 plan（语义不变）、`cases`/`lockedAt`/`schemaVersion` 不变；`--json`/render additive（`锚点摘要：…（N 个被引用锚点）`）。`plan lint` 读取 `.aat/plan.lock.json`（缺/坏宽容跳过），末尾追加 **plan 级**违规 `anchor.stale`（`caseId=null`；消息带锁定/当前摘要短前缀与数量、不回显 locator；fixHint 提 `plan lock`）；`anchor.unknown` 优先（有缺失锚点不报 stale）、`lock.hash != plan_hash(plan)` 不判 stale、旧 lock/畸形字段跳过、旧 facts 按 anchors 现算、未引用锚点变化不报；`plan lock` 不传 lock → **不会被 `anchor.stale` 卡死**（可重新 lock 刷新摘要，其它 lint 违规照旧阻断）。`gen`：`assert_lock_matches` 返回 lock dict；在 `check_gen_asset_meta` → `facts-missing` → `plan-changed` 之后、构建/写生成物之前做 `anchor_stale`，不一致 → 新错误 **`content.anchor-stale`**（exit 1；message 含锁定/当前短前缀与 `N 个被引用锚点`；fix 提 `plan lint` / `plan lock` / 不写生成物）；**不写任何生成物、不写 `.aat/gen.json`**，`--dry-run` 同样拦；不自动重绑/不自动重 lock。
- **B · facts 增 `collectedAt` + `anchorDigest`**：唯一写入口 `recon._write_facts`（CLI 单页 / `--from-pages` 批量 / pytest 驱动）统一追加 `collectedAt`（`datetime.now().astimezone().isoformat(timespec="seconds")`，带本地时区偏移）与 `anchorDigest`（**写入的** anchors 的 `anchor_digest`；`--only-text` 按保留锚点、0 锚点 = `anchor_digest([])`、`--no-log` 也写）；失败/跳过页不写/不覆盖；`schemaVersion` 仍 1；`--from-pages` 的 `pages[]` 形状不变；旧 facts 缺字段照常；A 一律按当前 anchors 现算、**不信任**存储的 `anchorDigest`；`collectedAt` 不参与判定（无时间过期规则）；`_meta.pages`/README 不加字段。
- **C · Excel 源 sha 过期提示（一律非阻断、exit 0）**：**C1 `ingest`**：`aatpy/ingest/index.py::stale_inputs(root)` 读旧 `.aat/sources/index.json`（只读宽容：缺/坏/非 dict/`inputs` 非 list → `[]`），把 `inputs[].sha256` 与按 `inputs[].path`（相对项目 root 解析，含 `..`；绝对原样）解析的当前磁盘文件比对（缺文件/目录/读不了 → 静默跳过；剥 `sha256:` 前缀；不按 mtime 判、不改 index）；非 `--probe` 的 `ingest` 在覆盖旧 index 前检测 → 不一致打 stderr `warning: Excel 已变更，请重新 ingest：…`（`--json` 也打）；成功 data additive `staleInputs`（仅非空时出现）；render 追加 `过期提示：Excel 已变更（…）；本次 ingest 已按最新文件刷新 .aat/sources`；本次 ingest 刷新 index → 再跑不再提示；`--probe` 不检测不提示；`warnings`/`index.json` 形状不变；错误码/exit 不变。**C2 `gen`**：`aatpy/core/assets.py::stale_source_paths(root)` 比较当前 index `inputs[]` 与 `.aat/assets-meta.json` 的 `sources` `{path: sha256}`（改 sha / 增删 path 均算，升序）；在全部阻塞检查之后 → 不一致打 stderr `warning: 资产/plan 可能过期：源 Excel 已变更（…）：<paths>；请重新导出资产 …` + `data.warnings` additive `[{"code":"sources-stale","paths":[…],"message":…}]`（仅非空时出现；干净会话无 `warnings` 键）+ render 末尾 `警告：…（paths）`；**非阻断**（exit 0、照常生成、`--dry-run` 同样提示）；无 `.aat/assets-meta.json`（fresh 会话）不比较；meta 无 sources / index 缺或坏 → 静默 `[]`；不读磁盘 Excel（换机器/资产导入不误报）；既有资产/plan 错误先抛；`assets verify` 不做这个比较。
- **E · `assets verify` 只做自洽校验**：`verify_asset` 返回 dict 末尾 additive `"freshness":"not-checked"`（仅 verify；`export`/`import` 不加）；文本第 1 行 `资产校验通过：…` 逐字保留，其后加 `说明：仅自洽校验——校验资产包内 digest / 锚点摘要 / lock / sources 记录彼此一致；不对比线上页面、不读取源 Excel、不检测过期（freshness: not-checked）。`；README「边界与安全」新增自洽校验条目并同步锚点/源文件口径；verify 校验项一个不加不减、仍只读、不比较调用方项目 index/源 Excel；`aatpy verify`（顶层）不改；export/import/现有 verify 断言不回归。
- **文档/计数/资产**：docs/01（阶段 2/3/4/5/6）、docs/02（`## ingest` 过期提示、`## plan` 的 `anchor.stale`/lock 字段、`## gen` 的 `content.anchor-stale`/`sources-stale`、`## assets` 的 `freshness`/自洽边界、错误码总表 +`content.anchor-stale`）、docs/03（facts 两字段、plan.lock 形状与规则表、gen 错误/警告、verify 边界）、docs/06（`#146-P1c` 部分关闭、`#168` 关闭行、G5 017 重生成、当前计数）、docs/07、docs/09（新增「测试资源新鲜度」小节 + 旧口径清除）、docs/13 §7.1/7.2/7.3 重写、README（新增「测试资源新鲜度」段 + 当前版本/计数）、SKILL_MD（新鲜度提示）、CHANGELOG、DELIVERY-PROFILE、WORK-INDEX；页脚 16 处 `v0.9.15 · 2026-12-17 · 908 测试`；`docs/assets` 经 `render_arch.py` 重生成（两次 sha 相等：v0.9.15 / 22 命令 / 908 测试 / 26 个测试文件）。
- **发布资产（v0.9.15）**：tag `v0.9.15` + GitHub Release + 离线包 `agent-auto-test-v0.9.15-python-3.12-win_amd64.zip`（**53,565,679 bytes / 51.1 MB / sha256 `99b142c08995e957925a24eaf90b0c1a16f842c7e07de88ed0688660075c942b`**；完整含 Node 构建成功；`check_dist` OK（22 命令/10 文件/13 wheels）+ `check_install` OK；默认 `install.cmd` 仍只装 Node 栈，可选 `install-python.cmd` 装 13 个 Python 栈 wheels；Windows 真机/Device Guard 未验证，T14）。
- **不做 / residual**：D `--require-fresh` 闸门不做、C 的提示一律非阻断、无新 flag；不做页面指纹/稳定锚点（#146-P1b，`anchorDigest` 相等 ≠ 页面没变）；不做时间维度（`collectedAt` 只记录）；`anchor.stale` 为 plan 级摘要不一致，不定位具体锚点/哪页；旧 lock 不迁移（下次 `plan lock` 才绑定）、旧 facts 不补写；`assets verify` 不比较线上页面/源 Excel/调用方 index；源项目导出资产后 index 再变无提示（源项目无 assets-meta）；`ingest --probe` 不提示；`aatpy verify`（顶层）不查 lock/锚点；未验证：真 Chrome/真站点重采、真 Excel/WPS 保存后的 sha、Windows `..\..\`/跨盘符、多时区/时钟回拨、真实 CI；未发版/未打 tag/未构建离线包。

## v0.9.14（2026-12-17，已并入 v0.9.15 发布）· 0.9.13 实测三坑修复：批量 recon 弹窗/会话 + assets 源路径 .. + batch-smoke profile

> **v0.9.14 已并入 v0.9.15 发布**：Mission `ATO-2026-016`（issue #163；2026-12-17《辅助人管理查询冒烟-测试复盘》）。0.9.14 为候选版本号（无单独 tag/Release），随 **v0.9.15** 一并发布。**无新命令、无新错误码、无新事件/动作/断言、无新依赖**；命令 22 / 断言 11 / 动作 9 / 事件 6 不变；flags **81 → 83**（`init` / `session` 各 +`profile`，非 bool）；测试 **845 → 871**（26 个测试文件，+26）。

- **F1 批量 recon 弹窗 + 会话（CLI 驱动）**：`CliDriver` 新增 `dialog_blocked()` / `_retry_after_dialog()` / `_run_dialog_safe()`；`run_code(..., dialog_retry=False)` **opt-in**（`do click/fill` 默认不变，不吞显式弹窗）；`current_url`/`is_open` 被 alert 挡 → `dialog-dismiss` 一次 + 重试一次；`apply_storage_state` 未开时改走 `open()`（自带 open 后 dismiss），addCookies/addInitScript 用 `dialog_retry=True`，goto dialog-safe + 后置 dismiss；`navigate` 已开 goto 同样 dialog-safe + 后置 dismiss；`_recon_cli` 的 collect（含 0 节点重试）/title 传 `dialog_retry=True`。每次最多重试 1 次；弹窗持续挡 → 仍按既有 `env.cli-failed`/`state-apply` 摘要失败；不新增审计动作/事件/字段。docs/SKILL 的 `--from-pages` 示例统一带 `--session <已登录会话>`（default ≠ login；自动 dismiss 是兜底、复用已登录会话仍是最稳路径）。
- **F2 assets 源路径允许相对 `..`**：`aatpy/core/assets.py` 新增 `_source_path_allowed()`，`_validate_meta` / `_collect_sources` / verify/import（`inspect_asset`）三处共用：允许相对路径含 `..`（如 `../../x.xlsx`、`a/../b.xlsx`、`..\..\x.xlsx`；路径只是来源元数据、绑定靠 `sha256`，不归一/不改写 index）；仍拒绝对路径（POSIX `/…`、Windows 盘符 `C:…`、UNC `\\server\share\…`）；**收紧**：旧规则漏网的 UNC `\\…` / 单反斜杠根 `\x` 现在也拒。`export → verify → import → session new --from-assets` 全通；错误文案改为「必须是相对路径（允许 ..，不能是绝对路径）」（不回显路径值）。
- **F3 `--profile batch-smoke`**：`init --profile batch-smoke` / `session new --profile batch-smoke` 只 merge `.aat/config.json` 的 `runner.options` 两键（`tracing:"off"`、`workers:1`），避开本机 safe-delete 钩子的 trace 清理假红；可与 `--base-url` 同用；**不给 `--profile` 时 config 逐字节不变**、无 `profile` 字段；`--profile` 只认 `batch-smoke`（大小写敏感、trim），非法/缺值/空/非字符串 → `usage.bad-value`（exit 2，mkdir 前）；`--profile` 与 `--from-assets` 互斥、`session adopt` 不支持 → `usage.bad-value`；给了 profile 时 JSON additive `profile`，render 多一行说明；`args` 白名单 `init`/`session` 各 +`profile`（不加 `BOOL`）；SKILL/docs 给出可直接照抄的命令与 safe-delete 说明。
- **文档/计数**：docs/02（白名单表 + `## init`/`## session` + `## recon` 自动 dismiss + `--from-pages` 示例 `--session login` + assets source 行 + `usage.bad-value` 行）、docs/09、SKILL、README、docs/00–12 页脚/当前计数、CHANGELOG；`docs/assets` 经 `render_arch.py` 重生成（v0.9.14 / 22 命令 / 871 测试 / 26 文件）；15 处页脚 `v0.9.14 · 2026-12-17 · 871 测试`；历史账本行（CHANGELOG 旧段、docs/06 旧 mission 行、docs/11/12 历史）不改。
- **不做 / 残留**：不发版/不打 tag/不构建离线包；不做 #141；不改 pytest 驱动 recon、不改 asset digest/绑定语义、不改默认 config（profile 是显式 opt-in，不自动探测 safe-delete）；`is_open`/`current_url` 探测时若已有 confirm 会被自动 dismiss（取舍）；dismiss 后站点 reload 与紧随 run_code 的竞态未在真机覆盖（T14）；跨盘符 `ingest._rel` 回退成绝对路径仍会被拒（既有绝对路径边界，不在 #163 现场）。

## v0.9.13（2026-12-16，已发布）· 探索加速 + 用例资产目录 MVP（含 0.9.10 / 0.9.12 全部内容）

> **v0.9.13 已于 2026-12-16 发布**（后续 v0.9.14 → v0.9.15）：在 0.9.10 稳定里程碑与 0.9.12 报告升级之上，补齐探索加速（#140）与用例资产目录 MVP（#146）。0.9.10 已发布；0.9.11 并入 v0.9.12；0.9.12 已发布；本版 v0.9.13 已发布（tag + GitHub Release + 离线包，由 Human Owner 2026-12-16 授权；A3）。

### ATO-2026-008（2026-12-16）· #140 探索加速：O1 批量 recon / O2 锚点文案过滤 / O3 无锚点快路径 / O5 pytest --headed

Mission #150 / Task #151 / issue #140；feature / medium / A2；单 PR；版本保持 **0.9.12**；无 tag/Release/dist；无新依赖/命令/事件/动作/断言/测试文件。测试 **756 → 787**（26 个测试文件）；flags **74 → 76**；命令 21 / 断言 11 / 动作 9 / 事件 6 不变。

- **O1 批量 recon（`--from-pages`）**：保留单 `--url` 旧行为；新增 `--from-pages <file>`（数组或 `{"pages":[...]}`，兼容 `smoke --pages`/只读 `title`/`targets`/`needsRecon`；`url`/`href` 至少一个）；`--url` 与 `--from-pages` 互斥、`--name` 仅单页；相对 URL（`#`/`/` 开头）用 `baseUrl`（无/坏 → `usage.bad-value`）；页名 显式 `name` > URL 末段 > `page-NN`（`title` 不参与）、重名 fail-fast；仅显式 `needsRecon:false` 跳过；串行、逐页捕获 `AatError` 继续；恒批量形状 `pages[]` + `summary{total,ok,failed,skipped,anchors,warnings}` + `errors[]`；成功写 facts、失败/跳过不写不覆盖旧 facts；全部成功/全跳过 exit 0，任一失败 exit 3 且 `--json` 仍输出 aggregate；共享预检/auth 目标错沿既有 2/1/3；有执行页时整批一次 `browser.session`、auth 只加载一次；CLI 每页 `state-apply` keep-open、pytest 每页自开自闭+`close`；跳过页无动作；全跳过不建 browser.session/不加载 auth/不启浏览器 + `warnings:["all-pages-skipped"]`；`--no-log` 无日志、facts `runId=null`；URL/错误/audit 脱敏（pytest 无 auth 的 `open`/`collect` target 也 `redact_url`）；不新增事件/动作（21/11/9/6）。
- **O2 锚点按文案过滤（`--only-text` / 页面 `targets`）**：`--only-text` 支持 `,`/`，`、trim/空白归一/拉丁 casefold/CJK 原样/OR；空 → `usage.bad-value`；**不新增 `--targets` CLI**；页面 `targets` 只读、CLI 显式覆盖（不并集）；dedupe 后按 anchor `name`（截 40 字）子串匹配；保留原 ID/顺序/空号；`stats.nodes` 不变、`stats.anchors`=保留数；仅过滤时 additive `filter{targets,before,kept,dropped,source}` + 非空 `warnings`；未过滤 facts 逐字节不变；过滤后 0 锚点写 0 facts + `filter-no-match` + stderr/render + exit 0（不触发 0 节点重试）；>10 仅 `filter-over-target` 不截断；targets 脱敏入库、不进 audit/log（`redact_argv` 打码 `--only-text`）；`schemaVersion 1`；消费者只见保留锚点、旧 plan 引用被过滤锚点 → `anchor.unknown`；006 安全边界不变（未改 redact 核心）。
- **O3 无锚点快路径（文档/SKILL/README only）**：断言 `url`/`contains`/`notContains`/`minRows`/`custom`、动作 `goto`/`waitForResponse` 不需要锚点；仅 case 全部步骤/断言无锚点时可 0 次 recon；不写自动跳过；`smoke --pages` 示例；`plan draft` 仍 `draft:true`；docs/02/03/07/09/README/SKILL 同步。
- **O5 pytest `--headed`**：`runner.build_command(..., headed=False)` 末尾条件追加 `--headed`；`run.py` 传 `headed`；`runner.options.headed`/`run --headed`/`smoke --headed` 生效；`--no-ask` 优先；非 headed pytest 命令逐元素/逐字节不变；Node/`--workers`/`--trace`/默认 headless/login/do/recon 不变；docs/02 pytest 行 `[--headed]`、docs/09/README/SKILL。
- **兼容/计数/G5/profile/004/002/T14**：单 `--url`/默认/JSON/render/facts/退出/audit/默认页名/0 节点重试/auth 不变；0.9.10/0.9.12 回归；756→787（26 文件，+31）；flags 74→76；15 页脚；13 文档/74 链接/15 引用/104 文件（实际）；**G5 统一 v0.9.12 / 787**（修复 assets v0.9.0/660 与 docs/00:27/08:75/06:162 v0.9.2/756 基线漂移；重跑 renderer 两次/XML/HTML/顺序/旧词/视觉；保留 004 当时 649 项、0.9.2 时 756 历史）；profile Next review 补 006 9+1+1（main `49400675911` 40 s）、007 3+1（main `49410377396` 45 s；PR #109 → `cc9ec11`）、008 目标 1+1；004 清单；002 矩阵（无 redact 核心改动，仅新增批量/过滤/审计边界；006/007 矩阵 N/A）；T14（真桌面窗口/真 Chrome+pytest headed/Win/性能收益口径等）不伪造；O4/默认不开窗/#141/#146 登记 residual；历史 docs/11/12 仅计数/页脚、旧 CHANGELOG 不改写；无 tag/Release/dist；单 PR。

### ATO-2026-009（2026-12-16）· #146 用例资产目录 assets MVP：白名单导出/导入/校验 + 来源标记 + 运行对比

Mission #153 / Task #154 / issue #146；feature / medium / A2；单 PR；版本保持 **0.9.12**；无 tag/Release/dist；无新依赖/事件/动作/断言/测试文件/redact 核心改动。命令 **21 → 22**（新增 `assets`）；flags **76 → 81**（`to`/`from`/`into`/`from-assets`/`compare`，均非 bool）；断言 11 / 动作 9 / 事件 6 不变；测试 **787 → 845**（26 个测试文件，+58）。

- **第 22 命令 `assets`**：`assets export --to <dir>` / `assets import --from <dir> [--into <dir>]` / `assets verify --from <dir>`；无 `--force`、无位置参数、无双入口；`--to/--from/--into` 非 bool、空/缺值/不适用 flag/未知子命令按 usage 2；`verify` 只读；`export` 目标不存在/空 + 同父临时目录 rename（不覆盖/不删/失败清理）；`import` 目标空/不存在或 root 仅 `.aat/logs`（保留 logs）；不写 session/scaffold/tests。
- **白名单/凭据**：资产布局严格 `README.md`、`_meta.json`、`plan.json`、`.aat/config.json`、`.aat/plan.lock.json`、`.aat/decisions/<scope>.json`、可选 `.aat/sources/{cases,manual,index}.json`、`.aat/facts/*.json`（仅 JSON，无 PNG）；登录态/运行产物（auth-state/login/runs/logs/explore/questions/evidence/test-report/node_modules/tests/support/旧结果/PNG）只跳过 + warning（`login-or-run-artifacts-skipped`/`unknown-source-entry-skipped`/`facts-non-json-skipped`）；允许内容/白名单目录/资产目录凭据 → `content.asset-credential`（URL userinfo/敏感 query、凭据键、cookies+origins、凭据文件名/symlink/越界；不回显值）；`browser.authState` 导出时剔除 + warning `browser-authState-stripped`、资产内仍含则拒；config 白名单 + 规范 JSON（未知非凭据键剔除 + `config-unknown-key-stripped`）；误报负例（`***`/`phone=`/`密码错误`/`passwordPolicy`/`tokenCount`/scope account/url/acceptance/sources path）放行；`assets` 路径 argv 与 `session --from-assets` 打码，错误/日志/JSON/README/meta 不含凭据值/绝对 home。
- **摘要/绑定**：`sha256-manifest-v1`（内容文件排除 README/_meta；config 规范 JSON、其余原样字节；`sha256:`；同内容同 digest）；`_meta.sources` 绑定 `.aat/sources/index.json inputs[].sha256`（源 Excel 不入包）；anchor `{id: locator}` 规范 JSON sha256 写入 `_meta.pages`（导出时计算；008 过滤 facts 按保留锚点、字节不变）；verify/import/from-assets/gen 对缺页/多页/摘要不符 → `content.asset-anchor-mismatch`（gen 新页 fresh 允许、旧会话无 meta 行为不变）；lock 原样带入保留 `lockedAt`、不重算/不自动 lock；导出要求已有 lock+scope+`lock.hash==plan_hash(plan)`（`content.asset-lock-mismatch`/`scope-missing`）；三次 `session new --from-assets` 的 plan/lock/digest 全同。
- **`session new --from-assets`**：先完整校验资产再建目录；`--name` 可省（默认资产目录名去 `.assets`，空→`from-assets`）；`--dir` 可配；**`--base-url` 与 `--from-assets` 互斥**（usage 2）；`session.json.assetSource{assetDir,assetDigest,importedAt,pages}` + `.aat/assets-meta.json`；失败清理新目录；`--name` 缺省/给定；无 `--from-assets` 的既有 session 行为/输出不变。
- **provenance → results → report**：`run`（Node/pytest/smoke/pipeline/`--no-log`、失败/collectError 前）写 additive `provenance{mode:fresh|from-assets|mixed, assetDigest, importedAt, freshReconPages}`；无资产=fresh；有资产且无新/变页=from-assets；新页/改页=mixed（升序）；meta 坏/缺 → `content.asset-invalid` ∩ session/meta digest 不一致 → `content.asset-digest-mismatch`（不写/不覆盖旧结果）；**旧 results 无 provenance 不改写，旧报告 md/html/xlsx/standalone/json 逐字节不变**；新 run 报告在 `- 结果：` 后增 `- 来源：fresh（覆盖范围声明，非质量标签）` / `from-assets · 资产 sha256:<digest>` / `mixed · 资产 sha256:<digest> · 新增/变化页：a、b`（HTML meta 行/standalone/xlsx 汇总末尾行/`--json` `provenance` 同源）；`--check`/setup/fingerprint/5 sheet 不变。
- **`report --compare <baseRunId>`**：独立 `<outDir>/compare.md` + `--json` `comparePath`/`compare` + 文本 `对比：`；**默认 summary/html/xlsx/standalone 与不传 compare 时逐字节相同**；差异不失败（`--check` 仍只看当前 problems）；缺 base → `content.run-not-found`、无 current → `content.no-run`、坏 JSON/根/cases → `content.run-bad-json`、无值/空 → `usage.bad-value`；schema `{schemaVersion,baseRunId,currentRunId,sameRun,summary, cases{baseTotal,currentTotal,fixed,regressed,new,removed,unchanged,changed}, provenance{base,current,sameAssetDigest,changed}, collectError, warnings}`；case 按 id 聚合（重复取首次 + `duplicate-case-id`）；固定 compare.md 模板（汇总/状态迁移/来源/collectError 布尔/“差异不构成质量结论；独立文件不改变默认报告”）；不含原始 error/stderr/title/凭据（`scrub_text` + base secrets）；不传 `--compare` 不写/不删旧 compare.md。
- **新错误码**：`content.asset-{missing,invalid,credential,digest-mismatch,anchor-mismatch,lock-mismatch,target-invalid,target-not-empty}`、`content.run-bad-json`、`usage.unknown-subcommand`（assets）入 docs/02 错误表；复用 `content.plan-missing`/`plan-bad-json`/`scope-missing`/`config-bad`/`content.no-run`/`run-not-found`。
- **CODE-REVIEW-001 B1–B3 修复（同轮，docs/profile/code/tests）**：**B1** `sources.columns.*` 整棵子树放行（`expected`/`steps`/任意列名键；值仍做凭据扫描；不再误报 `config-unknown-key-stripped`；export→verify→import→from-assets→gen e2e 通过）；**B2** `session new --from-assets` 的 `--dir`/目标位于资产目录内（含 `assetDir/sessions`）在 `mkdir` 前 `content.asset-target-invalid`，不在资产目录内建会话/不污染资产；**B3** from-assets 的 `content.session-exists`/`--dir 不是目录` 错误改相对路径（不回显绝对 home），成功 JSON 的既有 `path`/`sessionsRoot` 作为兼容例外写入 docs/02/002（`assetInfo`/`assetSource`/README/meta/错误保持相对），`--dir` 加入 audit argv 打码；**O1** 源 `.aat`/plan/config/lock 符号链接一律 `content.asset-invalid`；**O2** Node provenance 改为与 pytest 同键序（`summary`→`provenance`→`cases`）+ Node 测试；**O3** profile 009 记实际 2 成功 PR runs（76/74 s）+ main pending、`final-audit` 清 traceback；**O5** `credential` 文案、symlink→credential/invalid 优先级、凭据文件名/键边界（`facts/token.json`/列名键 `password` 拒；值 `Token`/`Password`/`密码错误` 放行）与负例测试、`session adopt --from-assets` 拒、资产 `.aat/decisions/` 仅允许 `meta.scopeDecision` 一个文件；**O4** 文档说明 `assets import` 只落资产/不含 scaffold，完整会话用 `session new --from-assets`；测试 834→845（+11，既有 26 文件）。
- **文档/计数/G5/profile**：docs/02（22 命令/`## assets`/参数白名单/`session`/`report`/错误表）、docs/03（资产布局/digest/anchor/lock/provenance/compare；Node/pytest 同键序）、docs/04（无新事件；argv/路径脱敏）、docs/06（#146 关闭 + 多环境/页面指纹/过期提示/压缩截图/稳定 ID/来源过期/compare 入 HTML·xlsx 延后 + owner/trigger；G5 0.9.12/22/845/26；保留 008 0.9.12/21/787 与 004/0.9.2 历史）、docs/07/08/09、README、SKILL、docs/00/01/05/10/11/12 计数/页脚；15 页脚；docs 计数按实际；**008 DECISION-002 单源**（版本保持 0.9.12、无新版本号/tag/Release、old→new、新错误码入表、profile 008→3+1、009 账本）；profile 008 修正 **3+1**（PR 85/77/65 s + main `49799048326` 74 s，PR #152→`6c19671`）+ 009 账本/CI/PR；004 清单；002 矩阵；008/009 T14 不伪造；历史 docs/12 §十一/docs/11 正文/旧 CHANGELOG 不改写；无 tag/Release/dist；单 PR。

- **发布资产（v0.9.13）**：tag `v0.9.13` + GitHub Release + 离线包 `agent-auto-test-v0.9.13-python-3.12-win_amd64.zip`（**53,548,287 bytes / 51.1 MB / sha256 `dc155b844f35c709…`**；完整含 Node 构建 + `check_dist`/`check_install` 通过；Windows 真机/Device Guard 未验证，属 T14）。

## v0.9.12（2026-12-16，已发布）· HTML 测试报告升级：灯箱预览 + 导出 Excel + 单文件可分享 HTML

Mission `ATO-2026-015`（issue #142）。

- **R1 图片灯箱预览**：`report.html` 点缩略图 → 浮层放大；上一张/下一张、←→、ESC / 点遮罩关闭、caption；纯内联 JS/CSS（无 CDN）；原链接保留
- **R2 导出 Excel**：`report --xlsx` → `<outDir>/report.xlsx`（纯标准库 zipfile+OOXML，不新增依赖）；5 个 sheet：汇总 / 用例明细 / 失败归因 / 覆盖 / 证据索引；数字与 summary.md 一致、不另造字段；不嵌截图；JSON 回 `xlsxPath`
- **R3 单文件可分享 HTML**：`report --html --standalone` → `report-share.html`（CSS/JS 内联 + 截图 base64 内嵌，不依赖 `evidence/`；trace/事件流/原始 results 不内嵌）；同时写普通 `report.html`；CLI 报大小；JSON 回 `standalonePath` / `standaloneBytes`
- docs/02 report、docs/09、SKILL、CHANGELOG；README/页脚；测试 746 → 756


## v0.9.11（2026-12-16，已并入 v0.9.12）· 0.9.10 反馈跟进：ingest 误判回归 + plan 断言草案 + minRows

Mission `ATO-2026-014`（issue #143；反馈核对包：两轮 0.9.6/0.9.10 会话）。

- **R1 ingest 回归（0.9.10 引入）**：「说明与复用」sheet 被当用例表（13→28 条噪声）→ 表头判定收紧：必须命中 **`id` 或 `title`**；表头单元格必须是**短词**（原样 ≤40 / 归一 ≤30 字）；`ingest` / `probe` 新增 `--sheet <名>`（可逗号分隔，没找到 → `sheet.not-found` warning）
- **R2 `plan draft` 断言草案**：从 `expected` / 未识别列抽断言——`url`（预期URL(hash) 列）、`minRows`（「至少 N 条数据行」）、`contains`（功能名 / 引号文案）、`notContains`（错误文案 / 「不出现「X」」）；等待型 `minRows` 排最前；抽不出 → 仍 `visible` 占位 + `draft:true`
- **R3 新断言 `minRows`**：表格至少 N 行（`table tbody tr` 第 N 行可见，自动等待）→ 不再写 custom 轮询；两执行器 + lint；`expected` 必须 ≥1 整数
- **R4 断言顺序**：docs/SKILL 写明「assert 数组按序执行，等待型断言放最前」（0.9.10 反馈的 CASE-13 竞态）
- **R8 `fingerprint.runner`**：`audit._fingerprint()` 不再写死 `pytest` → 取 `runner.kind`（playwright-node / pytest）
- docs/01、02、03、07、09、SKILL、README/页脚；测试 728 → **746**

## v0.9.10（2026-12-16，已发布）· 0.9.6 报告（辅助人管理查询冒烟 13 条）：定位可靠性 + 批量冒烟余项

Mission `ATO-2026-013`（issue #136）。0.9.7–0.9.9 已修的不重做；本轮补报告里剩下的：

- **2.1 余项**：`to_anchor` 对 `role + name` **默认 `exact: true`**（name 空白归一；>40 字截断时不加）→ 隐藏/未入锚点同名（「诉讼查询」）也挡住；移除 `disambiguate_exact`（只看锚点间子串，看不到隐藏元素）。
- **2.2**：`do click <文字>` 精确+可见优先 → 精确 → 可见 → 任一；找不到立即报错 + 候选清单（不再 `getByText().first()` 点隐藏节点/空等 30 s）。
- **2.3**：`do fill` 可见/数量校验 + 候选清单；readonly 明确提示。
- **2.4**：`plan lint` `smoke.too-many` 的 fix 给出 `guards.maxP0` 改法（`≥N`）。
- **2.5**：`ingest` expected 同义词加「通过标准」「验收标准」「通过条件」。
- **1.1 余项**：Node `runner.options.workers` → `playwright.config.ts` 的 `workers`；`run --workers <n>` / `run --trace <mode>`。
- **P2**：`do --timeout <秒>`；`status` 全完成提示看 report.html；docs 补 PowerShell `$LASTEXITCODE`（`;` 串联只看最后一条）。
- docs/03、docs/07、docs/09、docs/02、docs/01、docs/12 §十一、SKILL；测试 713 → **728**。

## v0.9.9（2026-12-16，已并入 v0.9.10）· 0.9.x 反馈收口：失败兜底截图 + 话术 + 验收清单

Mission `ATO-2026-012`（issue #133）。把今天五轮反馈（#127–#131）的**遗留项**收口：

- **T2 失败路径兜底截图**：生成的 Python / Node 用例主体包 `try/except`（Node `try/catch`）——动作/断言抛错时先
  `shot(page, caseId, 100, "失败")` 再 re-raise。之前 `goto` 一抛错后面的 `shot` 还没执行 → 失败没截图
  （safe-delete 环境 trace 也被关时就是裸 error）。`step=100` = 「失败」（`99` 仍是「断言前」）。
- **T3 Excel 冒烟话术**：`docs/archive/07-INPUTS.md` 新增「冒烟用例怎么写（Excel 话术）」——步骤 / 预期 / 空态豁免 / 路径 / 边界 + 照抄示例。
- **T4 同名锚点 strict 残留**：结论 = **不改**（自动 `.first()` 是替用户猜元素；docs/12 记录 + 测试钉住行为）。
- **T5 `recon --auth-state` 注入未定位**：维持未定位（R4 安全口径隐去原文 + 无真机环境；不编造修复）。
- docs/12 §十：本轮收口 + **下一轮真机复测验收清单**（0.9.4–0.9.9 逐项勾）；docs/03 `step=100`；docs/09 一句；SKILL 两句。
- 测试 709 → 713；版本 **0.9.9（候选，未发版 / 未打 tag）**。

## v0.9.8（2026-12-16）· 锚点 exact 消歧（0.9.6 反馈：查询按钮 strict mode 命中 2 个）

0.9.6 另一轮复测：8 条断言无报错、页面正常，未发现业务 bug。新 bug 是**锚点模糊匹配**——
`recon` 把「查询」按钮和折叠头「查询派工人员信息」都收成 `getByRole('button', { name: '查询' })`；
`getByRole` 的 name 默认子串匹配 → strict mode 命中 2 个元素（该轮用 `exact: true` 的 custom 点击绕过）。

- `anchors.disambiguate_exact()`：当某锚点 **name 是另一个锚点 name 的子串**时，给短的那个加 `exact: true`
  （locator 带 `getByRole(..., exact: true)`，锚点多一个 `exact: true` 字段）；无冲突的锚点保持原样。
- Node gen：`anchor["locator"]` 原样（已带 exact）；Python gen：`anchor_expr()` 读 `anchor.exact` →
  `page.get_by_role("button", name="查询", exact=True)`。
- docs/03 加 `exact` 字段说明 + 残留（同名锚点 dedupe 后仍会 strict 命中多个，exact 救不了）；
  docs/12 §九 记录本轮反馈；测试 707 → 709。

## v0.9.7（2026-12-16）· 0.9.6 复测反馈：大 auth-state / runId 对齐 / trace 开关 / 退出码

来源：用户 0.9.6 复测截图（工具 bug 3 条 + 环境冲突 + 慢点 + 流程性卡点）。关键实证：**把 trace 设 off → 8/8 全绿、43 s**（此前 451 s、8 条全红，全是 safe-delete 拦 trace 清理导致 teardown 超时）。

- **大 auth-state 不再撑爆命令行**：`CliDriver.run_code` 的 JS 超 6000 字符 → 写临时文件 + `run-code --filename=`；WinError 206 不再误报 `env.cli-missing`（找不到 node），改报 `env.cli-too-long`。
- **runId 对齐**：`run` 的 `results.json` runId = 本次命令的审计 runId（`--no-log` 才自生成）→ `log show <runId>` 不再 `content.run-not-found`，能看事件 + results。
- **Node 执行器的 trace 可配**：`runner.options.tracing` 对 Node 也生效（gen 写 `playwright.config.ts` 的 `use.trace`，缺省 `retain-on-failure`，可 `off` / `on` / …）；写在 config 里，gen/pipeline 不再覆盖手改。triage `teardown-timeout` 提示里带这个开关。
- **PowerShell 退出码被吞**：`--json` 错误输出新增 `exitCode` 字段；文档写明看 stderr `code:` / `error.code` / `exitCode`。
- docs：docs/02（错误输出/退出码说明/config tracing/env.cli-too-long/runId 对齐）、docs/09（safe-delete trace 开关、大 auth-state、PowerShell 退出码）、docs/12 §八（本轮反馈复盘）；测试 700 → 707。

未验证：仅离线测试，未在真实 Windows/测试环境复跑。

## v0.9.6（2026-12-16）· 采纳另一用户 0.8.1 的截图等待开关

评估了 `agent-auto-test-0.8.1-变更说明.md`（另一用户基于 0.8.0 的本地修复：截图前稳定等待）。方向与 0.9.5 一致，采纳 3 点：

- **`evidence.shotStabilize`**（`off` / `load` / `load+frames`，默认 `load+frames`）→ `AAT_SHOT_STABILIZE`：
  `off` 不等；`load` 只等 load；`load+frames`（默认）＝ 0.9.5 的 load → iframe load → DOM 稳定。
- **`evidence.shotFullPage`**（默认 `true`）→ `AAT_SHOT_FULL_PAGE`：iframe 页面整页截图效果不好时可关。
- **`shotReadyTimeoutMs` 作为 `evidence.shotWaitMs` 的别名**（兼容他们配置里的键名）。
- 新增 `config.shot_env()`：两套执行器（pytest / Node）共用一份 env 生成，不各写一套；两个证据模板的 `shot()` 按
  `AAT_SHOT_STABILIZE` 选策略、`full_page` 读 `AAT_SHOT_FULL_PAGE`。
- docs/02 配置表、docs/09「截图稳定性」、docs/12 §七（0.8.1 变更说明评估）同步；测试 699 → 700。

不照搬：verify 禁用词做法（已一致）、其「report rmtree 被 safe-delete 拦」known issue（我们 main 已是不批量删除、直接覆盖，不复现）、
`_shot_env` 各自写一份、iframe 读 `contentDocument.readyState`（跨域会跳过）→ 我们走 Playwright frames + DOM 稳定、IT 白名单/版本属其分支事务。

## v0.9.5（2026-12-16）· 0.9.3 实测反馈：报告头 / 截图时机 / 诊断 / 配置

来源：用户 `测试过程-卡点慢点Bug总结.md`（会话 `20261216-131840-vclmop查询冒烟`，aatpy 0.9.3）。
8 条断言都过了但全被判失败——本机 IDE safe-delete 钩子让 context teardown 超时（环境问题）；另有一批工具能力缺口。

- **报告头（展示 bug）**：`环境：- · chrome · playwright-node · Python -` → Node fingerprint 补 `os` + `baseUrl`；
  `report` / `report_html` 共用 `env_summary()`：`baseUrl · os · browser · runner [· Python x]`，无 Python 信息不再写 `Python -`；
  `fingerprint.baseUrl` 写盘前脱敏。
- **截图时机**：`shot()` 截图前等页面就绪（load → iframe load → DOM 稳定 = body 有文本且文本长度/节点数连续不变；
  总预算 `evidence.shotWaitMs` 默认 3000ms，由 `AAT_SHOT_WAIT_MS` 透传给 pytest / Node 两套执行器；超时兜底不打断用例）。
  未用 `networkidle`（verify 禁用词）。
- **失败归因**：`triage` 新增规则 `teardown-timeout`（`Tearing down … exceeded` / `browserContext.close` / `safe-delete` /
  `genie-trash` / `ETIMEDOUT` → C 候选 0.8）——0.9.3 实测的 8 条误红自动有候选，不必人工硬判。
- **诊断**：`log show <run-id>` 附带 `results`（summary + `cases[].error` + `collectError` + `setup`）并渲染「运行结果」，
  失败 error 直接可见（此前只有审计事件，模型只能手扒 `results.json`）。
- **配置落盘**：`session new` / `init` 支持 `--base-url <url>`（写 `.aat/config.json` 的 `baseUrl`，非法值在 mkdir 前报错）；
  登录成功自动把 `browser.authState`（`--save` 路径）与空/演示默认时的 `baseUrl` 写回 `.aat/config.json`
  （gen 才会生成 `support/auth.ts`；已配的 `baseUrl` 不覆盖）。
- **recon 锚点加 `css`**（additive）：`#id` → `[data-testid=…]` → `tag[name=…]` → `tag[placeholder=…]` → `tag[aria-label=…]` → `tag`。
- docs：docs/01 gate、docs/02（log/init/session/login）、docs/03（fingerprint/anchor css）、docs/09、docs/12 第六节（本轮反馈复盘）。
- 测试 684 → 699。

未做：teardown 慢的根因在本机 safe-delete 钩子（环境，非 aatpy）；`new_page`/`list_pages` 是 chrome-devtools MCP 行为（0.9.4 起登录不再需要它）；
`plan lock` 前显式人确认属技能流程（本轮回调记录为流程简化）。

## v0.9.4（2026-12-16）· login 自动识别登录表单（selector 可省略）

反馈：另一用户用 v0.8.0 时，`login` 的 5 个 CSS 选择器拿不到 —— `recon` facts 只有 `getByRole(...)`，
`do snapshot` 只有 tag+text 且不列验证码 `<img>`，模型只能猜（vclmop 那次）或去用 chrome-devtools MCP（掉出 skill）。

- **`login` 自动识别登录表单**（`aatpy/cli/commands/login.py`：`FORM_PROBE_JS` + `classify_login_form`）：
  打开登录页（或续跑时已开会话当前页）探一遍 `input`/`button`/`img` 的属性与位置，按
  placeholder / name / id / aria-label / alt / src 文案 + 距离认出 用户名 / 密码 / 验证码输入框、
  验证码图片、提交按钮，产出 CSS 选择器。`--user-selector` / `--password-selector` /
  `--captcha-selector` / `--captcha-input` / `--submit` 全部**可省略**；
  优先级 **显式 flag > question.json > 自动识别**；识别出的选择器写进 `question.json`，续跑不用再给。
- **校验时序**：缺 selector 的检查延后到「开页面 + 自动识别」之后（给了 `--user`/密码来源却连自动识别都
  找不到用户名/密码框 → `usage.missing-arg` 并提示补 `--user-selector`；验证码流程凑不齐三件套 →
  `usage.missing-arg`）；给了 selector 却没给对应值仍在启动浏览器前拦。
- **SKILL**：登录段落改成「一般只需 `--user` + `--password-env`」；「卡住时的替代路径」补一条：
  页面 DOM 信息只用 `aatpy recon` / `do snapshot` / `do shot`，**不要用 chrome-devtools 等外部浏览器 MCP 工具**。
- **docs**：docs/02 login 契约、docs/09 USAGE 同步；测试 678 → 684（fake CLI 加 `__aatFormProbe` 分支 +
  `LoginAutoDetectTest` 6 条：vclmop 表单分类、无 selector 首次登录、显式覆盖、自动识别后续跑、
  question 缺 selector 时续跑再识别、识别不出仍 usage.missing-arg）。

## v0.9.3（2026-12-16）· vclmop 查询冒烟案例的工具缺陷修复

来源：用户导出的 `20261216-110037-vclmop查询冒烟` 会话（复盘见 [`docs/archive/12-VCLMOP-SMOKE-CASE.md`](docs/archive/12-VCLMOP-SMOKE-CASE.md)）。
8 条查询类冒烟两轮全红（0/8），主因是登录态交接与归因/报告链路的工具缺陷，不是页面功能失败。

- **Node 执行器 `cases[].error` 回归契约**：`_cases_from_report` 之前写裸字符串（带 ANSI），
  `triage` 按 dict 读 → `AttributeError: 'str' object has no attribute 'get'`
  （`pipeline --check` / `triage` / `triage --apply` 全崩）。现在归一为
  `{message, stackFirstLine, signature}`（去 ANSI、`signature` 数字归一）；`triage_run` 兼容旧
  results 的字符串 error；`classify` 先 strip ANSI（不洗色码断言规则 0 命中）。旧 results 不重跑也能 triage。
- **`save_state` 的 sessionStorage 真的能抓到了**：原 dump JS 跑在 CLI `run-code` 的 Node vm
  上下文里（只暴露 `page`），直接引用 `location`/`sessionStorage` → ReferenceError 被
  `try/catch` 吞掉 → 恒返回 `{}` → auth-state.json 永远没有 sessionStorage →
  Node 执行器的新 context 落 `#/login`。改成 `page.evaluate(...)` 在页面上下文读
  origin + sessionStorage。已用真 `@playwright/cli` 0.1.26 + Chrome 本地复现验证。
- **`do snapshot` 恢复可用**：run-code JS 多一个 `)` → `SyntaxError: Unexpected token ')'`；
  修正并抽 `_SNAPSHOT_JS` 常量（回归测试用 Node 做 JS 语法解析，无 node skip）。
- **`decide --file` 容错**：按 `utf-8-sig` 读（PowerShell 的 UTF-8 BOM 不再 `usage.bad-json`）；
  接受 decision 记录形状 `{schemaVersion, payload:{...}, rationale, evidence}`（自动解包）；
  triage 决策缺 `caseId` 或 `class∉{A,B,C,未定性}` → `usage.bad-decision`；`triage --apply` 兼容历史
  嵌套 payload 的决策记录。
- **失败用例证据：Node trace 挂回 + 闸门认 trace**：Node 执行器也 `collect_traces` 把
  `test-results/**/trace.zip` 挂到 `cases[].artifacts.trace`（报告 trace 列不再全是 `—`）；
  `report --check` 的失败证据闸门从「必须有截图」改为「截图或 trace 至少要有一样」
  （与 skill「证据 = 截图/事件流/trace」口径一致；`evidence.enabled=false` 仍拒）。
- **`recon` 慢首屏 0 锚点**：CLI 路径 collect 为空时短轮询重试（最多 3 次 × 1s），不再静默落
  `stats={nodes:0,anchors:0}` 事实卡；fake CLI 加 `nodes_sequence` 支持慢首屏用例。
- **Windows 启动器丢退出码**：`if (...)` 块里的 `exit /b %errorlevel%` 解析期展开恒 0
  （案例里 39 条命令 exitCode 全 0、audit 却有 1/2/3/4）。`install.py` 的 `LAUNCHER_CMD` 与
  `build-offline-bundle.py` 的 `AATPY_CMD` 都改成块内 `goto` + 块外 `exit /b %errorlevel%`；
  加模板防回退测试（真机复核待做）。
- **docs**：新增 `docs/archive/12-VCLMOP-SMOKE-CASE.md`（问题清单/根因/证据/待办）；docs/01 闸门口径、
  docs/02 decide 输入契约、docs/03 `cases[].error` 形状与 Node trace、README 文档地图、
  版本页脚、设计文档 HTML 同步（0.9.3 / 2026-12-16）。

待办（docs/12 第四节，**本轮只记录不修**）：另一用户 v0.8.0 反馈「报告里截图时机不对、基本空白」——
`shot()` 截图前等待就绪 + `config.evidence.shotWaitMs` + `AAT_SHOT_WAIT_MS` 透传（这些不在当前 main）；
失败路径兜底截图；Excel 冒烟话术建议。

未改（见 docs/12 第三节）：`recon --auth-state` 新会话 addInitScript 失败（CLI 原始报错被安全摘要
隐去、本机真 CLI 复现同一 JS 可成功，原因未定性，不盲目加重试）；失败用例 teardown ≈27s 的耗时
（另立需求：run 前登录态预检，fail fast）。

678 测试（26 个测试文件）。真机复跑 8 条仍需在可访问 `test-vclmop-www.dev.veh` 的机器上做，
本机网络不通，不宣称已验证。

## v0.9.2（2026-12-16）· 原地安装不再删掉自己

公司机更新 0.9.1 时踩到：把新包解压进技能目录后直接跑 `install.cmd`，
末尾的 `aatpy.cmd install --codebuddy --force` **把技能目录里的 `aatpy/` 删了** →
`No module named aatpy`。

根因：`install --force` 先 `rmtree(dest/aatpy)` 再 `copytree(src, ...)`；
「源目录 == 目标目录」（解压到技能目录再装）时，删完 `src` 就没了。

- 新增同路径判定 `_same()`：源=目标时跳过删除+复制（aatpy 包、assets、node、.deps、.venv 五处）
- 回归测试：原地安装后 `aatpy/__init__.py` 仍在、`aatpy version` 仍能跑
  （修之前该测试会失败）

662 测试。

## v0.9.1（2026-12-16）· 修 runId 碰撞（CI 失败根因）

CI 的 `test_bad_auth_state_matrix_both_drivers` 多出 40 条 `browser.action`：

- `runId` 是 `秒级时间戳 + 4 位随机`；同一秒内相同后缀会**复用同一个审计日志文件**
- 上一轮的 `browser.action` 全留在里面 → 断言看到 41 条而不是 1 条
- 本地跑得慢没撞上；CI 660 个测试 14 秒跑完，撞上了

修：

- `audit.Logger`：生成 runId 时若日志文件已存在就换一个（最多 100 次）
- `run`：`.aat/runs/<id>` 已存在也换，不覆盖上一轮结果
- 回归测试：强制 `create_run_id` 返回同一个值，断言第二次拿到不同的文件

仓库里其它内容与 v0.9.0 相同。661 测试全绿。

## v0.9.0（2026-12-14）· #92 公司机剩余项：会话 / 登录 / 审计 / 断言 / doctor / 漂移

对应 `OOOm/agent-auto-test#92`「五、待办」剩余 P0/P1/P2 与「四、共同问题」四项设计方向。**v0.9.0 已发布**（tag + GitHub Release + 离线包，发布由 Human Owner 决定）。

### M1 会话连续 + 原语封装

- 浏览器会话沿用 `--session <名>` / `browser.cliSession`（默认 `default`）；`do` / `login` / `recon` 跨命令共用同一个命名浏览器
- `do` 新增动作：`attach`、`close`、`dialog dismiss|accept`（动作数 6→9）；`goto` 已开会话时复用当前页（`goto`，保留 `sessionStorage`），未开才 `open`
- `do attach`：已开不导航并返回当前 URL；未开 + `--url` 打开；未开无 `--url` → `env.browser-not-open`
- `do dialog dismiss` → CLI `dialog-dismiss`；`do dialog accept` → `dialog-accept`；失败不吞（`ok:false` + `env.do-failed`）；`open` 后的自动 `dialog-dismiss` 一次（v0.8.0 行为）保留
- `recon`：修复 `--session` 被忽略的 bug；**成功与失败都不再隐式 `close`**；已开会话用 `goto` 复用页面；`--auth-state` 在已开会话上注入当前页；facts 新增 `driver` / `runId` / `browserSessionId` / `browserSession`
- 受支持流程不再需要手工调用 `@playwright/cli`；**不暴露**通用 `run-code` 透传；**不新增** `session attach`（`session new/adopt` 工作目录语义不动）或第 22 个命令

### M2 登录续跑与凭据安全

- `login` 新增 `--password-env <VAR>`、`--password-stdin`、`--save-only`；`--password` 保留但弃用（stderr 告警，argv 打码）
- 验证码流程要求 `--captcha-selector` + `--captcha-input` + `--submit` 三件套齐全（可来自 `question.json` 默认）
- 续跑（`--session ... --captcha <答案>`）从 `.aat/login/question.json` 取默认参数、**不重新 `open`**；按需补填账号/密码；成功后写 `.aat/login/state.json` 并删除 `question.json`
- `--save-only`：从已登录会话保存 `auth-state.json`，不导航/不填表/不轮询；未开会话 → `env.browser-not-open`；与登录/验证码参数混用 → `usage.bad-value`
- 密码（三种来源）与验证码答案不落盘、不进 `.aat/logs/`、`.aat/explore/`、`.aat/login/*`、`.aat/runs/`、`test-report/`；`--no-log` 不创建 `.aat/logs/`
- 新增错误码：`usage.password-env-missing`、`usage.password-stdin-empty`、`env.browser-not-open`、`env.session-unavailable`、`env.cli-failed`、`env.cli-missing`/`env.cli-timeout`、`env.auth-state-missing`、`content.captcha-not-found`

### M3 断言与双渲染器

- `assert` 允许**单对象或非空对象数组**（字段名仍是 `assert`）；数组按顺序渲染，`shot(..., 99, "断言前：type+type")` 只发一次；空数组/非对象/缺 `type` 报 `schema`
- 新增无锚点正文断言 `contains` / `notContains`（`expected` 必须是非空字符串；两渲染器都支持）
- `custom` 新增 `language`：`python`（默认，省略/空等价）或 `js`；Python 渲染器只渲染 `python`，Node 渲染器只渲染 `js`（不匹配报 `content.assert-unsupported` 并给可执行 fix）；同一 plan 混用报 `assert.custom-language`（`caseId=null`）
- `custom` 不再强制 `anchorId`；`needsHumanReview: true` 保持 case 级（数组内任一 `custom` 都要求）；`verify` 的 `spec.custom-snippet` 与 `report --check` 的「custom 未人审」按数组逐条检查
- `hidden` 在词表内（文档旧说法已改）；`api`/`poll` 继续显式拒绝
- **旧 plan 兼容**：单对象 `assert`、无 `language` 的 Python `custom` 继续通过 lint/lock/gen，同一份旧 plan 的 `plan_hash` 逐字节不变，`schemaVersion` 仍为 1

### M4 审计链贯通

- `audit.EVENTS` 扩到 6 类：新增 `browser.session`、`browser.action`、`human.intervention`；`BrowserAudit` 是唯一写入口
- `browserSessionId = "bs-" + sha256(会话名)[:12]`，与 `runId` 一起写入 `.aat/logs/<runId>.jsonl`；`log list` 新增 `browserSessionId` / `browserSession` / `browserActions` / `humanInterventions`，支持 `--session <名|id>` 过滤；`log show` 渲染补动作/介入摘要
- `browser.action` 只记语义动作（`open`/`goto`/`attach`/`close`/`click`/`fill`/`press`/`shot`/`snapshot`/`dialog-dismiss`/`dialog-accept`/`state-apply`/`state-save`/`captcha-shot`/`login-fill`/`login-submit`/`collect`），**不记**填充值/密码/验证码答案/页面全文
- `human.intervention` 记录验证码 `requested`/`resolved`/`timeout` 与人工登录 `completed`/`timeout`
- `do` 的 `.aat/explore/<ts>/actions.jsonl` 增 `runId`/`browserSessionId`/`browserSession`
- `run` 的 `results.json` 增可选 `setup`（login/recon 的 runId 引用），`report` 在「结果」与「失败归因」之间渲染「准备步骤（setup）」（markdown + HTML）；无 `setup` 时输出与旧版一致
- `redact_argv`：`--password-stdin` 是布尔 flag，不再把下一个参数当密码打码；`--password-env` 变量名与 `--captcha*` 值继续打码

### M5 doctor 阻塞矩阵

- `doctor` 改为按 `runner.kind` × `browser.driver` 组装探针并**阻塞校验**：
  - `playwright-node`：`node` + `playwright-test`（`@playwright/test`）
  - `pytest`：`pytest` + `pytest-json-report` + `pytest-playwright`（`browser.driver=cli` 时再加 `playwright-python`）
  - `browser-driver`：`cli` → 探 `@playwright/cli`；`pytest` → 探 Playwright Python；未知 driver 阻塞
  - 未知 `runner.kind` → 阻塞探针 `runner`；`target` 仍非阻塞
- 缺任何阻塞依赖 → exit 3 + 可执行 `fix`；`playwright` 探针不再因 CLI 可用而放行（修 #92 一-2 的「假绿」）
- 探针名由 `playwright` 改为 `browser-driver`（默认 6 探针：`python`、`browser`、`browser-driver`、`node`、`playwright-test`、`target`）

### M6 ingest、契约文档、SKILL 与漂移检查

- `ingest`：`cases[].unmappedValues` 保留未识别列（如「通过标准」「二级菜单（功能名）」）每行非空值；`probe` 每个 sheet 增 `unmappedSamples`（每列最多 3 个非空样本）；不做 `--file`（`--source <单个文件>` 是唯一单文件入口，只处理该文件）
- 新增 `tools/check_drift.py`（代码为唯一事实源：命令/参数/布尔集/词表/事件/关键章节词/SKILL token/计数/版本），由 `tools/check_docs.py` 调用——CI 既有 `offline checks` 自动成为漂移门禁；**未改 `.github/**`**
- 契约文档全面同步：`docs/02`（21 命令清单 + `do`/`login`/`smoke`/`status` 章节 + 参数白名单/错误码/缺口）、`docs/03`（断言数组/contains/custom language/`unmappedValues`/`setup`/登录产物）、`docs/04`（6 类事件/动作粒度/脱敏）、`docs/01`/`00`/`05`/`06`/`07`/`08`/`09`/`10`/`11`、`README.md`
- 内嵌 `SKILL_MD`：21 命令、断言/动作块、GBK/`PYTHONUTF8=1`、doctor 矩阵、登录续跑与密码来源、会话/弹窗、审计、ingest 单文件与 `unmappedValues`
- 修正既有漂移：17 vs 21 命令、`docs/02` 缺 `do`/`login`/`smoke`/`status` 章节、退出码 4「无产出」、`run 尚在迁移`、`recon` 探不了登录页、`@playwright/test` 被误判 DANGER 等
- 版本号：`aatpy` / `package.json` / `pyproject.toml` → `0.9.0`；`package.json` 增 `drift:check` 脚本；`package-lock.json` 保持不动（不在本 PR 范围）
- 测试：从 310 项增到 497 项（26 个测试文件；两轮复审修补后共 520 项，第三轮后 552 项，第四轮后 567 项，ATO-2026-003 后 592 项），新增 `fake_cli.py`（离线假 `@playwright/cli`）、`test_browser_session.py`、`test_browser_commands.py`、`test_asserts_multi.py`、`test_doctor_matrix.py`、`test_drift.py`；doctor 测试全部改为可注入/离线

### 行为变化与升级提示

- **`recon` 不再在结束时关闭浏览器**：默认保持会话打开，显式收尾用 `aatpy do close --session <名>`；不自动清理残留浏览器进程
- **默认会话 `default`**：不写 `--session` 时 `do`/`login`/`recon` 共用 `default`（可用 `browser.cliSession` 改）；命名会话以 `-s=<名>` 传给 CLI
- **`doctor` 语义变严**：旧环境缺 `pytest-json-report`、`@playwright/test` 等会从「警告/假绿」变为「阻塞 exit 3」；按提示补依赖或改 `runner.kind`/`browser.driver`
- **`smoke` 移除声明未实现的 `--session` / `--report`**（传了报 `usage.unknown-flag`）
- **断言数组 / 新断言 / `custom.language`**：旧 plan 不受影响；新 plan 里 `custom` 在 Node 执行器下要加 `language: "js"` 并改写为 JS 片段
- **`--password` 弃用**：改用 `--password-env` / `--password-stdin`；密码填表时仍会出现在 CLI 子进程参数里（本机进程列表可见），已在 docs/02、docs/04、README 明示
- **`--help` 带命令只打 name/summary/usage 后 exit 0**（不执行命令）
- **`ingest --source <单个文件>`** 是唯一单文件入口（不新增 `--file`）
- **`login` 的 `human.captcha-required` / `human.login-timeout` 是退出码 4 的实际产出口**
- 旧 `question.json` / 旧 `results.json`（无 `setup`）/ 旧日志（无浏览器字段）保持可读

### PR #94 审查修补（REVISE → 修复，2026-12-14）

首轮 Code Review 提出 R1–R3 required changes 与 DOC-SYNC G1–G6；修复如下：

- **R1 登录错误文本清洗（安全）**：外部 CLI 可能把 `run-code` 的 JS 原样回显到 stderr（含密码/验证码答案/账号）。现在 `login` 在写 `browser.action.error`、explore `error`、stderr、`--json` 前，按本次运行的密码、验证码答案、账号（原样 + JSON/JS 转义形式）清洗为 `***`，并脱敏 URL 凭据参数；`_fill`/`_submit`/`_save_state`/`_probe_session`/`open`/轮询/外层异常统一走清洗（保留 `code`/`fix`/退出码）。账号按 DECISION-003 仍保留在 `command.start.argv`（业务数据），但不出现在错误载荷/`--json`/stderr/`question.json`/`state.json`；`question.json` 的 `url` 也改为脱敏（N3）。新增首次登录 / 验证码续跑 / 账号 fill 失败 / 提交失败回归（fake CLI 回显 JS，含引号与反斜杠转义）。
- **R2 `do fill` 值打码（安全）**：`do fill <标签> <值>` 的值位置在 `command.start.argv` 打码为 `***`（支持 flag 任意位置；标签保留），失败时 CLI 回显的 JS 同样清洗后再写 `browser.action.error`/explore `error`/stderr/`--json`；`docs/02`、`docs/03`、`docs/04`、README、SKILL 同步。
- **R3 `requirements-pytest.txt` 随包（打包）**：`install` 复制该清单（缺失 → `content.source-missing`）、离线包构建脚本复制它、`check_install.REQUIRED` 与 `check_dist.REQUIRED` 校验它（技能目录也校验）；`SKILL_MD` 的声称与产物一致。`install.render`、`doctor`/`recon`/`gen_node`/`run` 的 fix 文案改为准确口径：默认 Node 栈（`browser.driver=cli` + `runner.kind=playwright-node`）不需要 greenlet、离线包只带 Node 栈 `node/`；Python 栈依赖 `requirements-pytest.txt`，需联网或自备 wheels（离线包默认不装、不含其 wheels）。新增静态/复制/缺失测试。
- **G2 `run --driver` 语义对齐**：实现文档承诺——`--driver pytest` 强制 Python 执行器、`--driver node` 强制 Node 执行器、省略按 `runner.kind`；非法/无值 → `usage.bad-value`（在创建 run 目录前拦下）。`docs/02` 补充「只选执行器、不重新生成用例」的配对说明；`test_run.py` 增两向覆盖与非法值测试。
- **G3 README 前提与自检**：补默认 Node 栈前置（Node.js ≥ 18 + `@playwright/test`，有网 `npm i -D @playwright/test` / 离线包随包 `node/`）；自检块单列 `python3 tools/check_drift.py`；`docs/05`/`docs/09` 同步。
- **G4 离线包文案**：`build-offline-bundle.py` 生成的 `install.cmd`、`IT-WHITELIST.md`、`README-offline.md` 改为 Node 栈优先（默认栈不需要 greenlet/IT 放行；greenlet 仅 Python 栈需要），README 写明 Node 前提与 `requirements-pytest.txt`；`test_dist.py` 静态校验。
- **G6 顺手修复**：`--save-only` 互斥补 `--password-selector`；`docs/02` 错误码总表补 `env.do-failed` / `env.login-failed`、修正 `env.node-timeout`、Node 命令示例补 `npx playwright test` 回退、install 技能说明措辞；N1（`do attach`/`login` 错误码映射）与 N2（`setup.login` 口径）文档写明。
- **G5 登记延后（未修，不冒充已修）**：`docs/assets/**` 旧图与 `tools/render_arch.py` 过期、离线 Python 栈 wheels、`check_drift` 语义覆盖、`setup.login` 口径登记在 [`docs/06-ROADMAP.md`](docs/06-ROADMAP.md)「已登记延后（owner + trigger）」；`docs/00`/`docs/02`/README 明示以文字为准。
- 测试：475 → 497 项（26 个测试文件），全绿；新增 `test_redact.ScrubTest`、`test_browser_session` argv 打码、`test_browser_commands` R1/R2/N3、`test_run.RunDriverOverrideTest`、`test_commands`/`test_dist` R3/G4、`test_doctor_matrix`/`test_cli` R3 文案断言。

### PR #94 复审修补（REVISE → 修复，2026-12-14）

第二轮 Code Review（CODE-REVIEW-002）提出 R4（阻断）与 R5，DOC-SYNC rev.2 提出 G8/G9；修复如下：

- **R4 `recon --auth-state` 错误/超时不再泄露登录态（安全，阻断）**：`CliDriver._run` 超时消息改为安全摘要（只报子命令名 + 参数已省略），不再拼 `run-code` 的 JS 或带凭据 URL；`apply_storage_state` 逐步记录 `open`/`addCookies`/`addInitScript`/`goto`，含 auth-state 的 `addCookies`/`addInitScript` 失败只回显步骤摘要（CLI 原文隐去，超时保留 `env.cli-timeout` 与步骤名），其它步骤按 `auth_state_secrets()` 清洗值 + URL；`recon` 的全部 CLI 错误路径统一经 `scrub_exception`/`scrub_text` 处理后再写 audit/`--json`/stderr，`state-apply` 审计只记安全摘要；`--no-log` 同样零泄漏。新增 fake CLI `addCookies`/`addInitScript` 超时与回显 JS 4 类回归（含 `--no-log`）、未开会话 auth-state 成功路径与成功路径保留。
- **R5 会话探测分类**：`login._probe_session` 用**清洗前**的原始 CLI 错误文本判定 `is not open`（清洗后的文本只用于展示/落盘）；账号 `open`、密码 `not open` 等子串不再被误分类为 `env.session-unavailable`，仍得 `env.browser-not-open` 且错误载荷不含账号/密码。新增两条回归。
- **G8 URL 凭据系统脱敏（主路径；R6–R9 在下一轮补齐 fragment/无 scheme/默认 page 名/explore 文本）**：新增 `main._safe_output`——成功输出（`--json`/文本）、错误 message/fix、`internal.unexpected` 在打印前统一过 `redact_text`；`recon`/`do`/`login`/`doctor`/`run` 的 URL 错误文本（`open`/`goto`/`collect`/`attach` 探测/`open` 失败/`site-unreachable`/`doctor target`）在构造错误与写 audit 前清洗；`do` 所有动作的 audit error 统一走 `scrub_exception`/`scrub_text`；**explore `actions.jsonl`、facts `<page>.json`、`login` 的 `--json`/`state.json` URL 字段**也经 `redact_url`（userinfo 去掉、凭据 query → `***`，非凭据参数保留）。新增 recon/do/login URL 凭据失败与成功回归、`main` 输出兜底测试、`doctor.probe_target` 脱敏测试、`CliDriver` 超时安全摘要测试。
- **G9 文档对齐**：`docs/02` 的 `do attach` 错误码映射（`CliError` 非未开→`env.session-unavailable`；CLI 缺失/超时→`env.cli-*`）、`login` 错误码补 `env.cli-*`、recon `state-apply` 安全摘要与 URL 脱敏；`docs/04` 错误文本清洗扩为 R1/R2/R4/G8 并写清 `state-apply`/URL/explore/facts 规则；`docs/08` 补 G5 旧图延后提示（与 `docs/06` 一致）、install 必需资产表述去「存在时」、测试表更新；`docs/06` install 复制清单补 `requirements-pytest.txt`；`docs/01` 增 `run --driver` 语义行（G2）；`install.py` 旧注释更新。
- **G5 仍登记延后（未修）**：按 Owner-Agent 明确接受，`docs/assets/**` 与 `tools/render_arch.py` 不在本轮范围；`docs/06` 延后登记保持。
- 测试：497 → 520 项（26 个测试文件），全绿；`check.py` 仍离线可跑。

### PR #94 第三轮复审修补（REVISE → 修复，2026-12-14）

第三轮 Code Review（CODE-REVIEW-003）验证 R4/R5 关闭，但扫尾发现 R6/R7 两条阻断的 URL 凭据泄漏路径与 R8/R9 两条加固项；DOC-SYNC rev.3 的 G10 措辞精度也一并收敛：

- **R6（阻断）`recon` 默认 page 名不再带凭据**：新增 `anchors.page_name_from_url()`——`page` 只取 URL 的 **hash 路由 / path 末段**（userinfo、query、fragment 内 query 不参与；都没有时取 host[:port]）；`--name` 若写成 URL 也按同规则取路由名；`do shot` 的 URL 形式名称同样取路由段。`https://alice:secret@site.example/order/list?token=...` → `page=list`、`.aat/facts/list.json`；`.../#/login?token=...` → `login`；`http://x/` → `x`。
- **R7（阻断）无 scheme URL 凭据片段不再绕过清洗**：新增 `redact.url_secrets()`（username/password 及 percent-decode、`user:pass@host`/`pass@host`/`user@host` 组合、query 与 fragment 敏感值；按长度倒序）；`scrub_text` 先按 URL 规则脱敏完整 URL 并占位（避免组合片段把 host 也吃掉），再替换 URL 之外的 scheme-less 片段。`net.reachable` 的 `why`、`doctor.probe_target`、`run` 的 `site-unreachable`、`do`/`recon`/`login` 的错误文本与 audit 全部接入；真实 urllib `InvalidURL: nonnumeric port: 'secret@fake.example'` 输出为 `'***'`，`token=SECRETTOK456` 输出 `token=***`，`phone=` 保留。
- **R8 fragment / hash 路由凭据**：`redact_url` 对 fragment 内 `?` 后的 query 及 `#access_token=...&token_type=...` 形式按同一词表打码（路由段 `#/login`、普通锚点 `#section`、非凭据参数保留）；`templates/evidence.py` 同步；`question.json`/`state.json`/facts/explore/`--json`/report/log 全链路生效。
- **R9 `do` explore 文本字段**：`record()` 对所有字段过 `redact_record`；`click.text`/`fill.label`/`press.key` 的展示值经 URL 规则清洗后再进 audit/explore/`--json`（普通业务文本原样）；新增 click/fill/press URL 文本回归。
- **最终扫尾**：`run` 的 `results.json`（`collectError.stderr`、`cases[].error`、Node `title`/`error`）写盘前清洗；`report` 的 `summary.md`/`report.html` 写盘前按 baseUrl 再洗一次；`do attach/goto` 的 scheme-less 回显与 `--no-log` 路径均有矩阵回归；`explore/facts` 加入 `assert_no_secret` 扫描、文件名单独扫描。
- **G9/G10 文档对齐**：`docs/02:424` page 名规则；`docs/04`/`docs/09`/README/`SKILL_MD` 统一为「URL 凭据（userinfo / 凭据 query / fragment/hash query / 无 scheme 片段）在输出、facts、explore、state/question、results 错误字段、report 的 summary/HTML、doctor/run 清洗（raw 报告/test-results/trace/shots index 按 N7 原样保留）；`addCookies`/`addInitScript` 只给步骤摘要、`open`/`goto` 只给清洗后的 URL/错误、超时只报子命令名；R9 explore 文本；R6 默认 page 名」，并明确页面文本/路径段/trace 证据边界（`docs/06` N7 登记延后）。
- **G5 仍按 Owner-Agent 接受延后（未修）**：`docs/assets/**`、`tools/render_arch.py` 无 diff。
- 测试：520 → **552** 项（26 个测试文件）；新增 `test_redact`（FragmentUrlTest/UrlSecretsTest/evidence/report/main）、`test_net`（真实 InvalidURL）、`test_doctor_matrix`（真实 probe_target + CLI）、`test_run`（真实 site-unreachable / collectError / case error / results）、`test_browser_commands`（R6 矩阵、R7 4 命令×2 片段×日志/`--no-log` 矩阵、R8/R9、`do shot` URL 名）。

### PR #94 第四轮复审修补（REVISE → 修复，2026-12-14）

第四轮 Code Review（CODE-REVIEW-004）确认 R6–R9/G9/G10 关闭、N7 为可接受 documented residual，但发现 R7 引入的阻断回归 **R10**：`scrub_text` 把完整 URL 先占位、后做值替换，导致 URL 形态/URL 内的已知敏感值（URL 形态 fill 值、密码、验证码答案、auth-state 值、URL 形态 token）绕过清洗。修复：

- **R10（阻断 · 安全回归）`scrub_text` 顺序/算法重写**：① 先替换 **URL 形态**的已知敏感值（含 JSON/JS 转义与 percent-encode 形式），整段变 `***`；② 对剩余完整 URL 占位：`redact_url` 后套用**非 URL 变体**（覆盖 path / 非敏感 query / host 中出现的已知值；userinfo 先去，保留 R7 host 诊断）；③ 占位符之外做非 URL 变体替换；④ 还原。URL 形态敏感值同时经 `url_secrets()` 展开 userinfo/敏感 query 子片段一并清洗。`_secret_variants` 增加 `quote`/`quote_plus` 形式。
  - 直接回归（`test_redact.R10ScrubOrderingTest`）：URL 形态 fill/密码/验证码/auth-state cookie/token 值、带 userinfo+path 密钥的 URL、URL path/非敏感 query 中的已知值、URL 内嵌另一 URL、转义/percent-encoded 回显、R7 host 保留 + `phone=` 保留。
  - 端到端回归（`test_browser_commands.R10UrlShapedSecretsTest`）：`do fill` URL 形态值与 userinfo+path 值（含 `--no-log`、成功路径）、`login` URL 形态密码（含 `--no-log`）/验证码答案、`recon --auth-state` URL 形态 cookie `goto` 回显（含 `--no-log`）、`do goto` URL 形态 token 回显；断言 `.aat/logs`/explore/`--json`/stderr 零命中、exit/error code 不变、成功路径仍工作。
- **N7 文档补齐（Owner-Agent 接受为 documented evidence-boundary residual；不构成 R10 豁免）**：`docs/06` N7 补 `.aat/runs/<id>/raw/`（pytest `raw/report.json`、Node `raw/playwright-report.json`）、`test-results/` 原始附件、用户 plan/smoke 输入、`results.json` 的 `cases[].shotIndex[].label`、`.aat/runs/<id>/shots/index.jsonl`、`test-report/evidence/shots/index.jsonl`；明确 raw/test-results/trace/shots/Node 原始 events 不自动脱敏，`report` 只再脱敏复制的 events 与 summary/HTML，`.aat/` 与 `test-report/` 外发前自审；`docs/02`/`03`/`04`/`09`/README/SKILL/`docs/11` 同步，并收窄“report 复制证据各洗一遍 / 所有输出 / results、report 全部清洗”等偏宽口径。
- **非阻断观察登记（未扩代码范围）**：`docs/06` 新增 **N8**（CODE-REVIEW-004 Obs-1/2/3/5/6）：R9 仅绝对 URL（相对 URL 文本保留）、`url_secrets` 不收集 `<3` 短值、非敏感参数内嵌 URL 凭据（`next=`/`redirect=`）不递归洗、存量旧日志/旧 run 原样、`baseUrl` 凭据透传 pytest `--base-url`/生成的 `playwright.config.ts`；docs/04/README/SKILL 明示边界。
- **G5 仍按 Owner-Agent 接受延后（未修，无 diff）**。
- 测试：552 → **567** 项（26 个测试文件）；新增 `R10ScrubOrderingTest`（6 条）与 `R10UrlShapedSecretsTest`（9 条）。

### ATO-2026-003 修补（2026-12-15）· `recon --auth-state` 在 `browser.driver=pytest` 下生效

对应 Mission #95 / Task #96（关闭 `docs/02` 已知缺口 #4、`docs/06` 欠账 #8）。版本保持 **0.9.0**，不创建 tag / GitHub Release。

- **pytest 注入**：`recon --auth-state` / `browser.authState` 在 `browser.driver=pytest`（或 `--driver pytest`）下生效：`browser.new_context(storage_state=<归一化 cookies+localStorage>)` + `context.add_init_script(<按 origin 恢复 sessionStorage>)` + `context.new_page()` → `goto`；无 sessionStorage 不调用 init script；cookies-only / localStorage-only / sessionStorage-only 均可用；pytest 仍自开自闭、`browserSessionId`/`browserSession` 为 `null`、`source="driver"`、facts `driver="pytest"`；`--session` 仅 CLI（pytest 接受但不参与）。
- **共享校验与错误码（CLI + pytest）**：`--auth-state` 显式优先且失败不回退 `browser.authState`；缺省/`null`/空串/纯空白=未配置；相对路径按项目根、不自动发现默认文件；目标路径原样进审计 `target`。文件不存在保持 `env.auth-state-missing`；存在但非普通文件/不可读/空或非 UTF-8/非法 JSON/顶层非对象/schema 非法/无可注入新增 **`env.auth-state-bad`（exit 3）**，消息只含原样 target + 固定安全 reason、`state-apply` `ok:false`、不写任何 facts（JSON/PNG）；`--auth-state` 无值/空/纯空白 → `usage.bad-value`；`browser.authState` 非字符串 → `content.config-bad`。
- **CLI 显式变化（仅三类坏输入）**：坏文件此前未定义——可能 `internal.unexpected`、裸崩、目录被误判为 `env.auth-state-missing`，或走到 CLI 注入失败；现统一为 `env.auth-state-bad`（exit 3）+ `state-apply` 审计（缺失仍 `env.auth-state-missing`）；`--auth-state` 无值/空 → `usage.bad-value`；`browser.authState` 非字符串 → `content.config-bad`。有效/缺失/注入失败摘要/keep-open/动作顺序/R1–R10 全部保持不变。
- **pytest 审计/脱敏**：有 auth-state 成功 `state-apply`(ok)→`collect`→`shot`→`close`（无 `open`）；失败在 `state-apply` 或对应动作 `ok:false`，任何失败都不写/不覆盖 `.aat/facts/<page>.json`（facts JSON）；`shot` 已成功而随后 `close` 失败时 `<page>.png` 可能已写入/覆盖（无 `.json`），`shot` 自身失败也可能留下部分 PNG（未实测）；成功才写 `.json + .png`；`new_context` 拒绝→`env.auth-state-bad` 固定安全摘要、`add_init_script` 失败→`env.browser-launch` 固定安全摘要（`原文已隐去`）；`launch`/`new_page`/`goto`/`collect`/`shot`/`close` 用 auth-state 值 + 完整 URL 凭据清洗（不剥离脚本结构，可能保留静态 JS 关键字/URL 形态值裸片段；无已知值/完整 URL 凭据，见 `docs/06` N9）；不新增事件/动作/字段；`--no-log` 不碰 `.aat/logs/`。
- **文档**：`docs/02`（配置表、recon 两驱动、错误码表、删除已知缺口 #4 并重排）、`docs/09`/`01`/`03`/`04`/`05`/`06`（删除欠账 #8、后续重排）/`08`/`00`/`07`/`10`/`11`（计数/页脚）、README、内嵌 `SKILL_MD` 同步；`env.auth-state-bad` 登记。
- 测试：567 → **592** 项（26 个测试文件，不新增 `test_*.py`）；`test_browser_commands.py` 新增假 Playwright 端到端 25 条（成功/parity/优先级/路径/默认页名/校验矩阵/运行时失败/`--no-log`/泄漏矩阵）；R1–R10 回归保持全绿。

### ATO-2026-004 文档与交付事实校正（2026-12-15）

对应 Mission #98 / Task #99（A0 / low / refactor；单 PR）。仅文档 / 元数据 / 文档生成器；**不改产品行为、代码、测试、版本号、发布、CI、label、Project**；测试仍 592 / 26 个测试文件 / 21 命令 / 0.9.0；14 行页脚不变；无 tag/Release、无 dist、无 SPEC/发布决定。

- **G5 关闭**：重写 `tools/render_arch.py` 并重生成 `docs/assets/arch-layers.svg`、`arch-flow.svg`、`arch-stages.svg`、`architecture.html`（v0.9.0 / 21 命令 / 592 测试 / 26 个测试文件，从仓库派生；标准库、无时间戳/随机、重复运行零 diff；SVG 可 XML 解析、HTML 自包含/相对图链正确）。
  - 内容按当前事实：五层实际结构（cli → core → templates → scaffold → tests-py）与真实边界（core 仍直接 import playwright / net / subprocess；无独立适配器层；两条执行器 pytest / Node 与两种浏览器驱动 CLI / pytest 按配置分支）；命令数据流（解析 → 执行 → 统一收口）；阶段 0 建目录 + 八阶段（doctor → ingest → 可选 `login 2.5` → recon → plan → gen → run → triage → report，顺序与 `docs/01` 一致）；**4 类硬停**（环境缺件 exit 3、需人工登录 exit 4、`plan fill` 待问锚点、`report --check` / `plan lint` 兜底）；plan 唯一人确认、triage 停问、闭环回写；移除旧版本号/旧计数/旧分层/不存在的目录/旧硬停口径。
  - `docs/01` 修正为“**四个硬停点** / 遇到这四种情况”（4 条现有条件为权威；`plan` 人确认另算；`triage` 停问/report 兜底）；顶部阶段图与 `docs/00` exit 3/4 交叉引用对齐；不改行为/退出码。
  - 当前说明同步：`docs/00`、`docs/08` 改为当前正向状态；`docs/02` 删除 G5 缺口；`docs/09`、README 删除旧图限制；`docs/06` 移出延后并保留“已关闭（保留记录）”；历史 `docs/11`、旧 CHANGELOG、旧 WORK-INDEX、旧 tag/Release 不改。
- **DELIVERY-PROFILE 按 2026-12-15 实测刷新**：Facts 1–6 更新（触发 / 实测耗时与 run id / 403 不可达 + DECISION-004 协议合并 / 落地含 DOC-SYNC 与 PR #97/#94 squash / 交付 latest tag/Release v0.8.0、v0.9.0 未发布、仓库无 dist；无 GitHub Project；docs 与代码同价）；Batching 改为单 Mission 单 PR、目标 1+1，列出 002 实际 5+1 / 003 实际 3+1；Unverified 清理旧行并记 Fact 3、发布/SPEC 未决、N10/N11 残差；Rules 保留；不代 Human Owner 做发布/SPEC 决定。
- **package-lock 仅两处根版本**：`package-lock.json:3` / `:9` 的 `0.2.0` → `0.9.0`（`numstat 2/2`）；不运行 npm、不重生成、不改依赖树/`devDependencies`/`resolved`/`integrity`；既有 lock 根 `devDependencies` 与 `package.json` 漂移登记 **N11**，不声称依赖树一致；`package.json`/`pyproject.toml`/`aatpy/__init__.py` 无 diff。
- **docs/06 / docs/02 / 残差**：`#8` 按 `AATPY_NODE` 优先 / 默认 `npx` / 不自动改 `browser.cli` 校正；`docs/02` 删除 G5 缺口并把原 #10→#9、#11→#10（已知缺口 1–10）；`docs/02` 的 `browser.cli` 行补 `AATPY_NODE` 优先；G5 移出“已登记延后”并新增“已关闭（保留记录）”；新增 **N10**（`SKILL_MD` 的 `browser.cli` / `AATPY_NODE` 文案残差，forbidden `aatpy/**`）与 **N11**（lock `devDependencies` 漂移，owner+trigger）；N9/N7/N8/R3b/N6 原文保留，N2 不纳入/原文不动。
- 验证：`check.py` 592 tests OK；`check_docs.py` 0 问题；`check_drift.py` / `check_labels.py` OK；`check_install.py` 无 dist 跳过；`render_arch.py` 两次重跑零 diff；SVG XML / HTML 图链 / 旧词 grep / 人工视觉核对；范围 15 files（全部 allowed_paths）。

### ATO-2026-005 质量与语义收口（2026-12-15）

对应 Mission #101 / Task #102（bugfix / low / A1；单 PR）。版本保持 **0.9.0**；无 tag/Release、无 `dist/`、无新依赖/命令/参数/配置/事件/测试文件；测试 **592 → 618**（26 个测试文件 / 21 命令 / 0.9.0）；R1–R10 脱敏/报告边界不变。

- **fingerprint 键名修正**：`runner.fingerprint()` 新写 **`python`**（值仍 `sys.version.split()[0]`），新结果不含 `node`；`report` / `report_html` 共用 `python_version(run)` 按 **`python` → 旧 `node` → `-`** 回退读取（两者都有时 `python` 优先；旧 run 原样可读）；`results.json` / `plan` 的 `schemaVersion` 保持 **1**；不双写、不迁移旧 run；Node 执行器不变（无 Python 字段 → `Python -`）；docs/03 示例与“版本与迁移”、docs/05、`test_report.py`/`test_run.py`、历史结果 e2e 同步；docs/06 欠账 #1 关闭。
- **N2 `setup.login` 语义固化（零行为变更）**：明确 `setup.login` 取项目最近一次成功 `login`（含 `login --save-only`）写入的 `.aat/login/state.json`，**不校验本轮 `browser.authState`** 或登录态是否仍有效；`setup.recon` 只收被 plan 引用到锚点且有 `runId` 的事实卡；`collect_setup` 逻辑/`setup` 形状/`schemaVersion`/`triage`/`replay` 不变。有 `setup` 时报告 Markdown/HTML 增加“最近准备步骤引用”说明（无 `setup` 输出与旧版一致）；docs/01/02/03/04/09/README 统一口径；`SetupRefsTest` 增最近一次/save-only/不校验 authState/说明/无 setup 旧结果用例；docs/06 N2 关闭。
- **N6 漂移语义覆盖 + `check_dist` 静态自检补齐**：`tools/check_drift.py` 新增唯一 `INSTALL_ASSET_MAP`（install 7 / SKILL 声称 7 / zip=dist=bundle 9）；install 实际取 `_asset_sources` + 新增 `LAUNCHER_NAMES`，SKILL 声称从 `SKILL_MD` 解析，zip/dist 取 `check_install.REQUIRED`/`check_dist.REQUIRED`，bundle 取 build 源码 AST 字面量；`check_dist.REQUIRED` 补齐 `DATA-MODEL.md`/`CLI-CONTRACT.md`/`IT-WHITELIST.md` 至 **9 项**（与 build/check_install/SKILL 对齐；仅静态自检，不改打包行为）；`test_dist.py` fixture/缺失/构建断言同步。
  - `--driver` 静态契约：`run --driver` 完整语义（合法值 `node|pytest`、默认按 `runner.kind`、显式覆盖、只选执行器不重新生成、非法/无值 `usage.bad-value` 前置）绑定 docs/02/01/05/README/SKILL + `run.py` 代码值；`recon --driver` 仅静态绑定合法值 `cli|pytest`/默认 `cli`/docs/usage（**非法值行为未改、错误码表未承诺**）；`test_drift.py` 正向+变异测试覆盖；**不改 `run.py`/`recon.py` 行为**；不含参数表重构、生成图过期检查或重型框架。
- **N10 SKILL_MD 文案校正**：`aatpy/cli/commands/install.py:239` 单行替换为“`browser.cli` 默认 `npx -y @playwright/cli`；随包/离线环境由 `AATPY_NODE` 指向 `node_modules`（`vendored_cli()` 优先），**不会自动改 `browser.cli`**；非随包环境才需 Node/npx 或显式配置”（`install.py:448` 等行号不漂移）；docs/02:102、docs/06 #7、`DELIVERY-PROFILE` Unverified 对齐；N6 加旧句否定检查；docs/06 N10 关闭。
- **计数/文档/G5/档案**：测试 **592 → 618**（26 文件）；14 行页脚、README、docs/00/05/06/08/10/11:97、docs/06 G5 记录、G5 4 assets（`render_arch.py` 重跑，派生 618）、`DELIVERY-PROFILE` Fact 2（本地 27.322/27.547 s；004 实际 3+1：PR #100 47/47/40 s + main 33 s；PR #100 squash `11bf9ea`；005 目标 1+1）、Fact 4、Batching（004 3+1）、Unverified 同步；docs/06 欠账 #1 关闭、旧 #2–#8→#1–#7（#4 参数表仍保留），N6/N2/N10 移入“已关闭（保留记录）”，R3b/N7/N8/N9/N11 原文保留；历史 docs/11 仅当前计数/页脚改动，旧 CHANGELOG 条目零改写。
- 验证：`check.py` **618 tests OK**；`check_docs.py` 0 问题；`check_drift.py`/`check_labels.py` OK；`check_install.py` 无 dist 跳过；`render_arch.py` 两次 sha256 全等；SVG/HTML/旧词边界/人工视觉；004 DECISION-002 清单全执行；R1–R10/report 回归全绿。

### ATO-2026-007 离线 Python 栈 wheels（R3b；2026-12-15）

对应 Mission #107 / Task #108（feature / medium / A2；单 PR）。版本保持 **0.9.0**；无 tag/Release/dist；无新依赖/命令/参数/事件/测试文件；测试 **649 → 660**（26 个测试文件 / 21 命令 / 0.9.0）。

- **构建（`tools/build-offline-bundle.py`）**：按目标 `--platform`/`--python` 下载 `requirements-pytest.txt` 的 13 包闭包 wheels；`WINDOWS_ONLY`（colorama）显式 `--no-deps` 下载，**不受空 `requirements.txt` 门控**；`requirements.txt` 无非注释依赖时跳过 pip（不再把空 `-r` 传给 pip）；`requirements-pytest.txt` 必须存在且非空并下载；失败明确报错。包根生成可选 `install-python.cmd`（只进 zip/dist/bundle，不入库、不进 install/skill）；`INSTALL_CMD` 仅改文案（默认 Node 栈逻辑/token 不变）；README-offline/IT-whitelist 动态列 13 wheels、`install-python.cmd`、动态 colorama/greenlet 哈希与大小（去掉硬编码版本）。
- **`install-python.cmd`（包根可选）**：解释器探测（python/py）→ `.venv` 优先（创建/试跑；失败回退系统 Python + `.deps`）→ `pip install --no-index --find-links wheels -r requirements-pytest.txt` → 临时 `%~dp0.python-doctor`（`runner.kind=pytest`、`browser.driver=pytest`）跑 `doctor --json` → 整文件重写 `aatpy-mode.cmd`（`AATPY_PY` 或 `AATPY_DEPS` 二选一，有 node 时保留 `AATPY_NODE`）→ 客户端目录存在时 `aatpy.cmd install --codebuddy/--dsh --name agent-auto-test [--with-venv] --force` 刷新注册；pip 失败 exit 1、doctor 失败 exit 3 均不改 mode/注册；不访问网络、不自动调用 `install.cmd`、不静默双环境。主推荐 `install.cmd` → `install-python.cmd`；反向也支持；`install-python.cmd`/`wheels/` 永不进 skill（skill 经 `--with-venv`/自动 `.deps` 获得 Python 环境）。
- **自检/映射/N6**：`check_dist.REQUIRED` 9→10（`+install-python.cmd`）、`REQUIRED_WHEELS` 13 包（playwright、greenlet、pytest、pytest-playwright、python-slugify、text-unidecode、pytest-json-report、pytest-metadata、iniconfig、packaging、pluggy、pygments、colorama）并保留 `win32_deps_from_wheels`；`check_install` 复用 `check_dist.REQUIRED`/`REQUIRED_WHEELS`/`win32_deps_from_wheels`（归一 `_`/`-` 匹配），校验 10 文件/13 wheels/`install-python.cmd` 关键 token/默认 `install.cmd` token，`NODE_REQUIRED` 保持，`--no-node` 仅可过 `check_dist`，skill 目录显式禁止 `install-python.cmd`/`wheels`（源 `.deps` 非空时应复制）；`INSTALL_ASSET_MAP` install 7/skill 7/zip=dist=bundle 10；build AST 含 `install-python.cmd`；`_skill_claim` 保持 7。
- **文档/关闭**：README、docs/02/05/06/08/09、SKILL、build README-offline/IT-whitelist、doctor/run/recon/gen_node fix 文案（文本-only）统一为“离线包随带 13 个 win_amd64 wheels + 可选 install-python；默认 Node 栈不变；greenlet/IT/T14 边界”；docs/02 关闭旧缺口 #9（requirements-pytest 仅清单）并重排（旧 #10→#9、旧 #11→#10）；docs/06 R3b 移入已关闭记录 + T14；旧“不含 wheels/需联网或自备/默认不装 Python 栈”作为离线包事实清零；历史 docs/11（仅计数/页脚）与旧 CHANGELOG 条目零改写；`requirements-pytest.txt` 仅注释、依赖行零改动；`requirements.txt` 零 diff。
- **真实 `--no-node` 构建证据（2026-12-15，本机）**：`python3 tools/build-offline-bundle.py --no-node --python 3.12 --platform win_amd64` 成功；zip `agent-auto-test-v0.9.0-python-3.12-win_amd64.zip` 44,931,639 bytes（42.85 MB）/ sha256 `0f42a2c6…`（final head `059a4ce` 重建；原始 `cfa47b6` 构建 44,931,041 bytes / `2f60c251…` 备查）；含 13 wheels（playwright 1.66.0、greenlet 3.5.6、pytest 8.4.2、pytest-playwright 0.10.0、pytest-json-report 1.5.0、pytest-metadata 3.1.1、python-slugify 9.2.1、text-unidecode 1.3、iniconfig 2.3.1、packaging 26.4、pluggy 1.7.0、pygments 2.21.0、colorama 0.4.6）+ `install-python.cmd` + requirements/README/IT/SKILL；`check_dist` 通过（21 命令/10 文件/13 wheels）；`--no-node` zip 过 `check_install` 预期失败（缺 `NODE_REQUIRED`，记录 T14，不冒充通过）；证据 `/tmp/ato-evidence/ato-2026-007/`；构建后已清理 `dist/`/`.cache`，无入库。
- **T14 手工 residual（未验证，不写“Windows 已验证”）**：full（含 Node）构建、`check_install` 真 full zip、Windows 10/11 默认 `install.cmd`、`install-python.cmd` 两序、Python doctor 7 探针、`runner.kind=pytest`+`browser.driver=pytest` run/smoke、Chrome/Edge、greenlet/Device Guard/IT 白名单、`.deps` 回退、包体积/版本匹配、baseUrl+pytest、GBK 控制台、失败路径（缺 wheel/Python/pip 失败不破坏默认 Node）；owner Human Owner/DEV-01，trigger 有 Windows 目标机或可用 Node 构建机时。
- **其它**：002 泄漏矩阵 N/A（无浏览器/凭据/URL/日志/证据行为变更）；004 DECISION-002 清单执行（renderer 两次/G5/视觉/004/profile live）；R1–R10/N9 全量回归；单 PR；无 tag/Release/dist。

### ATO-2026-006 安全与证据边界收口（2026-12-15；final fallback）

对应 Mission #104 / Task #105（security / medium / A2；单 PR）。版本保持 **0.9.0**；无 tag/Release、无 `dist/`、无新依赖/命令/参数/配置/事件/测试文件；测试 **618 → 649**（26 个测试文件 / 21 命令 / 0.9.0）；不改运行期/阈值/CLI/配置/生成物行为，不迁移旧 `.aat`。

- **N7-A 输出面标签清洗（已修）**：新增 `redact_label(label, secrets=())`（`aatpy/core/redact.py`）——`完成：<action> <arg>` 结构策略：`fill`/`upload`/`select` 非锚点值→`***`；`press` 仅锚点/标准键白名单（含 `Shift|Control|Alt|Meta` 组合）/单字符保留，其余→`***`；`goto`/`waitForResponse` 保留 URL 诊断（URL/已知凭据清洗遵循 old-main）；`click`/`check`/`hover`/断言/业务标签保留；多行 `完成：` 标签同样结构遮罩（O1 `re.S`）；幂等、不剥 JS。新 run `results.json` 的 `cases[].shotIndex[].label` 在 `_scrub_run_doc` 写盘前清洗（pytest/Node 统一）；`report` 的 `summary.md`/`report.html` 渲染时清洗 labels（旧 dirty results 也覆盖）；`report` 归档 `evidence/shots/index.jsonl` 时逐行清洗 label（旧 run 再洗；**B2：仅保留 JSON object 且 `label` 为字符串的行，语法坏行/空行/非对象行/`label` 非字符串或缺失行跳过**；合法行保留其余字段）；PNG/trace 字节不变；源 `.aat/runs/<id>/shots/index.jsonl` 保持 raw；旧 results/旧 `.aat` 不迁移；当前 run 无源 index 时旧归档 index 不自动清理（O3，文档+测试）。
- **N7-B 保留 accepted residual + 外发提示**：`raw/`、`test-results/`、`trace.zip`、PNG、Node 原始 events、源 `shots/index.jsonl`、旧 `results.json`/旧 `.aat`、页面正文/path/`--name`/`--save`/plan·smoke 输入/生成 `tests/` 标签仍保留原文；`report` 只再洗复制 events（old-main URL 规则）、summary/HTML、labels/evidence index；保留“Owner-Agent 已接受、不构成 R10 豁免”；不宣称 raw/trace/PNG 自动脱敏；docs/02/03/04/06/09/README/SKILL/profile 外发提示统一。
- **N8 final fallback（OWNER-ACK-CODE-REVIEW-002/003）**：停止 known-value 扩展；**① 相对 URL 与 ③ 嵌套 redirect 代码修复降级为 accepted residual**（恢复 old-main 行为；owner DEV-01+DISC-01；trigger v1.0/后续安全加固；原 002 已接受边界保持）：自由文本/相对 URL（`/p?token=...`、`?token=...`、`#/route?...`、`//u:p@host/...`）不自动结构遮罩；`do` click/fill/press 仅 `"://"` 提取 `url_secrets`；嵌套 `next=`/`redirect=` 内层 userinfo/token、嵌套 scheme-less/裸 userinfo、混合编码内层 path、顶层 percent-encoded userinfo、`goto alice:secret@host/...` username 部分保留（O2/O7 文档化）。**②/④/⑤ 保留 accepted residual**（`<3` 短值、旧日志/旧 run 不迁移、`baseUrl` 运行期透传）；**⑥ 归并**（shot 标签/shots index → N7-A；raw/test-results/trace/PNG/Node raw events → N7-B）；**N9 不重开**。
- **R1–R10 old-main 恢复（final fallback）**：`scrub_text`/`redact_url`/`url_secrets`/模板与 `do` 恢复 e6460f0 语义——结构/fill known 值（`#secret`、`//secret`、`?secret`、`https://`、`x?secret`、`/p?token=SECRET99`、`?token=SECRET99`、`#token=SECRET99`、`p?token=SECRET99`、`?`、`/`、`#`、`//`、`x?` 等）在独立/fill 上下文整段 `***`（R1/R2）；完整/绝对 URL known 值整段 `***`（R10，含句末/中文标点/`:`/`/more`/`.&phone`）；R7 host/`phone=`、R1–R9 保持；不宣称“①/③ 已修/任意 URL 形态/应洗面 0”。
- **审查历史与关闭**：CODE-REVIEW-001（B1/B2）→ 修复；CODE-REVIEW-002（B1-A/B1-B）→ 修复后 CODE-REVIEW-003 发现 B1-C（R1/R2 回归）；Owner 按预授权触发 **final fallback**：回退 known-value/①③ 扩展，保留 **N7-A、N7-B、B2、O1、O2/O7 文档、O3** 成果与 old-main R1–R10；新增 31 tests（`LabelPolicyTest`/`MultilineLabelBoundaryTest`/`N7EvidenceCopyTest`/`ShotsIndexBadRowTest`/`OldMainFallbackRegressionTest`/`ResidualBoundaryTest`/`ShortValueBoundaryTest`/`NestedResidualBoundaryTest`/`FallbackFillRegressionTest` 等），回退 ①/③ “已修”测试。
- **002 DECISION-002 泄漏矩阵**：按 final fallback 重出 `/tmp/ato-evidence/ato-2026-006/leak-matrix.md`（rev.4）与 scanner：保留 N7-A/B2/O1/O3 应洗面 canary；①/③ 场景按 residual 记录（不冒充已洗）；R1/R2 结构 fill canary、R10 old-main 场景；不宣称“应洗面 0/①③已修”。
- **文档/计数/G5/档案**：docs/06 N7/N8 改写为“N7-A 已修 + N7-B 保留 / N8 ①/③ accepted residual + ②④⑤ residual + owner+trigger”（N7/N8 不整项关闭；N9/R3b/N11/#4 保持）；docs/02/03/04/08/09、README、SKILL、profile、CHANGELOG 同步；测试 **618 → 649**（26 文件）；14 页脚、docs/06（含 G5 记录 649）、docs/11:97、README、G5 4 assets（`render_arch.py` 重跑 649）；`DELIVERY-PROFILE` Fact 2（649；已知 5 次 PR runs 44/35/43/47/47 s + 1 次 superseded cancelled + 本 fallback runs 见 PR/FLOW-REVIEW；005 实际 2+1、PR #103 `e6460f0`）、Batching、Unverified（N8 ①/③ residual old-main）同步；旧 docs/11 条目/旧 CHANGELOG/002 接受记录不改（docs/11 仅当前计数/页脚）。
- 验证：`check.py` **649 tests OK**；`check_docs.py` 0 问题；`check_drift.py`/`check_labels.py` OK；`check_install.py` 无 dist 跳过；`render_arch.py` 两次 sha256 全等；SVG XML / HTML 图链 / 旧词 / 阶段顺序 / 人工视觉；004 DECISION-002 清单全执行；R1–R10/N9 回归；无 tag/Release/新依赖/命令/事件/测试文件；未合并、DOC-SYNC 未更新。

## v0.8.0（2026-12-14）· 公司机 9 条问题里的 6 个工具 bug

公司机把重跑里遇到的问题按性质分了四类，其中 6 条是我们的 bug：

1. **`命令 --help` 会真的执行**：`plan --help` 报 `content.plan-missing`、`triage --help` 崩
   （`AttributeError: str has no attribute get`）→ 现在带命令的 `--help` 只打用法，exit 0
2. **包内启动器缺 UTF-8 设置**：安装器生成的有 `chcp 65001`，包里那个没有 → 已补
3. **Node 执行器的 test-results 落在项目根**：积累几千个旧文件后被 IDE safe-delete 拦住，
   Playwright 清理失败 → 收集到 0 条 → 现在每轮 `--output=<run>/test-results`
4. **报告批量删 evidence**：同样触发 safe-delete → 改成直接覆盖，不再批量删除
5. **站点弹窗挡住操作**（"系统有新版本可用"）→ `open` 之后自动 `dialog-dismiss` 一次
6. **Node 执行器恢复不了 sessionStorage 登录态**（8 条全红的根因）→ 生成 `support/auth.ts`：
   自定义 fixture 用 `addInitScript` 在页面脚本前写回 localStorage + sessionStorage

另 3 条不是产品问题：菜单点击的状态依赖（用例写法的坑）、IDE 环境、其余为绕过记录。

## v0.7.2（2026-12-14）· Windows 子进程解码 + 日志打码

公司机反馈两处（AI 按硬规则 0 没改工具，只上报）：

- **`subprocess.run(text=True)` 没指定编码**：Windows 默认按 GBK 解码，CLI 输出 UTF-8 时
  直接抛 `UnicodeDecodeError` → 所有调用 CLI 的命令（login / recon / do / smoke）都会中招。
  现在全部显式 `encoding="utf-8", errors="replace"`；新增测试遍历 `aatpy/` 防止回退。
- **审计日志记了明文 `--password`**（截图里看到 `redacted: false`）：
  `create_logger` 现在对 `--password/--token/--secret/--captcha` 这类参数的值打码 `***`。

## v0.7.1（2026-12-14）· 离线包补两份契约文档

v0.7.0 的 `SKILL.md` 引用了 `DATA-MODEL.md` / `CLI-CONTRACT.md`，但**离线包里没有这两个文件**
（只改了 install 的复制逻辑，没改打包脚本）——AI 按指引去找会落空。

- 打包脚本带上两份契约文档（缺了直接构建失败）
- `install` 从"解压后的包目录"也能找到（两种来源：`docs/xx.md` 或包根 `xx.md`）
- `check_install.py` 把这两份列入必备文件

## v0.7.0（2026-12-14）· 按公司机复盘修 4 处 + 去掉 OCR

公司机的 AI 复盘了我们暴露的问题，逐条对：

### 1. SKILL 里写了过期的话

"`run` 仍在迁移"——那是 v0.3.5 时代的话，v0.3.6 起 `run` 就有 Node 执行器了。
AI 信了这句话，直接放弃 `run` 去手写脚本。**已改正，并把两个开关说清**：
`browser.driver=cli`（探页面）与 `runner.kind=playwright-node`（跑用例）是两件事。

### 2. 新工程默认 baseUrl 是演示地址

`127.0.0.1:4173` 与被测站点无关，探活直接失败。`doctor` 现在会明说
"还是演示默认地址，记得改成你的站点"。

### 3. 数据契约文档没跟着装

`results.json` / `plan.json` 格式在 `docs/03`，但 `install` 只复制 `USAGE.md`，
AI 只能去读源码拼。现在 `install` 会一并复制 `DATA-MODEL.md` 与 `CLI-CONTRACT.md`。

### 4. 去掉 OCR：多模态模型自己读图

之前的本地 OCR（tesseract / Windows OCR）对这类验证码识别率低，
Windows OCR 实测直接返回空；真正读出验证码的是模型自己。

现在流程：`login` 填账号密码 + 截验证码 → exit 4 交出图片路径 →
**模型自己读图** → `--captcha 1870` 回填（同一条 `--session`，验证码不会变）。

### 5. 新命令 status

`aatpy status`：当前走到哪一步、下一步命令、**跑偏警告**
（自己 mkdir / 写了临时脚本 / 改了工具源码都会报出来——
`install` 现在会写 `manifest.json` 记工具文件哈希）。

## v0.6.3（2026-12-14）· 目录命名：session new 是第一步，已建的能规整

公司机上 AI 自己 `mkdir vclmop-smoke-20261214` 就开工了：名字不符合约定、也不在 `sessions/` 下。

- SKILL.md 明确：**每个任务从 `aatpy session new --name <任务>` 开始，不要自己 mkdir**
- 新增 `aatpy session adopt --name <任务>`：把已有目录改名成 `<时间戳>-<任务名>` 并挪进 `sessions/`
  （写 session.json；原目录只留 `.aat/logs` 供审计写回）
- `init` 在非规范目录里跑会打一行提示（不阻断老工程）
- 文档补一节；测试 +3

## v0.6.2（2026-12-14）· 启动器：先试跑解释器，别选被拦的

公司机第三次补丁：技能目录的 `aatpy-mode.cmd` 只写了 `AATPY_NODE`（没有 AATPY_DEPS），
于是启动器跳过 deps 去试 `.venv` —— 那个 exe 被 Device Guard 拦（4551）。

靠"补字段"治不了根：机器上到底哪个解释器能用，只有运行时知道。改成**先试后选**：

- 每个候选（AATPY_DEPS → AATPY_PY → `.venv` → 系统 python）先跑一次 `-c "import sys"`，
  失败就跳过（被拦的 exe 直接返回 4551，静默跳过）
- `--with-venv` 复制后把 `AATPY_PY` 写进 `aatpy-mode.cmd`（之前没写）
- `check_install.py` 断言启动器里有这段"试跑"守卫

## v0.6.1（2026-12-14）· 启动器顺序：.venv 排最后

公司机又是 AI 手工改 `aatpy.cmd` 才跑起来：安装出来的技能目录里有 `.venv`，
但它在 `%USERPROFILE%\.codebuddy` 下被 Device Guard 拦（exit 4551）——
启动器先试 `.venv`，即使 `AATPY_DEPS` 已经设好也先撞上它。

- 两个启动器（`install` 生成的、包里自带的）统一顺序：
  **`AATPY_DEPS` → `AATPY_PY` → 技能内 `.venv` → 系统 python**
- `install` 会把源目录的 `.deps` 一起复制，并在 `aatpy-mode.cmd` 写 `AATPY_DEPS`
- `check_install.py` 新增断言：若启动器同时有 `AATPY_DEPS` 与 `.venv`，
  前者必须在前

## v0.6.0（2026-12-14）· 验证码：本地 OCR 先试，认不出问你

```bash
aatpy login --url <登录页> --captcha-selector "#captchaImg" \
  --captcha-input "#captcha" --submit "#loginBtn" --save auth-state.json
```

- 截验证码 → **本地 OCR 试一次** → 认出就自动填/点/验证 → 存登录态
- 认不出 → exit 4 `human.captcha-required`，把 `.aat/login/captcha.png` 路径交出来，
  AI 据此问用户"这图里验证码是多少"；拿到后 `--captcha <答案>` 续跑
- OCR 后端可选：`tesseract`（有就用）、Windows 自带 OCR（win32）；**都不带模型**
  —— 模型几十 MB + 原生 DLL，正是公司机应用控制会拦的东西
- `doctor` 会显示可用的 OCR 后端；没有也不影响，直接问人

## v0.5.2（2026-12-14）· 登录态复用：补上 sessionStorage

公司机的 AI 分析得出"登录态无法跨会话保存"（auth-state.json 里 cookies 为 0，
localStorage 只有 userInfo/vmp_version，注入后仍被踢回登录页）。

**这个结论只对了一半**：它观察到的现象是真的，但根因是
**Playwright 的 `storageState` 只有 cookies + localStorage，不含 sessionStorage**。
token 很可能就在 sessionStorage 里。

修复：

- `login` 保存时额外 dump `sessionStorage`，合并进 `auth-state.json` 的 `origins[].sessionStorage`
- 注入改用 `addInitScript`（在页面脚本执行**之前**写回 localStorage + sessionStorage），
  再 `goto` ——这是 Playwright 官方推荐的 sessionStorage 恢复方式
- 文件里没有 sessionStorage 时，格式与原生 storageState 完全一致（旧文件照用）

已用一个"只认 sessionStorage"的测试页验证：注入后页面确实识别为已登录。

## v0.5.1（2026-12-14）· 登录只需一次，之后全自动

v0.5.0 要人工 `do goto` 再手工 `state-save`，步骤碎。现在一条命令：

```bash
aatpy login --url <登录页> --save auth-state.json
```

开可见窗口 → 你登录 → 它检测到登录成功（URL 变 / localStorage 多键 / 密码框消失）
→ 自动存 storageState。**之后 recon / run / smoke 全部无头自动跑，不再需要人。**

登录态过期时表现为被踢回登录页，重跑一次 `login` 即可。

## v0.5.0（2026-12-14）· 探索模式：`do` + `smoke` + 会话复用

真实使用日志显示：AI 为了完成"8 个页面冒烟"，被逼着自己写了 3 个 JS + 2 个 Python 脚本，
我们的工具只在最后出报告时被调用一次。原因是**我们只建模了"回归"，没有"探索"**。

### 新增 `aatpy do`（探索原语）

```bash
aatpy do goto <url> --session smoke
aatpy do snapshot --session smoke
aatpy do click "查询" --session smoke
aatpy do fill "请输入用户名" 010400 --session smoke
aatpy do shot
```

不写 plan、不冻结清单，只做动作 + 留证据（`.aat/explore/<时间>/`）。会话没开会自动 open 一次。

### 新增 `aatpy smoke`（页面清单冒烟）

```bash
aatpy smoke --pages pages.json --session smoke
aatpy smoke --from-facts home
```

清单 → 生成用例（只断言 URL 到达）→ 冻结 → 跑 → 出报告。**不需要锚点、不需要手写 plan。**

### 会话复用 `browser.cliSession` / `--session`

验证码只能人工登的场景：人工登录一次，之后所有命令带 `--session smoke` 复用同一个浏览器。

### SKILL.md 补"卡住时怎么办"

每一步失败都给替代路径（登录→复用会话、只想看→`do`、一批页面→`smoke`），
并明确写：**不要临时写 JS/Python 脚本绕过工具**——那样产出进不了报告。

## v0.4.1（2026-12-14）· 公司机实测暴露的 5 个问题

用 v0.3.8 在公司机上真实跑了一轮，安装器与启动器有 5 处不对（用户那边的 AI 手工打了补丁）：

1. **技能目录没有随包 Node 依赖**：`install` 只复制源码，`node/` 没带 → `run` 找不到
   `@playwright/test`。现在 `install` 会把 `node/node_modules` 一起复制，并打印"已随包复制"。
2. **启动器不读模式文件**：`install` 生成的 `aatpy.cmd` 不看 `aatpy-mode.cmd`，
   `AATPY_NODE` 不生效 → doctor 报"找不到 CLI：npx -y @playwright/cli"。
3. **`doctor` 的 CLI 探测走 npx**：Windows 上 `npx.cmd` 用 `shlex.split` 解析不到。
   改走 `resolve_command()`：随包 CLI 优先，其次才 npx。
4. **`aatpy-mode.cmd` 里 `%~dp0` 被 echo 展开成绝对路径**（指向临时解压目录，删了就废）。
   改成写入字面量 `%~dp0`。
5. **Windows 控制台编码**：启动器补 `chcp 65001` + `PYTHONIOENCODING=utf-8` + `PYTHONUTF8=1`。

**新增：登录态支持**

`recon --auth-state <file>` / `config.browser.authState`：

- `recon` 用 `run-code` 把 cookie 与 localStorage **注入**会话
- `gen` 把 `storageState` 写进 `playwright.config.ts`，`run` 原生复用

不用 CLI 的 `state-load`——实测在已打开的会话上会挂到 120 秒超时（用户的补丁就是这样卡的）。

## v0.4.0（2026-12-14）· 开跑前问你要不要看过程

默认仍是后台（headless），但**开始测试前会问你一次**：

```
要不要显示浏览器窗口（看得见它在操作）？[y/N]
```

- 只在**交互终端**里问；AI 客户端和 CI 没有 TTY，不会挂住流程
- `--headed` 直接开、`--no-ask` 直接关；`.aat/config.json` 的 `runner.options.headed` 也算已回答
- 开工问卷（SKILL.md）从 6 问扩到 7 问：第 7 问就是"要不要看测试过程"，问一次记一整个任务

## v0.3.9（2026-12-14）· 可以看它操作了（--headed）

以前 `recon` 的 `--headed` 只对 Python 驱动生效，`run` 根本没有这个开关。
现在两条路都支持：

- `aatpy run --headed`：把浏览器窗口显示出来（Node 执行器传 `--headed`）
- `aatpy recon --url ... --headed`：CLI 驱动也会带 `--headed`（以前被忽略）
- 也可以在 `runner.options.headed: true` 里固定

默认仍是 headless：更快、不抢焦点、公司机不易被安全策略打断；证据（截图/trace）一样全。

## v0.3.8（2026-12-14）· 真离线：Node 依赖随包

v0.3.7 虽然不再依赖 greenlet，但 `run` 仍要 `npx playwright`（要联网）。这一版把
`@playwright/test` 与 `@playwright/cli` 打进包：

- 离线包新增 `node/node_modules/`（约 8 MB 压缩后）
- `install.cmd` 写入 `AATPY_NODE`；`run` 直接把随包 `node_modules` 接到项目（目录联接 → 软链 → 复制）
- `recon` 优先用随包 CLI（`node` 直接跑 `playwright-cli.js`），不经过 npx
- `run` 用项目里 `@playwright/test/cli.js` 启动，**避免两份 playwright 导致 "No tests found"**
- `check_install.py` 新增两条断言：包内必须含这两个 CLI，且 install.cmd 写了 `AATPY_NODE`

实测（解包后禁用 npm）：recon 出 4 个锚点、run 1 条通过。

## v0.3.7（2026-12-14）· 默认不再需要 greenlet

**默认路线翻转**：新建工程默认走 Node 执行器 + CLI 探页面，Python Playwright 变成可选。

| 项 | 之前 | 现在 |
|---|---|---|
| `runner.kind` 默认 | `pytest`（要 greenlet） | **`playwright-node`** |
| `browser.driver` 默认 | `pytest` | **`cli`**（`@playwright/cli`） |
| `requirements.txt` | playwright/pytest/pytest-playwright | **空**（核心纯标准库） |
| Python 执行器依赖 | 默认安装 | 移到 `requirements-pytest.txt`（可选） |
| 离线包体积 | 42.7 MB | **约 0.1 MB** |

结果：标准安装在受限机器上不会再碰 greenlet —— v0.3.1–0.3.5 那类问题从根上消失。

`doctor` 也变了：Python 版 Playwright 不可用但 `@playwright/cli` 可用时，不再判阻塞，
直接说明"新工程走 Node 执行器"。Python 执行器仍在（`requirements-pytest.txt` + config 改回 `pytest`）。

## v0.3.6（2026-12-14）· Node 执行器 + 两笔技术债

### 新能力：Node 执行器（`runner.kind: playwright-node`）

Python 的 Playwright 依赖 `greenlet`，公司机的应用控制会拦。现在多一条路：

- `gen` 在 node 模式下生成 **TS 用例**（`tests/*.spec.ts` + `support/evidence.ts` + `playwright.config.ts`）
- `run` 调 `npx playwright test --reporter=json`，把报告归一成同一份 `results.json`
- 证据（逐步截图 / 事件流）与 Python 版一致，`triage` / `report` / `pipeline` 不用改
- 实测：demo 页 gen → run → report 全通，截图与报告正常

### 还债 1：词表单源

动作与断言的词表收敛到 `aatpy/core/vocab.py`。以前 `plan lint` / `gen` / `gen_node` 各写一份，
改一个类型要改三遍。现在三处都从词表派生，新增 `tests-py/test_parity.py`：
同一批 plan 跑两个渲染器，**接受的接受、拒绝的拒绝**。

它还当场抓到一个真实分歧：`custom` 断言的 snippet 是 Python 代码，TS 端不支持 →
在词表里显式标 `"node": False`，而不是假装一致。

### 还债 2：安装自检 `tools/check_install.py`

v0.3.2–0.3.5 的四个补丁全是"装机时才暴露"。现在 `npm run check` 会解包离线包并验证：

- 必备文件（SKILL.md / USAGE.md / requirements.txt / 启动器 / IT 申请单 / wheels）
- SKILL.md frontmatter 可被客户端识别
- 解包后 `python -m aatpy version` 真能跑
- 启动器读 `aatpy-mode.cmd`（venv 被拦时能切 `.deps`）
- `install.cmd` 含 `.deps` 回退与自动注册步骤

它**当场又抓到两个问题**：注册时漏了 `--with-venv`（技能目录不自包含）、以及缺少关键步骤检查。

## v0.3.5（2026-12-14）· 公司机 Device Guard 拦截的应对

公司机实测（WinError 4551）：应用控制策略拦了两种东西——**复制的 `python.exe`** 和
**greenlet 的原生扩展 `.pyd`**。前者能绕，后者不能。

- `install.cmd`：探测 `.venv\Scripts\python.exe` 是否真能跑；跑不了就自动切「系统 Python + 本地 `.deps`」，
  不新建任何 exe，并在自检失败时明确说明是策略拦截、重装依赖没用
- `aatpy.cmd`：由安装时写入的 `aatpy-mode.cmd` 决定解释器（venv / .deps / 系统）
- `doctor`：识别 Device Guard / greenlet 拦截，给出三条可执行路径（按哈希放行 / 信任 Python 目录 / 换机器），
  不再笼统说"pip install"
- 离线包新增 `IT-WHITELIST.md`：文件清单 + sha256（含 `_greenlet.cp312-win_amd64.pyd`
  的哈希 `891643fc…`）+ 最小放行方案

已知边界：greenlet 被拦时 `recon`/`run`/`replay` 不可用，`plan`/`ingest`/`gen`/`verify`/`report` 仍可用。

## v0.3.4（2026-12-14）· 安装一路到位

公司机安装日志暴露 3 个卡点（另 2 个已在 v0.3.2 / v0.3.3 修）：

- **技能目录不自包含**：install 只复制源码，SKILL.md 却让人用目录里的 `.venv` → 现在生成
  `aatpy.cmd` / `aatpy.sh` 启动器（优先目录内 `.venv`，退回系统 python），并支持 `--with-venv`
- **SKILL.md 写的是 POSIX 路径**（Windows 上 `.venv/bin/python` 不存在）→ 改成先用启动器，再给手动兜底
- **装完还要手动注册**：`install.cmd` 自检通过后自动检测 `%USERPROFILE%\.codebuddy` / `.dsh` 并注册为技能

## v0.3.3（2026-12-14）· 离线包补 colorama（Windows 装不上）

CodeBuddy 在 Windows 上实测：`install.cmd` 离线装 pytest 失败 —— `wheels/` 缺 `colorama`。

根因：`pip download` 按**宿主机**求值 environment marker，`pytest` 的
`colorama>=0.4; sys_platform == "win32"` 在 macOS 上被跳过，包里就没这个 wheel。

- `requirements.txt` 补 `colorama>=0.4.6; sys_platform == "win32"`
- 打包脚本新增 `WINDOWS_ONLY`：这类依赖**单独强制拉取**，不看宿主机 marker
- `tools/check_dist.py` 新增两道校验：必备 wheel 清单 + **扫描所有 wheel 的 win32 依赖标记**，缺谁报谁
- 版本号 0.3.2 → 0.3.3

## v0.3.2（2026-12-14）· 离线包补 SKILL.md

v0.3.1 的离线包缺 `SKILL.md`，CodeBuddy 认不出这是技能（只能当独立 CLI 用）。

- 打包脚本带上 `SKILL.md`（与 `install --dsh` 生成的一致，含 frontmatter）
- `tools/check_dist.py` 把 `SKILL.md` 列入必备文件，再漏就构建失败
- 离线包 README 补"给 AI 客户端用"一节
- 版本号 0.3.1 → 0.3.2

## v0.3.1（2026-12-14）· 交付准备度审计与修复

**3 个 P0（都会让交付结论出错）**

- 空跑也过闸门：`report --check` 对 0 用例、对无证据的失败用例放行；`run` 不读 pytest 退出码；`run --smoke` 永远 0 条 → 全部拦住（`total=0` 报问题、失败必须有截图、`collectError` 映射、gen 生成 `@pytest.mark.smoke`）
- 凭据进交付目录：事件流原样写 URL、报告原样复制 → 新增 `core/redact.py`，采集端与归档端都洗（`token=***`、去 userinfo）
- 定性表写反：文档 A=产品缺陷、代码 A=定位器失效 → 按代码重写，注明词表以 `core/triage.py` 为准

**P1（14 条，修 13 条）**

- lint 放行 gen 必红的用例（api/poll/无锚点断言）→ `assert.unsupported` / `assert.anchor` / `assert.snippet`
- `gen --dry-run` 真写盘 → 只算清单不落盘
- 证据链两处断：events 大小写不匹配挂不上用例、trace 链接指向从不复制的目录 → 统一 `CASE_RE`、report 归档 trace
- 错误路径 7 处 `internal.unexpected` → `usage.*` / `content.*` + 可执行 fix
- 未知参数静默忽略 → 一律 `usage.unknown-flag`（每个命令有参数白名单）
- 坏 config/facts 静默降级 → `content.config-bad` / `content.facts-bad`
- `init my-e2e` 忽略位置参数 → `usage.unexpected-arg`
- install 缺依赖清单、离线包内容过期 → 一并修 + `tools/check_dist.py` 防止再过期
- 关键命令无行为测试 → 新增 36 条 CLI 级测试（`tests-py/test_cli.py`）

**新增能力**

- `aatpy pipeline`：一条命令跑完 gen → verify → run → triage → report；跑前探活目标站点
- `aatpy session new`：一会话一目录（`sessions/<时间戳>-<任务名>`），多会话并行互不干扰
- `aatpy plan draft` / `plan fill`：Excel → 清单草稿 → 自动补锚点；拿不准的**带标注截图**问人

**文档**

- 全量重写（11 篇 + README），旧栈描述清零；`SUMMARY.md` 并入 README
- 示例抽样 18 条实跑通过

**测试**：148 → 251

## v0.3.0（2026-12-11）· 主语言切到 Python

- **Node 版已移除**：`agent-auto-test/` 整体删除，不再保留参考实现（历史留在 git 里）
- Python 版（`aatpy`）成为唯一实现，已迁 8 个命令：
  `version` `doctor` `ingest` `plan`（lint/lock）`gen` `verify` `run` `report`（--html / --check）
- 新增：审计日志（`.aat/logs/*.jsonl`，脱敏、seq 连续）、离线包构建（`tools/build-offline-bundle.py`）
- 待迁 7 个：`recon` `triage` `decide` `log` `replay` `init` `install`
- 测试：Python unittest 106 项；CI 改为 setup-python 3.12

## v0.2.0（2026-12-11）

主题：**证据与回放**。让"跑过了"变成"能被复核"。

### 新增

- `aat report --html` —— 网页版测试报告：结果表、失败归因、"这一轮没测什么"、逐步截图、事件流、trace 下载与回放命令；自包含目录（`report.html` + `evidence/`），零外链
- `aat replay [run-id]` —— 回放某次运行的 trace（`--list` 列清单，`--print` 只出命令）
- 逐步截图证据：`gen` 在每个动作后调 `shot()`，`run` 把图挂到用例，`report` 复制进 `evidence/`
- 事件流证据：每个用例采集 console / pageerror / xhr+fetch，写 `events/<caseId>.jsonl`（带 `schemaVersion`）
- trace 默认开启（`runner.options.trace`，可改 `retain-on-failure` / `off`），落在 run 目录内
- `aat install --dsh` / `--codebuddy` / `--to` —— 一条命令把 skill 装到客户端目录
- `test/contract/` 契约测试空壳（v0.2.x 填实现）

### 变更

- Runner 接口扩展：`capability.trace` / `capability.evidence`、`evidence(runDir)`、`openTrace(path)`；`readResults` 返回 `artifacts`
- 证据归一化从 cli 移进 adapter；`results.json` 增加顶层 `evidence{enabled,source}`；交付闸门读它
- `child_process` 从 `cli`/`core` 彻底移除（新增 `adapters/system/probe.mjs`，doctor 的 npm 探针、run 的 git 指纹走它）
- `check-layers` 开始管 cli 层；`core/report-html.mjs` 为纯渲染（零 IO）
- 测试目录合并：`tests/contract/` → `test/contract/`（此前 `test/` 与 `tests/` 只差一个字母）
- 设计文档 HTML 不再入库（由 `tools/build-doc.mjs` 生成，`check-docs` 存在才校验）

### 修复

- **url 断言的 glob 被当字符串**：`**/index.html` 永远匹配不上，反例（"错误密码应停在登录页"）全部误红；现在编译成正则，相对路径放宽 origin、`?` 正确转义
- 旧证据格式（缺 `schemaVersion`）按 v1 归一，升级 skill 后不再让 `results.json` 落盘失败
- `support/evidence.ts` 标记为生成物并随版本刷新，不再被 `verify` 误判手改
- HTML 报告：旧页不清理导致指向新证据、事件流静默截断、`.wrap` 类名冲突撑坏排版
- `doctor` 在无依赖环境引用未定义常量（CI 干净 checkout 才复现）

### 文档

- 新增 `docs/09-USAGE.md`（使用说明）、`docs/assets/` 架构图（分层 / 数据流 / 阶段）、本 CHANGELOG
- README/SUMMARY/02/03/05/08/09 口径同步

## v0.1.0（2026-12-11）

首个版本：`aat` 的 12 个契约命令（doctor / init / ingest / recon / decide / plan / gen / verify / run / triage / report / log）+ 3 个辅助命令（version / install / replay），scaffold 演示工程 7/7，离线测试与 CI。

- 架构：cli / core / adapters / schemas 四层，依赖只能向下
- 证据：失败截图与 trace（v0.1 仅失败时）
- 发布：`v0.1.0` tag + Release
