# agent-auto-test · AI 辅助 Web 端到端测试

给 CodeBuddy（以及任何读 `SKILL.md` 的 agent）用的 skill：**模型只做决策，执行全走命令，过程可审计。**

```
模型决定：测什么 · 用哪个锚点 · 期望什么 · 红了算谁的问题 · 这轮没测什么
命令负责：探查 · 渲染用例 · 执行 · 归因初判 · 出报告 · 记日志
```

> **第一次用？直接看 [`docs/09-USAGE.md`](docs/09-USAGE.md)**：装它、跑它、看懂输出，五分钟。
>
> 当前版本 **v0.2.0**（证据与回放：逐步截图 / 事件流 / trace 回放 / HTML 报告），变更见 [`CHANGELOG.md`](CHANGELOG.md)。

![架构](docs/assets/arch-layers.svg)

三层边界：模型只做决策 · `bin` 只做查表与收口 · `core` 不碰子进程 · `adapters` 是唯一接触外部技术栈的地方。
完整三张图（分层 / 数据流 / 阶段）见 [`docs/assets/architecture.html`](docs/assets/architecture.html)。

## 三份东西

| 目录 | 是什么 | 谁用 |
|---|---|---|
| `agent-auto-test/` | skill 本体，装到 `~/.codebuddy/skills/` | CodeBuddy 的模型 |
| `docs/` | 设计文档 00–09（架构/工作流/CLI 契约/数据模型/审计日志/适配器/路线图/输入源/实现架构/**使用说明**） | 你和后来接手的人 |
| `scaffold/` | 可跑的测试工程源（`agent-auto-test/assets/scaffold/` 由它同步） | 被 `aat init` 拷进项目 |

## 安装

> **不发布到 npm**：这个仓库是私有的，安装只走「clone 后用脚本」或「用包内命令」。
> `package.json` 里 `private: true` + `prepublishOnly` 守卫，误跑 `npm publish` 会直接失败。

```bash
git clone <本仓库> && cd agent-auto-test
bash ./install.sh                 # CodeBuddy → ~/.codebuddy/skills/
bash ./install.sh --dsh           # DSH（DeepSeek Harness）→ ~/.dsh/skills/
bash ./install.sh --skills-dir <目录>   # 任意客户端
```

装完之后也可以用包内命令重新装/升级（不用记路径）：

```bash
node agent-auto-test/bin/aat.mjs install --dsh        # 装进 DSH
node agent-auto-test/bin/aat.mjs install --codebuddy  # 装进 CodeBuddy
node agent-auto-test/bin/aat.mjs install --to <目录>  # 任意 skills 目录
node agent-auto-test/bin/aat.mjs install --dsh --force  # 覆盖旧版
```

```powershell
# Windows（公司机器）
powershell -ExecutionPolicy Bypass -File .\install.ps1
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Dsh    # 装到 DSH
```

装到用户级 skill 目录（所有项目可用）。加 `--project <目录>` 装到项目级 `<目录>/.codebuddy/skills/`。
装完重开会话，客户端才会重新扫描 skill 目录。

手工装也可以，直接把 `agent-auto-test/` 整个拷过去：

```bash
cp -R agent-auto-test ~/.codebuddy/skills/
```

装完自检：

```bash
node tools/verify-skill.mjs   # skill 自身（frontmatter/引用/脚手架）
npm run check                 # 全量：单测 + skill 自检 + 文档自检 + 脚手架一致性
```

## 在 CodeBuddy 里怎么用

直接说需求，触发词写在 frontmatter 的 description 里：

> 用 agent-auto-test 给采购订单列表页写一套 E2E，先跑冒烟

它会先跑 `doctor` 确认环境，然后按「定范围 → 探查 → 清单 → 生成 → 执行 → 归因 → 交付」推进，每个判断都落 `aat decide`。遇到环境缺件或需要人工登录，它会停下列给你，不会自己想办法。

## 现状

| 部分 | 状态 |
|---|---|
| `scaffold/` 测试工程 | **已跑通**：7/7 绿（登录态复用、搜索、分页、空态、必填校验、新建回显） |
| `agent-auto-test/references/` 知识层 | 完成：用例清单、编码规约、失败归因、抖动隔离、公司环境、排障 |
| `references/vendor/playwright-cli/` | 完成：微软官方原文 + NOTICE（Apache-2.0） |
| `docs/00–09` | 完成（输入源见 `07`，实现架构见 `08`，使用说明见 `09`） |
| `agent-auto-test/references/inputs.md` | 完成：用例池/手册怎么用、硬规则、常见坑 |
| `aat ingest` | **已转正**（R1）：零依赖解析器 + 23 项单测，是正式交付物 |
| `aat` 命令 | **已实现**：12 个契约命令 + 3 个辅助（`install` / `replay` / `version`） |
| `schemas/*.json` | **已实现**：6 份格式合同 + 零依赖校验器 |
| 契约测试 / 换栈演练 / 日志运维 | **未实现**（v0.2，见 `docs/06-ROADMAP.md` M4） |

命令全部就绪；`SKILL.md` 末尾仍保留一张「手工兜底」映射表，只用于命令缺失或环境装不上时的降级，且必须声明"这不是命令产物"。

## 命令长什么样（M0 后）

```bash
aat ingest --source <svn目录> --probe   # 导入 SVN 里的 Excel 用例 + Word 手册（先探测）
aat doctor --json                       # 环境自检，退出码 3 = 硬停
aat recon --url <url> --json            # 产出 .aat/facts/<page>.json
aat plan lint && aat plan lock          # 清单校验 + 冻结
aat gen && aat verify                   # 渲染用例 + 规范检查
aat run --smoke --json                  # 执行
aat triage --json                       # 归因初判（A/B/C）
aat report --check --json               # 交付闸门
aat log show <run-id>                   # 审计回放
```

退出码：`0` 成功 / `1` 内容不达标 / `2` 用法错误 / `3` 环境不满足 / `4` 需人工介入。

## 目录

```
agent-auto-test/
├── agent-auto-test/                    ← 装到 ~/.codebuddy/skills/
│   ├── SKILL.md                      薄壳：只讲"什么时候调哪个命令"
│   ├── references/                   知识层（判断依据，不参与执行）
│   │   ├── test-design-checklist.md   七类必查 / 表单 6 条 / 冒烟 ≤8 / 伪覆盖
│   │   ├── playwright-conventions.md  locator 优先级 / 等待禁令 / 断言表 / POM 取舍
│   │   ├── failure-triage.md          三步定性：用例错 / 产品坏 / 环境抖
│   │   ├── flaky-and-quarantine.md    五个真凶 / 隔离政策 / 重试政策
│   │   ├── company-env.md             便携包 / chrome channel / 不开 video / npm 不通
│   │   ├── troubleshooting.md         登录态 / iframe / 下载 / 拦截 / 超时
│   │   ├── inputs.md                  已有用例表/手册怎么导入与使用
│   │   └── vendor/playwright-cli/     微软官方原文
│   └── assets/scaffold/              被 aat init 拷进项目的工程模板
├── docs/                             设计文档 00–09
├── scaffold/                         可跑工程源（含本地演示页 fixtures/app）
├── tools/                            零依赖检查脚本
│   ├── verify-skill.mjs              skill 自检（frontmatter/引用/脚手架完整性）
│   ├── check-docs.mjs                文档自检（编号/链接/过时说法/口径一致）
│   ├── check-scaffold-sync.mjs       两份脚手架一致性
│   ├── check-labels.mjs              标签与 .github/labels.yml 比对
│   └── build-doc.mjs                 生成单文件 HTML（构建产物，不入库）
├── .github/                          CI（离线检查）+ 标签源清单 + issue 模板
├── install.sh   install.ps1          安装脚本
└── README.md
```

## 四个设计取舍

**决策落盘，而不是留在对话里。** 对话是最不可审计的存储。落成 `.aat/decisions/*.json`（带 `rationale` + `inputsHash` + 证据引用）之后，"这条用例谁决定加的、为什么跳过、当时看的是哪份截图"才有答案。`aat decide` 是模型唯一的写入口，`rationale` 太短会被拒。

**locator 不给出自图形界面的自由度。** 只能引用 `recon` 产出的 `anchor.id`，表达式由 `generate-locator` 生成。这是唯一能从结构上杜绝"猜选择器"的办法——靠提示词禁止，弱模型照样会猜。

**命令幂等 + 退出码语义。** 弱模型的补救动作是"再跑一遍"，幂等是最后一道防线；退出码 3/4 是硬停，防止它在环境缺件时开始发明绕过方案。

**四条缝隙留给换栈。** 浏览器驱动 / 测试执行 / 报告渲染 / 输入解析各是一个 adapter，`core` 不认识 Playwright。换 pytest 或 Cypress 只加 adapter + 改配置一行，`docs/05-ADAPTERS.md` 有步骤和契约测试。

## 已知限制

- CLI 尚未实现，当前只有"薄壳 + 手工兜底"。
- 只覆盖 Web UI（Playwright），接口测试、移动端不在范围内。
- `references/playwright-conventions.md` 绑定 Playwright 语义；换栈时 `templates/` 与这份规约需要分叉。
- 日志默认**不脱敏**（测试环境，DECISION-003）；`--redact` 可选，接入非测试环境前必须打开。
