# Delivery Profile

Repository: OOOm/agent-auto-test
Recorded by: ORCH-01
Last verified: 2026-12-15
Next review: when triggers, branch protection, release steps, path filters, or release status / batching change

## Facts

| # | Fact | Value | Status | Evidence |
|---|---|---|---|---|
| 1 | Triggers | `pull_request`（所有分支）+ `push` 到 `main`；单 job `offline checks`（步骤：`python tools/check.py` → `check_docs.py` → `check_labels.py`；`timeout-minutes: 5`；`concurrency` cancel-in-progress；无 path filter） | verified | `.github/workflows/ci.yml`（2026-12-15 核对）；PR #97 run `49346362104`、main run `49348499720` |
| 2 | Cost per run | 本地 `python3 tools/check.py`（编译 + **677** tests）≈ **27–30 s**（2026-12-15 本机 006 CODE-REVIEW-002 修复后 2 次：29.640 s / 29.683 s（wall 29.74/29.77 s）；CODE-REVIEW-001 修复后 2 次（669 时）：28.841 s / 28.864 s；006 初版 2 次（653 时）：28.643 s / 29.212 s；005 实现后 2 次（618 时）：27.322 s / 27.547 s；003 收尾 26.1–28.9 s）；CI 单 job 近期实测 **26–47 s**（随平台波动，单次样本）：**004 PR #100 3 runs**：`49355710831` 47 s、`49358297159` 47 s、`49360164152` 40 s；**004 main** `49362118917` 33 s；**005 PR #103 2 成功 runs**：`49368886131`（06468cc，attempt 2）47 s、`49370684932`（f5976f5）47 s（另 attempt 1 因 runner 超时取消）；**005 main** `49374490403` 45 s；**006 PR runs（KNOWN 4 次均 SUCCESS attempt 1）**：`49381495851`（e8565f5）44 s、`49381765779`（b645740）35 s、`49382089226`（74a78de）43 s、`49387712468`（44922d1，CODE-REVIEW-001 修复）47 s；**CODE-REVIEW-002 B1-A/B1-B 修复提交触发的 run(s) 见 PR checks**（由 Next review/FLOW-REVIEW 记账；最终 main run 待合并后记录）；003 PR `49340101637` 39 s、`49343862444` 44 s、`49346362104` 46 s；003 的 main run `49348499720` 35 s；002 PR 26–37 s（5 runs：`49292760804`、`49297470510`、`49301378729`、`49306816695`、`49311172443`）；002 的 main run `49314024870` 44 s | verified | 本地 `time python3 tools/check.py`（2 次）；`gh run view`（004 job 时长 47/47/40/33 s；005 `49368886131` attempt 2 47 s、`49370684932` 47 s、main `49374490403` 45 s；006 `49381495851` 44 s、`49381765779` 35 s、`49382089226` 43 s、`49387712468` 47 s + B1-A/B fix runs 见 PR checks）与 `gh run list`（2026-12-15）；`missions/ATO-2026-002/flow/FLOW-REVIEW-001.md`、`missions/ATO-2026-003/flow/FLOW-REVIEW-001.md`、PR #100/#103 |
| 3 | Required checks | **无法配置必过检查**：私有仓 + 免费计划，`branches/main/protection` 返回 **403**（`Upgrade to GitHub Pro or make this repository public…`）；按 **DECISION-004**（默认 A：不设必过检查）以**协议合并**执行：PR + Review APPROVE + CI 绿 + DOC-SYNC 记录后由 Owner-Agent 合并；本轮不尝试平台变更 | unverified（平台不可达，已复现；协议替代已由 DECISION-004 接受） | `gh api repos/OOOm/agent-auto-test/branches/main/protection` → 403；`#12` MISSION-EVIDENCE（DECISION-004）；`docs/06-ROADMAP.md` 与本档案 |
| 4 | How a change lands | 规则：PR + Review APPROVE + CI 绿 + DOC-SYNC 记录后由 Owner-Agent 合并，不直推；实证：PR #103 squash `e6460f0`（2026-12-15）、PR #100 squash `11bf9ea`（2026-12-15）、PR #97 squash `dfa0e5a`（2026-12-15）、PR #94 squash `0173b27`（2026-12-14）；历史初始化与改名两次直推发生在 Mission 之前 | verified | `git log --oneline main`；`gh pr view 94/97/100/103`（MERGED）；`missions/ATO-2026-002/flow/FLOW-REVIEW-001.md`、`missions/ATO-2026-003/flow/FLOW-REVIEW-001.md` |
| 5 | How it ships | 不发 PyPI/npm；"交付"= 打 `vX.Y.Z` tag + GitHub Release + 离线 zip（按需构建）。当前 latest tag/Release = **v0.8.0**；**v0.9.0 未发布**（无 v0.9.0 tag/Release；版本文件已是 0.9.0；仓库**无 dist**（无 `dist/` 目录））；历史已发范围 **v0.1.0–v0.8.0（24 个 tag / 24 个 Release）**。发布/SPEC 决策由 Human Owner 决定，本档案只记事实、不代决 | verified（发布状态事实；发布/SPEC 决定未做） | `git tag -l --sort=-v:refname`（latest v0.8.0，24 个）；`gh release list --limit 100`（latest v0.8.0，24 个）；`git tag -l v0.9.0` 空；`ls dist` 不存在；`aatpy/__init__.py` / `package.json` / `pyproject.toml` = 0.9.0 |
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
| ATO-2026-006 | #106 | 4（+修复 runs 见 PR） | 目标 1 | security/medium/A2；已知 4 次 PR run 均 SUCCESS（44/35/43/47 s，attempt 1；第 3 次为 profile 补记 docs 收尾，第 4 次为 CODE-REVIEW-001 B1/B2 修复）；CODE-REVIEW-002 B1-A/B1-B 修复提交与后续 runs 见 PR checks/FLOW-REVIEW；main 待 FLOW-REVIEW；目标 1+1 |

