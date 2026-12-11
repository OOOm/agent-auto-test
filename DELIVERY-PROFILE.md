# Delivery Profile

Repository: OOOm/agent-auto-test
Recorded by: ORCH-01
Last verified: 2026-12-11
Next review: when triggers, branch protection, release steps, or path filters change

## Facts

| # | Fact | Value | Status | Evidence |
|---|---|---|---|---|
| 1 | Triggers | `pull_request`（所有分支）+ `push` 到 `main`；单 job `offline checks` | verified | `.github/workflows/ci.yml`（2026-12-11 加） |
| 2 | Cost per run | 本地全量 `npm run check` ≈ 0.6 s；CI 单 job **10 s**（含 checkout + setup-node） | verified | 本地实测；[run 48698418098](https://github.com/OOOm/agent-auto-test/actions/runs/48698418098) |
| 3 | Required checks | **无法配置必过检查**：私有仓 + 免费计划，`branches/main/protection` 返回 403（需 GitHub Pro 或公开仓库）。现状靠协议：PR + Review APPROVE + CI 绿后合并 | unverified（平台不可达，已复现） | `gh api repos/OOOm/agent-auto-test/branches/main/protection` → 403 |
| 4 | How a change lands | 规则：PR + Review APPROVE + CI 绿后由 Owner-Agent 合并，不直推。历史：初始化与改名两次直推发生在 Mission 之前 | verified | `git log --oneline main` |
| 5 | How it ships | 不发 npm 包；"交付"= 打 `vX.Y.Z` tag + GitHub Release；回滚 = 删 tag 并 revert 合并提交。已发：v0.1.0（d388bc3）；v0.2.0 随 ATO-2026-006 合并后打 tag | verified | `git tag -l`；`gh release list` |
| 6 | Docs and small changes | 无 path filter：docs 改动与代码改动同价（同一个 `offline checks` job） | verified | `.github/workflows/ci.yml` |

## Batching plan derived from the profile

```text
Expected runs per reviewable change: 3 change-request + 3 main（阶段级 PR，见下）
Rule: 每个阶段一个 PR，阶段内 issue 分支的提交先落到阶段分支，检查通过后再开 PR；
      PR 只开一次，review 意见折叠回去后合并；合并后不再向 main 补丁。
Path-aware job: no（单 job 只跑离线检查，不跑浏览器；docs 与代码同价）
```

阶段划分（与 `missions/ATO-2026-001/MISSION.md` 的 issue 分组一致）：

| PR | 覆盖 issue | 内容 | 预期 CI |
|---|---|---|---|
| PR-A | #1 #2 #3 #4 | 架构定稿、文档口径修正、治理基线、离线 CI | 1 + 1 |
| PR-B | #5 #6 #7 | M0 骨架、schemas、M1 事实层 | 1 + 1 |
| PR-C | #8 #9 #10 #11 | M2 清单/执行、M3 归因交付、v0.1 验收与收尾 | 1 + 1 |

## Unverified

- Fact 3 的**结果已确认**（不可达），但"接受不设必过检查"需要 Human Owner 明确一次：公开仓库或升级 Pro 才能配 ruleset。当前按"协议合并"执行（见 DECISION-004）。
- Fact 5 的**执行**：v0.1.0 已按此路径发布；v0.2.0 在 ATO-2026-006 合并后打 tag，打完后本行可删

## Rules

- This file is repository state. It is not a Mission Manifest, not an approval, and it grants nothing.
- Every fact needs evidence (a path, a command, or a run link). "unverified" is a valid value; a guess is not.
- Update it in the same change that alters triggers, branch protection, release steps, or path filters.
- The Steward reads it at Intake; the Owner-Agent records it; Review compares it with the FLOW-REVIEW CI counts.
