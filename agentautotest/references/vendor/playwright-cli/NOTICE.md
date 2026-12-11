# 第三方素材声明

本 skill 的 `references/vendor/playwright-cli/` 目录收录了微软官方 playwright-cli skill 的原始文件：

- 来源：<https://github.com/microsoft/playwright-cli> → `skills/playwright-cli/`
- 收录提交：`9baf0b19667cb368f5703707711b4c73a9203b85`（2026-12-10）
- 授权：Apache License 2.0，全文见同目录 `LICENSE`
- 改动：无。文件内容、文件名、目录结构均保持原样（仅此说明文件为新增）。

收录范围：

```
SKILL.md
references/element-attributes.md
references/playwright-tests.md
references/pr-attachments.md
references/request-mocking.md
references/running-code.md
references/session-management.md
references/storage-state.md
references/test-generation.md
references/tracing.md
references/video-recording.md
```

其中 `pr-attachments.md` 和 `video-recording.md` 与端到端测试关系不大，保留只为"原样收录、便于日后随官方升级整体替换"。

## 升级方式

```bash
BASE=https://raw.githubusercontent.com/microsoft/playwright-cli/main
curl -sL -o SKILL.md "$BASE/skills/playwright-cli/SKILL.md"
for f in element-attributes playwright-tests pr-attachments request-mocking \
         running-code session-management storage-state test-generation \
         tracing video-recording; do
  curl -sL -o "references/$f.md" "$BASE/skills/playwright-cli/references/$f.md"
done
curl -sL -o LICENSE "$BASE/LICENSE"
```

升级后把上面的「收录提交」改成新的 commit sha。
