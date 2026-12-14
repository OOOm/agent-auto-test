# 09 · 使用说明

> 给**用它的人**：装它、跑通一条、看懂输出、知道卡住时怎么办。
> 设计取舍看 00–08；这份只讲怎么用。

## 它能做什么

给一个 Web 页面写端到端测试，跑一轮，出一份**带证据**的报告：

- 每一步一张截图，失败有截图 + trace
- 失败会先按规则给候选（A 产品缺陷 / B 测试或环境 / C 用例写错），再由**你**定性
- 报告必须写清「这一轮没测什么」，否则不给过

一句话：**它不猜选择器、不让"全绿"掩盖空白。**

## 装

### Windows（公司机，无外网）

拿 `agent-auto-test-python-3.12-win_amd64.zip`：

1. 解压到任意目录（后面叫 `<包>`）
2. 双击 `<包>\install.cmd`（建 `.venv` + 离线装依赖 + 自检）
3. 之后在**你的测试工程目录**里，用 `<包>\aatpy.cmd` 代替下面的 `python -m aatpy`

浏览器用**系统已装的 Chrome**，不下载、不联网。

### Mac / Linux / 有网的机器

```bash
pip install -r requirements.txt
python -m aatpy doctor
```

`doctor` 四项全绿才算装好：Python ≥3.10、playwright、系统 Chrome（或 Edge）、pytest。
缺什么它会直接告诉你改哪。

## 第一次：五分钟跑通一条

```bash
mkdir my-e2e && cd my-e2e
python -m aatpy init            # 写入 pytest.ini / conftest.py / support/ / plan 样例

# 1) 先探页面，拿到锚点（选择器由工具生成，不手写）
python -m aatpy recon --url https://你的站点/某页面

# 2) 看 .aat/facts/<页面>.json，锚点 id 形如 anchor-<页>-1
#    照着它写 plan.json（测什么、期望什么）—— 这一步是你做的判断
python -m aatpy plan lint       # 逐条挑毛病
python -m aatpy plan lock       # 冻结清单（之后改清单，gen 会拒绝）

# 3) 生成 + 自查
python -m aatpy gen
python -m aatpy verify

# 4) 跑
python -m aatpy run             # 只跑 P0：--smoke

# 5) 看结果
python -m aatpy report --html --check
```

产物：

```
test-report/report.html     ← 网页版：结果表 / 失败归因 / 没测什么 / 截图
test-report/evidence/       ← 截图与 trace，跟着报告走
.aat/runs/<run-id>/         ← 这一轮的原始结果、事件流、trace
```

`report --check` 退出码 1 = 不达交付标准（有失败没定性，或没写「没测什么」）。

## 红了怎么办

```bash
python -m aatpy triage                 # 规则给候选：A/B/C，附命中规则
# 看截图 / trace / 事件流，自己判断，然后落一条决策：
python -m aatpy decide --kind triage --file decision.json
python -m aatpy triage --apply         # 合并进本轮归因
python -m aatpy report --html --check  # 再出报告
```

`decision.json` 长这样（`rationale` 至少 20 字，`evidence` 必须是工程里真实存在的文件）：

```json
{
  "caseId": "CASE-02",
  "class": "A",
  "action": "保留红，提缺陷单",
  "rationale": "截图显示点击后仍停在登录页且没有提示，手工复现同样失败，属于产品缺陷。",
  "evidence": [".aat/runs/<run-id>/results.json"]
}
```

三类定性：**A** 产品缺陷（提缺陷单）· **B** 测试/环境问题（改用例或环境）· **C** 用例写错（改用例）。

## 命令速查

| 命令 | 用途 | 退出码 |
|---|---|---|
| `doctor` | 环境自检 | 3 = 缺件，硬停 |
| `init` | 初始化 Python 测试工程 | 1 = 目录已有工程 |
| `ingest --source <目录> --probe` | 解析 Excel/Word 用例与手册 | 1 = 一条都没解析出来 |
| `recon --url <url>` | 探页面 → `.aat/facts/<页>.json` | 3 = 浏览器起不来 |
| `plan lint` / `plan lock` | 清单校验 / 冻结 | 1 = 清单不达标 |
| `gen` / `verify` | 生成 pytest 用例 / 静态检查 | 1 = 未冻结、清单变过、生成物被手改 |
| `run [--smoke]` | 执行 | 1 = 有用例失败；3 = 环境 |
| `triage [--apply]` | 失败归因 | 1 = 仍有未定性 |
| `decide --kind <k> --file <json>` | 落一条决策（唯一写入口） | 2 = 理由太短/证据不存在 |
| `report [--html] [--check]` | 出报告 / 交付闸门 | 1 = 不达标准 |
| `replay [--list|--print]` | 回放某轮 trace | 1 = 没有 trace |
| `log list` / `log show <id>` / `log decisions` | 审计 | 1 = run-id 不存在 |
| `install --dsh` | 装到客户端 skills 目录 | 1 = 已存在且没 `--force` |

