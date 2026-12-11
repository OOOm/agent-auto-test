# 更新记录

本项目按 [SemVer](https://semver.org/lang/zh-CN/) 打 tag：`0.x` 阶段 **次版本号**用于新能力，**修订号**用于修 bug。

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
