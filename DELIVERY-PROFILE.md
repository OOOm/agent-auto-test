# Delivery Profile

Repository: OOOm/agent-auto-test
Recorded by: ORCH-01
Last verified: 2026-12-11
Next review: when triggers, branch protection, release steps, or path filters change

## Facts

| # | Fact | Value | Status | Evidence |
|---|---|---|---|---|
| 1 | Triggers | `pull_request`（所有分支）+ `push` 到 `main`；单 job `offline checks` | verified | `.github/workflows/ci.yml`（2026-12-11 加） |
| 2 | Cost per run | 本地全量 `npm run check`（单测 + 三项检查）≈ 0.6 s；CI 首次 run 的回填见 PR-A | verified（本地）/ unverified（CI） | 本地实测 `npm run check` |
| 3 | Required checks | 无分支保护、无 ruleset（私有仓，未申请读取） | unverified | 无法读取；由 Human Owner 确认 |
| 4 | How a change lands | 规则：PR + Review APPROVE + CI 绿后由 Owner-Agent 合并，不直推。历史：初始化与改名两次直推发生在 Mission 之前 | verified | `git log --oneline main` |
| 5 | How it ships | 不发 npm 包；"交付"= 打 `v0.1.0` tag + GitHub Release，回滚 = 删 tag 并 revert 合并提交 | unverified | 无 release 工作流；按 docs/06 M0–M3 约定 |
| 6 | Docs and small changes | 无 path filter：docs 改动与代码改动同价（同一个 `offline checks` job） | verified | `.github/workflows/ci.yml` |

## Batching plan derived from the profile

```text
Expected runs per reviewable change: 3 change-request + 3 main（阶段级 PR，见下）
Rule: 每个阶段一个 PR，阶段内 issue 分支的提交先落到阶段分支，检查通过后再开 PR；
      PR 只开一次，review 意见折叠回去后合并；合并后不再向 main 补丁。
Path-aware job: no（仓库当前无 CI；M0 期间新增的 CI 只跑离线检查，不跑浏览器）
```

阶段划分（与 `missions/ATO-2026-001/MISSION.md` 的 issue 分组一致）：

| PR | 覆盖 issue | 内容 | 预期 CI |
|---|---|---|---|
| PR-A | #1 #2 #3 | 文档口径修正、仓库治理基线、离线 CI | 1 + 1 |
| PR-B | #4 #5 #6 | M0 骨架、schemas、M1 事实层 | 1 + 1 |
| PR-C | #7 #8 #9 #10 | M2 清单/执行、M3 归因交付、v0.1 验收与收尾 | 1 + 1 |

## Unverified

- Fact 3（required checks）—— 私有仓、未读取 ruleset —— 需 Human Owner 在 Settings → Rules 确认或明确"不设保护"
- Fact 5（release 路径）—— 尚未有 release 工作流 —— v0.1 收尾时随 tag 一并落地并回填

## Rules

- This file is repository state. It is not a Mission Manifest, not an approval, and it grants nothing.
- Every fact needs evidence (a path, a command, or a run link). "unverified" is a valid value; a guess is not.
- Update it in the same change that alters triggers, branch protection, release steps, or path filters.
- The Steward reads it at Intake; the Owner-Agent records it; Review compares it with the FLOW-REVIEW CI counts.