> `1 change-request + 1 main` 是目标而非硬上限：返工 / docs 收尾导致同一 PR 多次 run，不额外产生 main run；**002 实际 5+1、003 实际 3+1、004 实际 3+1、005 实际 2+1**，已列在上表；006 实际 PR 4（+修复 runs；main 待 FLOW-REVIEW），目标 1+1。无 GitHub Project；不新建 Project 或 label。

## Unverified

- **Fact 3**：403 仍复现；不设必过检查已按 **DECISION-004** 接受（**协议合并**：PR + Review APPROVE + CI 绿 + DOC-SYNC 记录 → Owner-Agent 合并），未在平台配置必过检查；若仓库公开或升级 Pro，再评估 ruleset。不声称已配置 required checks。
- **发布 / SPEC**：latest tag/Release = v0.8.0；v0.9.0 未发布；仓库无 dist（无 `dist/` 目录）；是否/何时发布 v0.9.0、构建离线包、SPEC 口径由 Human Owner 决定，本档案不代决、本 Mission 不创建 tag/Release。
- **已知残差（非本档案 Facts 1–6；006 只收窄批准范围；CODE-REVIEW-001 后精确化）**：`package-lock.json` 根 `devDependencies` 与 `package.json` 既有漂移（`N11`，仅登记，不声称一致）；N9（auth-state 非注入错误静态 JS/裸片段边界；**006 不重开**）、N7-B（raw/test-results/trace/PNG/源 shots index/旧 results/旧 `.aat`/Node 原始 events/页面文本/生成 `tests/` 标签等保留原文；N7-A 已洗新 run results labels/report labels/归档 shots index；**归档 index 仅保留 object+字符串 label 行，语法坏行/非对象/label 非字符串或缺失行跳过（B2）；当前 run 无源 index 时旧归档 index 不自动清理（O3）**）、N8 ②④⑤（`<3` 短值不全局替换、旧日志/旧 run 不迁移、`baseUrl` 运行期透传；①/③ 已修有界，**B1-A/B1-B 后：完整/绝对 URL known 值按 old main R10 整段 `***`（含句末/中文标点/`:`/`/more`/`.&phone`）；结构/片段/前缀相对 known 值不整段替换、不删 `?`/`#`/`//`，交由 URL span（多参数/短 token/嵌套 next/逗号）；known-value 扩展回退 old-main**；**明确 residual**：嵌套 scheme-less/裸 userinfo（`next=alice:secret@site.example/path?token=...`）、混合编码内层 path、顶层 percent-encoded userinfo、`goto alice:secret@host/...` username 部分、depth>2、双重/多重编码、非 URL/opaque 内层、顶层非 http(s) scheme、自由文本裸 `user:pass@host`、内层 path 秘密、空白/引号截断/畸形超长、裸 `token=ab`）、R3b（离线 Python 栈 wheels）、参数表三处维护（欠账 #4，旧 #5）与 `recon --driver` 非法值边界（未校验/未承诺）见 `docs/06-ROADMAP.md`。**#1 指纹键名、N2、N6、N10 已于 ATO-2026-005 关闭；N7-A 与 N8 ①/③ 已于 ATO-2026-006 收窄/有界修复（N7 不整项关闭；N8 ②④⑤ 保留），CODE-REVIEW-001 B2/O1/O2/O3 与 CODE-REVIEW-002 B1-A/B1-B 已修复/收口**；不声称 N11/N9/其他残差已修；不宣称“任意 URL 形态”全部已洗。
- **未新增自动验证**：未配置 required checks、未做 GitHub Project API 全量枚举、未执行发布动作；Fact 3 的 `gh api …/protection → 403` 探针已执行（结果 unverified/平台不可达）；不伪造验证。CI 时间随运行波动，见 Fact 2 的范围与 run id。

## Rules

- This file is repository state. It is not a Mission Manifest, not an approval, and it grants nothing.
- Every fact needs evidence (a path, a command, or a run link). "unverified" is a valid value; a guess is not.
- Update it in the same change that alters triggers, branch protection, release steps, or path filters.
- The Steward reads it at Intake; the Owner-Agent records it; Review compares it with the FLOW-REVIEW CI counts.
