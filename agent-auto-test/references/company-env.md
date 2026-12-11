# 公司环境适配

目标：在**不能随便装东西、没有外网、Windows + CodeBuddy** 的机器上，这套东西仍然能跑起来。

## 一、playwright-cli 用免安装便携包

```
D:\tools\playwright-cli-portable\playwright-cli.cmd
```

- 内置 Node 运行时，浏览器直接调系统已装的 Chrome（没 Chrome 用 Edge），**不下载 chromium**
- 解压后用 `selftest.cmd` 自检；报 EPERM 或被杀软拦，就换到 `D:\tools\` 这类普通目录，别放 `C:\Program Files`
- 调用时写全路径，不要指望 PATH：

```bash
D:\tools\playwright-cli-portable\playwright-cli.cmd -s=aauto open https://uat.example.com --headed
```

在 `.aat/config.json` 里配一次，之后命令内部用它：

```json
{ "browser": { "channel": "chrome", "cli": "D:\\tools\\playwright-cli-portable\\playwright-cli.cmd" } }
```

## 二、跑测试用系统 Chrome，别装浏览器

`playwright.config.ts` 里：

```ts
use: { channel: process.env.E2E_CHANNEL || 'chrome' }
```

- `channel: 'chrome'` → 用系统 Chrome；`'msedge'` → 用 Edge。**都不需要 `npx playwright install`**
- 千万别写 `npx playwright install chrome`——那会去官网下载，公司网基本过不去，还会留下半个残缺的浏览器目录
- 报"Executable doesn't exist at .../ms-playwright/..." 就是漏了 `channel`，或者装了但没装成

## 三、不要开 video

`video: 'retain-on-failure'` 需要**额外下载 ffmpeg**，第一次跑就会：

```
Executable doesn't exist at .../ms-playwright/ffmpeg-1013/ffmpeg-mac
Video rendering requires ffmpeg binary.
```

公司机器上这几乎必然失败。证据用 `trace: 'retain-on-failure'` + `screenshot: 'only-on-failure'`，两者都是纯 JS/本地能力，不需要额外二进制。trace 里有网络、DOM 快照、控制台，够归因。

## 四、npm 装不上 `@playwright/test` 时的三条路

按优先级试，**不要自己乱装**（先问人要内网源）：

1. **内网 registry / 私有代理**
   ```bash
   npm config set registry http://内网源地址
   npm i -D @playwright/test
   ```
2. **从同事机器整体拷 `node_modules`**：`@playwright/test`、`playwright`、`playwright-core` 三个目录一起拷，版本要一致（看 `package-lock.json`）
3. **退化为纯 CLI 验证（不写 spec）**：用便携包手工驱动页面，逐步验证业务，出"人工执行记录 + 截图"。这时**明确说明"本轮没有自动化用例，只有执行记录"**，不许把它报告成"测试通过"。

第 3 条是降级，不是成功。交付时要写在"没测什么"里。

## 五、代理与证书

- 公司 HTTPS 中间人（自签根证书）会报 `UNABLE_TO_VERIFY_LEAF_SIGNATURE`：
  - 首选：把公司根证书装进系统信任区，然后设 `NODE_EXTRA_CA_CERTS=C:\certs\corp-root.crt`
  - 兜底：配置里 `ignoreHTTPSErrors: true`（scaffold 已开），但这会掩盖真实的证书问题，仅限内网 UAT
- 需要走代理时：`HTTP_PROXY` / `HTTPS_PROXY` 环境变量，Playwright 会读；npm 另设 `npm config set proxy`
- 连不上内网地址（超时、`ERR_NAME_NOT_RESOLVED`）：先确认这台机器是否要连 VPN，别在测试代码里加重试

## 六、Windows 上的具体坑

| 坑 | 表现 | 处理 |
|---|---|---|
| URL 里的 `&` | cmd 截断后续参数 | cmd 用 `^&`，PowerShell 用 `--%` |
| 控制台中文乱码 | 输出变成 `鍒濆` | `chcp 65001`，或设 `PYTHONIOENCODING`/`NODE_OPTIONS` 不必；Playwright 报告本身是 UTF-8 |
| 路径含空格/中文 | 命令解析失败 | 一律用引号，配置里用 `\\` 转义 |
| 长路径 | `ENAMETOOLONG` | 项目别放太深的目录，`D:\work\proj` 这种 |
| 杀软实时扫描 | 跑测试时随机卡住/文件被锁 | 把项目目录和便携包加进信任列表 |

## 七、数据安全（硬规则）

- **不测生产**。基地址只填 UAT/预发；要动生产数据必须单独拿书面授权，且只读。
- `.auth/`、`.env`、`.aat/` 全部进 `.gitignore`。`storageState` 等于一张可直接冒用的门票。
- 截图/快照默认只留失败用例的；整页截图可能带客户信息，交付时说明存放位置与保留期限。
- 日志内容见 `04-AUDIT-LOG.md`：默认原样记录（测试环境），`--redact` 可选。

## 八、CodeBuddy 上的两处配置

- **用户级**：`~/.codebuddy/skills/agent-auto-test/`（CodeBuddy）或 `~/.dsh/skills/agent-auto-test/`（DSH）—— 所有项目可用，适合固定一台办公机
- **项目级**：`<项目>/.codebuddy/skills/` 或 `<项目>/.dsh/skills/` —— 随仓库走，团队共享

命令里的 `<skill>` 指安装后的那个目录：

```bash
node "$HOME/.codebuddy/skills/agent-auto-test/bin/aat.mjs" doctor --json
```

```powershell
node "$HOME\.codebuddy\skills\agent-auto-test\bin\aat.mjs" doctor --json
```

命令行能力以 `doctor` 输出的 `implemented` 字段为准；没实现的子命令会明确拒绝，此时按 SKILL.md 的"手工兜底"走。
