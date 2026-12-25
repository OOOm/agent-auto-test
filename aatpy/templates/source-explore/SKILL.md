---
name: agent-auto-test-source-explore
description: agent-auto-test 的可选辅助技能。仅在用户同意「源码辅助探索」并给出前端仓库路径后读取；只读扫描 Vue / AngularJS 的路由、模板、条件和接口，产出候选清单给 recon 用，不替代真机 recon。
---

# 源码辅助探索（辅助 skill）

## 什么时候读这个文件

主 skill 在开工前问了「**这次要不要启用源码辅助探索？**」并且用户回答**要**之后，才读本文件。
如果用户说不要、或没有前端源码：直接回主流程，不要提、不要读仓库。

本 skill 是**只读分析**：不修改源码、不 checkout/pull、不安装依赖、不执行项目代码、不读 `.env` / 凭据文件。
如果给的是仓库 URL 而不是本地路径：请用户先提供本地检出路径（你不联网 clone）。

## 1. 先确认（必须问）

用户回答「要」后，再问：

1. **前端源码在哪个本地绝对路径？**
2. 部署环境对应哪个**分支 / commit**？（不知道就写“不知道”，不能假装一致）

记下（写进 `.aat/source-hints.md` 的头部）：

- `sourcePath`（本地绝对路径）
- `branch`、`commit`（能读 git 就 `git -C <path> rev-parse HEAD` / `--abbrev-ref HEAD`；读不到就如实写）
- 扫描时间

**只在主项目里写 `.aat/source-hints.md`，不要往源码仓库写任何东西。**

## 2. 只读扫描什么

先读少数关键文件，不要一次读完整仓库：

### Vue（2 / 3）

- 路由：`src/router/**`、`routes`、`createRouter`、`createWebHistory` / `createWebHashHistory`、`path` / `children` / `meta` / `requiresAuth`
- 模板（`.vue` 的 `<template>`）：
  - 稳定定位：`data-testid`、`id`、`name`、`placeholder`、`aria-label`
  - 行为：`v-model`、`@click`、`@submit`、`v-model:...`
  - 条件：`v-if` / `v-show`、`:disabled` / `:loading`、`v-for` / `:key`
  - 组件：`<el-dialog>`、`<a-modal>`、`teleport` 等
- 其它：`beforeEach` / 路由守卫、store / `localStorage` 键、`src/api/**` 的接口地址
- `@vue/compiler-sfc` 可解析模板；拿不到依赖时可 grep，但要把“可能漏”写清楚

### AngularJS（1.x）

- 路由：`$stateProvider.state(`、`$routeProvider.when(` / `otherwise`、`url:`
- 模板（`.html` / 指令模板）：
  - `ng-model`、`ng-click`、`ng-submit`、`ng-change`
  - `ng-if` / `ng-show` / `ng-disabled`、`ng-repeat`
  - `ui-sref`、`data-testid`、`id`、`name`、`placeholder`
- 路由守卫：`$stateChangeStart`、`resolve`、权限拦截；`localStorage` / sessionStorage 键
- 接口：`$http` / `$resource` 调用（给 `waitForResponse` 的候选）

### 共同规则

- 优先 `data-testid` / `id` / `name` / `placeholder` / `ng-model` / `v-model`；
  **别把 `data-v-*`、`ng-scope`、`ng-pristine`、`ng-valid` 等生成/状态类当 locator。**
- 看到 `v-if` / `ng-if`：DOM 可能根本不存在；看到 `v-show` / `ng-show`：可能只隐藏。
- 看到 `:disabled` / `ng-disabled`：同文案按钮可能不可点；先记录条件，不要默认可点。
- 源码里的 `t('...')` / i18n key / 后端下发文案：只能当候选，最终以页面为准。
- 权限菜单 / `addRoute` 动态路由 / 按环境切换的接口：源码可能不全，标“不确定”。

## 3. 产出：`.aat/source-hints.md`

用编辑器工具写（**不要写一次性 Python/JS 脚本生成它**）。要短、可查、不复制敏感内容：

```markdown
# 源码辅助探索候选（非事实）
- sourcePath: <本地路径>
- branch: <...> · commit: <...> · scannedAt: <ISO8601>
- 限制：源码候选，须经 recon/runtime 验证；不含凭据

| page | route | source | candidates | condition | api |
|---|---|---|---|---|---|
| 发票查询 | #/invoice | router/invoice.ts | 输入 invoiceNo (name) · 查询按钮 [data-testid=search] | 无 | POST /api/invoice/query |
```

每条候选标 `high|medium|low` 置信度；不确定的写“不确定”，不要编。

## 4. 怎么用它加速（必须按此顺序）

1. 用路由候选生成/补充 `pages.json`；URL 仍要按真实 `baseUrl` 和部署路由模式（hash / history）拼。
2. 用候选词缩小 `aatpy recon --only-text "..."`；用稳定属性给 `do --selector` 做探索。
3. **源码只是候选，不是断言**：
   - 正式 plan 的 anchor 只能来自 `recon` facts；
   - 源码里有、recon 里没有的（尤其 `div/span @click`）不要硬写 anchor；用 `do --selector` 验证，不行就记录缺口并问用户（可能需要 ARIA preset / 后续需求）。
4. recon 后对比：源码说页面有、运行时没有/不可见的，写入 `source-hints.md` 的 **drift** 一节（文件名/属性/原因）。
5. 不要把源码事实直接变 `text`/`contains` 断言；**期望值来自用户/用例，源码只提供定位线索**。
6. 不在 plan/config 里新增字段；不改 aatpy 的命令/词表；缺的能力如实反馈。

## 5. 记录与收尾

- 完成后在 `.aat/source-hints.md` 记：用过哪些页，哪些候选被 recon 证实/推翻，哪些没扫（权限、动态路由、i18n）。
- 不把源码内容、内部 URL、账号凭据写入报告或最终回复；只给摘要。
- 用户中途说不要源码辅助了：停止使用，不删已生成文件，后续按主流程。
