# Delivery Profile

Repository: OOOm/agent-auto-test
Recorded by: ORCH-01
Last verified: 2026-12-16
Next review: when triggers, branch protection, release steps, path filters, or release status / batching change

## Facts

| # | Fact | Value | Status | Evidence |
|---|---|---|---|---|
| 1 | Triggers | `pull_request`（所有分支）+ `push` 到 `main`；单 job `offline checks`（步骤：`python tools/check.py` → `check_docs.py` → `check_labels.py`；`timeout-minutes: 5`；`concurrency` cancel-in-progress；无 path filter） | verified | `.github/workflows/ci.yml`（2026-12-15 核对）；PR #97 run `49346362104`、main run `49348499720` |
| 2 | Cost per run | 本地 `python3 tools/check.py`（编译 + **756** tests）≈ **27–30 s**（2026-12-15 本机 007 实现后 2 次：28.639 s / 28.669 s（wall 28.74/28.76 s）；006 收尾时（649）2 次 28.790/28.800 s、677 两次 29.640/29.683 s、669 两次 28.841/28.864 s、653 两次 28.643/29.212 s；005 实现后 2 次（618 时）：27.322 s / 27.547 s；003 收尾 26.1–28.9 s）；CI 单 job 近期实测 **26–47 s**（随平台波动，单次样本）：**004 PR #100 3 runs**：`49355710831` 47 s、`49358297159` 47 s、`49360164152` 40 s；**004 main** `49362118917` 33 s；**005 PR #103 2 成功 runs**：`49368886131`（06468cc，attempt 2）47 s、`49370684932`（f5976f5）47 s（另 attempt 1 因 runner 超时取消）；**005 main** `49374490403` 45 s；**006 PR runs（9 成功 + 1 次 superseded cancelled + main pending）**：`49381495851` 44 s、`49381765779` 35 s、`49382089226` 43 s、`49387712468` 47 s、`49390859624` 47 s、`49393965845` 52 s、`49395604222` 46 s、`49397090646` 48 s、`49399139828` 46 s 均 attempt 1 SUCCESS；`49390727906`（a7110c4）被 concurrency 取消（superseded，非失败）；main 待合并后 FLOW-REVIEW 记账（006 9+1+1）。**007 PR runs**：`49406314188`（cfa47b6）42 s（attempt 1 SUCCESS）；后续 run(s) 见 PR checks（本 PR #109，目标 1+1；FLOW-REVIEW 记账）；003 PR `49340101637` 39 s、`49343862444` 44 s、`49346362104` 46 s；003 的 main run `49348499720` 35 s；002 PR 26–37 s（5 runs：`49292760804`、`49297470510`、`49301378729`、`49306816695`、`49311172443`）；002 的 main run `49314024870` 44 s；**v0.9.3 案例修复 PR #115**：PR run `49722737285` 51 s、main run `49722902284` 50 s；**v0.9.4 login 自动识别 PR #117**：PR run `49727271322` 68 s、main run `49727464573` 49 s；**v0.9.5 0.9.3 实测反馈 PR #119**：PR run `49730958671` 62 s、main run `49731174175` 69 s；**v0.9.6 0.8.1 截图开关 PR #121**：PR run `49732870897` 63 s、main run `49733065167` 65 s；**v0.9.7 0.9.6 复测反馈 PR #123**：PR run `49740165489` 61 s、main run `49740348948` 62 s；**v0.9.8 锚点 exact 消歧 PR #125**：PR run `49743834617` 66 s、main run `49744032604` 66 s；**v0.9.9 ATO-2026-012 PR #134**：PR runs `49751881351` 66 s、`49752769608` 53 s、main run `49754197429` 62 s；**v0.9.10 ATO-2026-013 PR #137**：PR run `49757605825` 72 s、main run `49757893108` 63 s；**v0.9.11 ATO-2026-014 PR #144**：PR run `49768907042` 66 s、main run `49769183516` 59 s（attempt 1 被 5 分钟 job 超时取消 → rerun 成功）；**v0.9.12 ATO-2026-015 PR #147**：PR run `49772688489` 65 s、main run `49772980336` 61 s | verified | 本地 `time python3 tools/check.py`（2 次）；`gh run view`（004 job 时长 47/47/40/33 s；005 `49368886131` attempt 2 47 s、`49370684932` 47 s、main `49374490403` 45 s；006 `49381495851` 44 s、`49381765779` 35 s、`49382089226` 43 s、`49387712468` 47 s、`49390859624` 47 s + fallback runs 见 PR checks）与 `gh run list`（2026-12-15）；`missions/ATO-2026-002/flow/FLOW-REVIEW-001.md`、`missions/ATO-2026-003/flow/FLOW-REVIEW-001.md`、PR #100/#103 |
| 3 | Required checks | **无法配置必过检查**：私有仓 + 免费计划，`branches/main/protection` 返回 **403**（`Upgrade to GitHub Pro or make this repository public…`）；按 **DECISION-004**（默认 A：不设必过检查）以**协议合并**执行：PR + Review APPROVE + CI 绿 + DOC-SYNC 记录后由 Owner-Agent 合并；本轮不尝试平台变更 | unverified（平台不可达，已复现；协议替代已由 DECISION-004 接受） | `gh api repos/OOOm/agent-auto-test/branches/main/protection` → 403；`#12` MISSION-EVIDENCE（DECISION-004）；`docs/06-ROADMAP.md` 与本档案 |
| 4 | How a change lands | 规则：PR + Review APPROVE + CI 绿 + DOC-SYNC 记录后由 Owner-Agent 合并，不直推；实证：PR #106 squash `00a6ef5`（2026-12-15）、PR #103 squash `e6460f0`（2026-12-15）、PR #100 squash `11bf9ea`（2026-12-15）、PR #97 squash `dfa0e5a`（2026-12-15）、PR #94 squash `0173b27`（2026-12-14）；PR #115 squash `8bdb1ec`（2026-12-16，v0.9.3）、PR #117 squash `5815e9f`（2026-12-16，v0.9.4）、PR #119 squash `e4ac2be`（2026-12-16，v0.9.5）、PR #121 squash `240460d`（2026-12-16，v0.9.6）、PR #123 squash `ffaf35f`（2026-12-16，v0.9.7）、PR #125 squash `2887eeb`（2026-12-16，v0.9.8）、PR #134 squash `2fcbcb7`（2026-12-16，v0.9.9，ATO-2026-012）、PR #137 squash `f48cf11`（2026-12-16，v0.9.10，ATO-2026-013）、PR #144 squash `198a8b6`（2026-12-16，v0.9.11，ATO-2026-014）、PR #147 squash `a1a0a15`（2026-12-16，v0.9.12，ATO-2026-015）；007 PR 待合并；历史初始化与改名两次直推发生在 Mission 之前 | verified | `git log --oneline main`；`gh pr view 94/97/100/103/106`（MERGED）；`missions/ATO-2026-002/flow/FLOW-REVIEW-001.md`、`missions/ATO-2026-003/flow/FLOW-REVIEW-001.md`、`missions/ATO-2026-006/flow/` |
| 5 | How it ships | 不发 PyPI/npm；"交付"= 打 `vX.Y.Z` tag + GitHub Release + 离线 zip（按需构建）。当前 latest tag/Release = **v0.9.12**；**v0.9.12 已发布**（tag + Release + 离线包 `agent-auto-test-v0.9.12-python-3.12-win_amd64.zip`，由 Human Owner 决定发布（A3）；含 v0.9.10 之后全部改动 = **v0.9.11 + v0.9.12**，v0.9.11 未单独发 tag）；历史已发范围 **v0.1.0–v0.9.12（35 个 tag / 35 个 Release）**；仓库**无 dist**（`dist/` 不入库，资产在 Release） | verified（发布状态事实） | `git tag -l --sort=-v:refname`（latest v0.9.12，35 个）；`gh release list --limit 100`（latest v0.9.12，35 个）；`aatpy/__init__.py` / `package.json` / `pyproject.toml` = 0.9.12 |
| 6 | Docs and small changes | 无 path filter：docs / README / CHANGELOG / 本档案 / 锁文件改动与代码改动同价，都跑同一个 `offline checks` job（`check.py` → `check_docs.py` → `check_labels.py`）；无 docs-only 专用 job | verified | `.github/workflows/ci.yml`（无 `paths` 过滤、单 job 3 步）；2026-12-15 复核 |

