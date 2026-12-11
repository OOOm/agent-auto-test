# 导入既有资产（Excel 用例 / Word 手册）

什么时候读：用户说"用例在 SVN 上""照着操作手册写""已有一批测试用例"时。

## 三步

```bash
# 1) 确认目录（svn update 由人做，你不要碰凭据）
aat ingest --source <目录> --probe

# 2) 只看两件事，再决定要不要人补
#    a. 标题/步骤/预期 三列认到没有
#    b. 有哪些 sheet 被判成非用例表（说明页正常，业务页不正常）
aat ingest --source <目录>
```

3) 读 `.aat/sources/cases.json` 与 `manual.json` 进入阶段 2 设计清单。

## 产物速查

`cases.json` 每条：`id / title / module / precondition / steps[] / expected / priority / type / key / sourceSheet / rowId`。

`manual.json` 每份：
- `outline[]`：`{level, heading, path[]}` —— 菜单层级
- `sections[].steps[]`：`{marker, text, source}` —— `source` 为 `style` 表示编号来自样式，少数文档序号可能不归 1
- `tables[]`：`{section, header[], rows[][]}` —— 字段说明表、权限矩阵
- `quotedTexts[]`：`{text, sections[]}` —— **断言期望值首选来源**

## 用例池怎么用（阶段 2）

| 判断 | 处置 |
|---|---|
| 步骤可执行、期望可观测 | 收进 `plan.json`，locator 绑 `anchor.id` |
| 期望写成"功能正常""无异常" | 改造期望，或标 `notCovered` 写清原因 |
| 依赖人工（审批人手机确认、短信验证码） | 不自动化，进 `notCovered` |
| 步骤跨 5 个页面以上 | 拆成多条，一条一个断言主题 |
| 与另一条重复 | 留信息更全的那条，另一条在 `notCovered` 记"合并到 CASE-xx" |

保留 `key`（如 `订单列表#8`）到 `plan.json` 的 `source` 字段，交付时能说清"这条自动化自哪一行手工用例"。

## 手册怎么用

- **菜单路径** → `plan.precondition` / 第一段 `steps`
- **字段说明表** → 填什么、哪些必填 → 表单用例的输入与校验断言
- **权限矩阵表** → 直接生成权限用例（每行一个角色）
- **`quotedTexts`** → `assert.expected` 的字面值（页面文案就长这样，比模型编的准）
- **图片** → 只计数，人工对照；不 OCR

## 硬规则

1. **不许改 `cases.json` / `manual.json`**。它们带 sha256，改了就与输入不对应。要修正就改源文件，重跑 `ingest`。
2. **不许跳过 `--probe`**。列认错会让整张表错位，而错位后的用例"看起来"仍能跑。
3. **解析不出东西 ≠ 没有测试资产**（退出码 1 或大量 `header.unmatched`）。这时去找人要正确的目录或补同义词，不要自己写起用例来。
4. **`.xls` / `.doc` 直接失败**是设计如此，让人另存为 `.xlsx` / `.docx`。

## 常见坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 只识别出 1 个 sheet | 其余 sheet 表头行超过 12 行，或列名全不认识 | 人要一下表头长什么样，在 `.aat/config.json` 的 `sources.columns` 补同义词 |
| 某个模块列为空 | 纵向合并单元格 | 解析器会填充；若仍为空，说明合并区左上角本身为空，让人补源文件 |
| 步骤只有 1 条但很长 | 一条里写了 1) 2) 3) 但用的是全角/中文序号 | 让人改成换行，或接受"① ② ③"编号（解析器认） |
| 手册步骤序号连续不归 1 | Word 里同一列表重置了编号，解析器按出现顺序推 | 序号仅供参考，`text` 是准的 |
| 日期变成数字串 | 单元格是文本格式的序列号 | 正常现象，按文本原样引用，不要换算 |