所有命令支持 `--json`（stdout 一行 JSON）和 `--cwd <目录>`。
退出码：`0` 成功 · `1` 内容不达标 · `2` 用法错误 · `3` 环境不满足 · `4` 需人工介入。

## 配置（`.aat/config.json`）

`init` 会写一份默认的；常用的两个键：

```json
{
  "baseUrl": "https://uat.example.com",
  "browser": { "channel": "chrome" },
  "runner": {
    "kind": "pytest",
    "testDir": "tests",
    "options": { "tracing": "retain-on-failure" }
  }
}
```

| 键 | 说明 |
|---|---|
| `baseUrl` | 用例里的 `/path` 相对它解析 |
| `browser.channel` | `chrome`（默认）或 `msedge`；用它启动**系统浏览器**，不下载 |
| `runner.options.tracing` | `on` / `retain-on-failure` / `off`；设了才有 trace 可回放 |

## 回放

```bash
python -m aatpy replay --list          # 这一轮哪些用例有 trace
python -m aatpy replay --case CASE-02  # 打开 Trace Viewer
python -m aatpy replay --print         # 只打印命令（无桌面环境用）
```

trace 里是每一步的 DOM 快照、网络、控制台；等价手工命令：

```bash
python -m playwright show-trace <trace.zip 路径>
```

要 trace 先在 `.aat/config.json` 里设 `runner.options.tracing`（默认不产生，避免磁盘爆）。

## 产物与版本库

| 路径 | 谁写 | 进版本库 |
|---|---|---|
| `plan.json` | 人写，`plan lock` 冻结 | **是**（"测什么"的唯一真相） |
| `tests/**`、`support/**` | `gen` | 是 |
| `.aat/**`（facts / decisions / runs / logs） | 命令 | 否 |
| `test-report/` | `report` | 通常否 |

`.aat/` 里有页面快照和 trace，**发给别人前过一眼**（默认不脱敏）。

## 常见问题

**`doctor` 说 browser 找不到**
装 Chrome（推荐）或 Edge；也可以把 `browser.channel` 改成 `msedge`。

**`recon` 起不来浏览器**
报错会带 `channel=xxx`。确认那个浏览器真装了、能在命令行启动。公司机若禁用浏览器自动化，这条走不通——先找 IT。

**`gen` 说"plan 在 lock 之后被改过"**
重新 `plan lock`。冻结是为了让"生成的用例"和"你确认的清单"对得上。

**`verify` 说生成物被手改**
`tests/` 下是生成物，别手改。要改用例就改 `plan.json` 再 `gen`；确要手改，先把它从生成物里删掉再 `gen` 一次。

**`run` 一条都没收集到**
检查 `tests/` 下文件名是不是 `test_*.py`（`gen` 生成的都符合）。

**`report --check` 被拦**
只拦两件事：有失败没定性（去 `triage` + `decide`），或 `notCovered` 为空（写清这轮没测什么）。这是故意的。

**`replay` 说没有 trace**
设 `runner.options.tracing`；默认只在失败时才有（`retain-on-failure`）。

## 已知限制（试用期间请注意）

- **只支持 Python 3.10+**，更低版本入口会直接拒绝（exit 3）
- **没在 Windows 上实测过**：离线包是按 Windows 打的，但真机验证还没做；有问题请附窗口截图
- **`recon` 不支持登录态**：需要登录才能看的页面，现在探不了（下个版本补）
- **`ingest` 到 `plan.json` 之间没有自动转换**：解析出的 `cases.json` 需要人/模型整理成清单
- 只覆盖 Web UI；接口测试、移动端、跨浏览器矩阵不在范围内

## 出问题时给我什么

三样东西，缺一样都很难查：

1. 命令 + 完整输出（`--json` 更好）
2. `.aat/logs/<run-id>.jsonl`（审计日志）
3. 失败的话：`.aat/runs/<run-id>/`（含截图、事件流、trace）

直接打包目录发我即可，里面没有业务密码（但**有页面快照**，敏感系统自行判断）。