## Batching plan derived from the profile

```text
Expected runs per reviewable change: 1 change-request + 1 main（单 Mission 单 PR；docs / 返工 push 会重跑同一 PR）
Rule: 一个 Mission 一个 PR；PR 只开一次，review 意见与 docs 收尾折叠回同一 PR；合并后不再向 main 补丁；
      PR + Review APPROVE + CI 绿 + DOC-SYNC 记录后由 Owner-Agent 合并
Path-aware job: no（单 job 只跑离线检查，不跑浏览器；docs 与代码同价）
Project tracking: 无 GitHub Project（#98/#101/#104 声明）；进度以 issue 状态、lane/* 标签、PR 与协议评论为准
```

实际 batching（以 FLOW-REVIEW 记录为准）：

| Mission | PR | PR runs | main runs | 说明 |
|---|---|---|---|---|
| ATO-2026-002 | #94 | 5 | 1 | 实际 **5+1**（5 PR + 1 main）；4 轮 REVISE 返工 push 各重跑同一 PR；目标 1+1 |
| ATO-2026-003 | #97 | 3 | 1 | 实际 **3+1**（3 PR + 1 main）；2 次 docs-only 收尾（O1–O4、F1）重跑同一 PR；0 次代码 REVISE；目标 1+1 |
| ATO-2026-004 | #100 | 3 | 1 | 实际 **3+1**（3 PR runs `49355710831`/`49358297159`/`49360164152` + main `49362118917`）；2 次收尾（O1–O5、F1）重跑同一 PR；目标 1+1 |
| ATO-2026-005 | #103 | 2 | 1 | 实际 **2+1**（2 成功 PR runs `49368886131`（attempt 2）/`49370684932` + main `49374490403`；另 1 次取消 attempt）；docs 收尾 `f5976f5` 重跑同一 PR；目标 1+1 |
| ATO-2026-006 | #106 | 9 成功 + 1 cancelled | 目标 1 | security/medium/A2；已知 9 次 PR run 均 SUCCESS（44/35/43/47/47/52/46/48/46 s，attempt 1）+ 1 次 superseded cancelled（`49390727906` concurrency）；main pending；目标 1+1；三次 CODE-REVIEW 后按 Owner 授权 final fallback（N8 ①/③ residual；保留 N7-A/B2/O1/O3） |
| ATO-2026-007 | #109 | 1 成功（+修复/docs 收尾 runs 见 PR checks） | 目标 1 | feature/medium/A2；R3b 离线 Python 栈 wheels（13 包 + 显式 colorama）、可选 install-python.cmd、check_dist/check_install/N6 映射 7/7/10/10/10、docs/02 缺口重排、docs/06 R3b 关闭 + T14；真实 `--no-node` 构建 + `check_dist` 已做（zip 42.85 MB/13 wheels，证据 `/tmp/ato-evidence/ato-2026-007/`；dist/.cache 已清理）；`49406314188`（cfa47b6）42 s SUCCESS；full 构建/`check_install`/Windows 真机等 T14；main 待 FLOW-REVIEW |
| v0.9.3（案例修复，无 Mission 记录） | #115 | 1（`49722737285`，51 s） | 1（`49722902284`，50 s） | 用户会话 20261216-110037-vclmop查询冒烟 复盘 + 8 个工具缺陷修复；见 `docs/12-VCLMOP-SMOKE-CASE.md`；目标 1+1 |
| v0.9.4（login 自动识别，无 Mission 记录） | #117 | 1（`49727271322`，68 s） | 1（`49727464573`，49 s） | login 自动识别登录表单（selector 可省略）；目标 1+1 |
| v0.9.5（0.9.3 实测反馈，无 Mission 记录） | #119 | 1（`49730958671`，62 s） | 1（`49731174175`，69 s） | 报告头/截图等待/triage teardown 规则/log show results/config 写回/base-url/recon css；目标 1+1 |
| v0.9.6（0.8.1 截图开关，无 Mission 记录） | #121 | 1（`49732870897`，63 s） | 1（`49733065167`，65 s） | shotStabilize/shotFullPage/shotReadyTimeoutMs 别名/shot_env 统一；目标 1+1 |
| v0.9.7（0.9.6 复测反馈，无 Mission 记录） | #123 | 1（`49740165489`，61 s） | 1（`49740348948`，62 s） | 大 auth-state 走 --filename、runId 对齐、Node tracing 可配、exitCode JSON；目标 1+1 |
| v0.9.8（锚点 exact 消歧，无 Mission 记录） | #125 | 1（`49743834617`，66 s） | 1（`49744032604`，66 s） | 锚点 name 子串冲突 → 短 name 加 exact:true；Python/Node gen 同步；目标 1+1 |
| ATO-2026-012（0.9.x 反馈收口，Mission Team） | #134 | 2（`49751881351` 66 s、`49752769608` 53 s） | 1（`49754197429`，62 s） | T2 失败路径兜底截图、T3 Excel 话术、T4 同名锚点结论不改、T5 维持未定位、docs/12 §十 验收清单；目标 1+1，实际 2 PR（第 2 次 docs 收尾）+1 main |
| ATO-2026-013（0.9.6 报告定位可靠性 + 批量冒烟，Mission Team） | #137 | 1（`49757605825`，72 s） | 1（`49757893108`，63 s） | 2.1 默认 exact、do click/fill 定位、maxP0/通过标准、workers+run --workers/--trace、do --timeout、status；目标 1+1；**v0.9.10 已发布**（2026-12-16，A3 批准） |
| ATO-2026-014（0.9.10 反馈跟进：ingest 回归 + plan draft 断言草案 + minRows，Mission Team） | #144 | 1（`49768907042`，66 s） | 1（`49769183516`，59 s；attempt 1 超时取消） | R1 ingest 判定收紧 + `--sheet`、R2 plan draft 断言草案、R3 minRows、R4 断言顺序文档、R8 fingerprint；目标 1+1 |
| ATO-2026-015（HTML 报告升级：灯箱 + xlsx + 单文件分享，Mission Team） | #147 | 1（`49772688489`，65 s） | 1（`49772980336`，61 s） | R1 灯箱预览、R2 `report --xlsx`、R3 `report --html --standalone`；目标 1+1；**v0.9.12 已发布**（2026-12-16，A3 批准；含 0.9.11 全部内容） |

