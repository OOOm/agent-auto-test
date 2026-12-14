# agent-auto-test · 一页总结

给 CodeBuddy 用的 skill：**AI 辅助 Web 端到端测试**。

一句话主张：**模型只做决策，执行全部走命令，过程可审计。**

---

## 现在有什么

```
idea/agent-auto-test/
├── agent-auto-test/            ← 装到 ~/.codebuddy/skills/ 的就是这个目录
│   ├── SKILL.md              薄壳：只讲"什么时候调哪个命令、什么情况必须停"
│   ├── references/           判断依据（6 篇）+ vendor/playwright-cli（微软官方原文）
│   └── assets/scaffold/      可跑的测试工程模板
├── docs/                     设计文档 00–09（HTML 版由 build-doc 生成，不入库）
├── scaffold/                 测试工程源（含本地演示页，7 条用例）
├── tools/                    check.py（单测）、check_docs.py、build_doc.py、render_arch.py、build-offline-bundle.py
├── install.sh / install.ps1  安装到 ~/.codebuddy/skills/
└── README.md                 安装与取舍说明
```

## 设计的三条主线

**1. 决策与执行分离。** 模型的输出是"决策记录"（`aat decide`，带 `rationale` + 证据引用 + `inputsHash`），不是代码。凡是两步之间不该有自由度的地方，都做成命令。

**2. 命令化 + 退出码语义。** 17 个子命令，每个都有 `--json` 契约。退出码 `0` 成功 / `1` 内容不达标 / `2` 用法错 / `3` 环境缺件 / `4` 需人工介入。**3 和 4 是硬停**——弱模型最危险的行为就是在环境缺件时自己发明绕过方案。

**3. 可审计。** JSONL 只追加，`runId + seq` 缺号即损坏；`plan.json` 冻结 sha256；日志默认原样记录（测试环境，`--redact` 可选）。要能回答"这条用例谁决定加的、当时看的哪份证据"。

**4. 模块可换。** 浏览器驱动 / 测试执行器 / 报告渲染 / 文档解析 四条缝隙各是一个 adapter，`core` 不认识 Playwright。换 pytest 只加 adapter + 改配置一行。

## 三条硬规则（写在 SKILL.md 里压住弱模型）

| 规则 | 为什么 |
|---|---|
| locator 只能引用 `facts` 里的 `anchor.id`，不许自己拼 | 靠提示词禁止"猜选择器"对弱模型无效，靠结构才行 |
| `plan.json` 先 lint 再 lock，不许手改 gen 产物 | 手改会与清单脱钩，下次生成就覆盖 |
| `report --check` 不通过不出报告（必须写"这轮没测什么"） | 一堆全绿的用例最容易掩盖大片空白 |

## 你已经拍板的三件事

| 议题 | 你的选择 |
|---|---|
| 测试范围 | Web UI 端到端（Playwright） |
| 交付形态 | skill 为主 + 自带可跑脚手架 |
| 装在哪 | 公司 Windows 机器，用户级 `~/.codebuddy/skills/` |
| SVN 接入 | 读本地工作副本（`svn update` 由人做，命令不碰凭据） |
| Excel 组织 | 一个 sheet 一个模块，一个文件多模块 |

## 已实现 / 已验证

| 部分 | 状态 |
|---|---|
| 测试工程 `scaffold/` | **真跑通过 7/7**：登录态复用、搜索、分页、空态、必填校验、新建回显 |
| 踩到并修掉的坑 | `video: 'retain-on-failure'` 要下载 ffmpeg，公司机器必挂 → 改 `off`，证据用 trace + 失败截图 |
| `references/` 知识层 | 完成：用例清单、编码规约、失败归因、抖动隔离、公司环境、排障、输入源 |
| 微软官方内核 | 原样收录（Apache-2.0，附 NOTICE + LICENSE） |
| 设计文档 | 完成 00–09，`node tools/check-docs.mjs` 0 error |
| 安装 | `install.sh` 用假 HOME 验证过，重复安装被正确拒绝（退出码 1） |

## 未实现（v0.2 范围）

- 契约测试实现（`test/contract/` 目前是空壳 + 用例名）
- 换栈演练（pytest adapter）
- `log prune` / `log recurring`
- Windows 便携包分发（`@playwright/cli` 的 cli 驱动验证）

## 两件事等你定

1. **列识别从严还是从宽**：关键列（标题/步骤/预期）缺失时，是"跳过该列继续"还是"整表拒绝"？
2. **ingest 层要不要机械去重**：同一功能在多个 sheet 各写一遍是常态时，解析层按"编号+标题"去重并出报告，还是全部推给 `plan` 阶段？

> 原本的第三件"那版解析器怎么处理"已定：**转正**为正式交付物（R1），23 项单测作为回归护栏。

## 怎么用

```bash
# 1) 安装（装到 ~/.codebuddy/skills/agent-auto-test）
bash install.sh                    # macOS/Linux
.\install.ps1                      # Windows PowerShell

# 2) 自检
node tools/verify-skill.mjs

# 3) 在 CodeBuddy 里直接说需求，触发词写在 SKILL.md 的 description 里
#    "用 agent-auto-test 给采购订单列表页写一套 E2E，先跑冒烟"
```

命令未就绪期间，`SKILL.md` 末尾有「手工兜底」映射表，且强制声明"这不是命令产物"——所以现在装上就能用，只是没有审计日志。

## 文档在哪

| 文件 | 内容 |
|---|---|
| `docs/00-ARCHITECTURE.md` | 分层、单向依赖、四条换栈缝隙、自由度地图 |
| `docs/01-WORKFLOW.md` | 八阶段（ingest → report），每阶段"谁决策/跑什么/产出/日志/从哪退回" |
| `docs/02-CLI-CONTRACT.md` | 17 个子命令的参数、JSON 输出、退出码、状态 |
| `docs/03-DATA-MODEL.md` | sources/facts/plan/run/triage/decision/log 七组结构 + 断言词表 |
| `docs/04-AUDIT-LOG.md` | 事件词表、必记项、日志内容与留存、审计查询 |
| `docs/05-ADAPTERS.md` | adapter 接口、契约测试、换栈手册 |
| `docs/06-ROADMAP.md` | M0–M4，每级带验收命令 |
| `docs/07-INPUTS.md` | SVN 接入、Excel/Word 解析规则、已知限制 |
| `docs/08-IMPLEMENTATION.md` | 目录级依赖规则、四组接口、`AatError` 错误模型、命令注册表 |
| `docs/09-USAGE.md` | **使用说明**：5 分钟上手、命令速查、三种起步场景、常见问题、CI 接法 |
| `docs/agent-auto-test-设计文档.html` | 由 `node tools/build-doc.mjs` 生成的单文件 HTML（构建产物，不入库） |

文档改了重跑 `node tools/build-doc.mjs` 生成 HTML（该文件不入库，避免每次改文档产生 100KB+ diff）。

## 下一步

`docs/06-ROADMAP.md` 的 M0：`bin/aat.mjs` + 日志 + `doctor`。验收命令已经写在文档里，实现完照着跑即可。
