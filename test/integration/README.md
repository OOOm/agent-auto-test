# 集成测试（需要浏览器，默认不跑）

这里的用例会启动浏览器、起本地演示页，因此**不进 `npm test`**，也不进 CI 的离线 job。

```bash
AAT_E2E=1 node --test "test/integration/*.test.mjs"
```

什么时候往这里加：

- 需要真实 `@playwright/cli` 才能验证的（`recon` 的锚点抽取、completeness）
- 需要真实 `@playwright/test` 才能验证的（`run` 的结果归一化、指纹）
- 需要跨命令串起来的黄金路径（`doctor → recon → gen → run`）

不需要浏览器的一律放 `test/` 根目录，那是默认绿色基线。