> `1 change-request + 1 main` 是目标而非硬上限：返工 / docs 收尾导致同一 PR 多次 run，不额外产生 main run；**002 实际 5+1、003 实际 3+1、004 实际 3+1、005 实际 2+1**，已列在上表；006 实际 9 成功 + 1 cancelled（main pending），目标 1+1；007 实际 1 成功 PR run（`49406314188` 42 s）+ 后续修复/docs 收尾 runs 见 PR checks/FLOW-REVIEW，目标 1+1。无 GitHub Project；不新建 Project 或 label。

## Unverified

- **Fact 3**：403 仍复现；不设必过检查已按 **DECISION-004** 接受（**协议合并**：PR + Review APPROVE + CI 绿 + DOC-SYNC 记录 → Owner-Agent 合并），未在平台配置必过检查；若仓库公开或升级 Pro，再评估 ruleset。不声称已配置 required checks。
- **发布 / SPEC**：latest tag/Release = **v0.9.12**（已由 Human Owner 决定发布（A3 批准）；资产为 51 MB 离线包 `agent-auto-test-v0.9.12-python-3.12-win_amd64.zip`，含可选 Python 栈 wheels；本地 full 构建 + `check_install`/`check_dist` 通过，Windows 真机未验证；**0.9.10 之后所有改动（0.9.11 + 0.9.12）都在这一版，一条版本路径**）；仓库无 dist（`dist/` 不入库，资产在 Release）；SPEC 口径由 Human Owner 决定。
- **已知残差（非本档案 Facts 1–6；006 final fallback）**：`package-lock.json` 根 `devDependencies` 与 `package.json` 既有漂移（`N11`，仅登记，不声称一致）；N9（auth-state 非注入错误静态 JS/裸片段边界；**006 不重开**）、N7-B（raw/test-results/trace/PNG/源 shots index/旧 results/旧 `.aat`/Node 原始 events/页面文本/生成 `tests/` 标签等保留原文；N7-A 已洗新 run results labels/report labels/归档 shots index；**归档 index 仅保留 object+字符串 label 行，语法坏行/非对象/label 非字符串或缺失行跳过（B2）；当前 run 无源 index 时旧归档 index 不自动清理（O3）**）、**N8 ①/③ accepted residual（final fallback；old-main 行为，不宣称已修）**：① 自由文本/相对 URL（`/p?token=...`、`?token=...`、`#/route?...`、`//u:p@host/...`）不自动结构遮罩；③ 嵌套 `next=`/`redirect=` 不递归；嵌套 scheme-less/裸 userinfo、混合编码内层 path、顶层 percent-encoded userinfo、`goto alice:secret@host/...` username 部分保留（O2/O7 文档化）；N8 ②④⑤（`<3` 短值不全局替换、旧日志/旧 run 不迁移、`baseUrl` 运行期透传）；**R1–R10 old-main 恢复**：fill/结构 known 值（`#secret`、`//secret`、`?secret`、`https://`、`x?secret`、`/p?token=SECRET99` 等）在独立/fill 上下文整段 `***`；完整/绝对 URL known 整段（含句末/中文标点/`/more`/`.&phone`）；R7 host/phone、R1–R9 保持；参数表三处维护（欠账 #4，旧 #5）与 `recon --driver` 非法值边界（未校验/未承诺）见 `docs/06-ROADMAP.md`。**R3b 已于 ATO-2026-007 关闭；T14 手工 residual**：full（含 Node）构建、`check_install` 真 full zip、Windows 10/11 默认 `install.cmd`、`install-python.cmd` 两序、Python doctor 7 探针、`runner.kind=pytest`+`browser.driver=pytest` run/smoke、Chrome/Edge、greenlet/Device Guard/IT 白名单、`.deps` 回退、包体积/版本匹配、baseUrl+pytest、GBK 控制台、失败路径；owner Human Owner/DEV-01，trigger 有 Windows 目标机或可用 Node 构建机时；**不写 Windows 已验证**。**#1 指纹键名、N2、N6、N10 已于 ATO-2026-005 关闭；N7-A、B2、O1、O3、O2/O7 文档保留；N8 ①/③ 为 accepted residual（final fallback）**；不声称 N11/N9/其他残差已修；不宣称“①/③ 已修/任意 URL 形态/应洗面 0”。
- **007 验证边界**：本机已真实执行 `--no-node` 构建 + `check_dist`（zip/13 wheels/哈希见 `/tmp/ato-evidence/ato-2026-007/`，构建后清 `dist/`/`.cache`）；`check_install` 对 `--no-node` zip 预期失败（缺 `NODE_REQUIRED`，记录 T14，不冒充通过）；未执行 full 构建/`check_install` 真 full zip/Windows 真机，均列 T14。
- **未新增自动验证**：未配置 required checks、未做 GitHub Project API 全量枚举、未执行发布动作；Fact 3 的 `gh api …/protection → 403` 探针已执行（结果 unverified/平台不可达）；不伪造验证。CI 时间随运行波动，见 Fact 2 的范围与 run id。

## Rules

- This file is repository state. It is not a Mission Manifest, not an approval, and it grants nothing.
- Every fact needs evidence (a path, a command, or a run link). "unverified" is a valid value; a guess is not.
- Update it in the same change that alters triggers, branch protection, release steps, or path filters.
- The Steward reads it at Intake; the Owner-Agent records it; Review compares it with the FLOW-REVIEW CI counts.
