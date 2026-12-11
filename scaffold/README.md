# 演示工程（被测站点 + 页面）

这个目录是**被测目标**，不是工具本身。它提供一套静态页面（登录页 / 表单 / 列表），
用来验证 `aatpy` 的 `recon → plan → gen → run → report` 整条链路。

## 起站点

```bash
python scaffold/serve.py            # → http://127.0.0.1:4173/index.html
```

只用标准库，不装任何依赖。

## 页面

| 文件 | 内容 |
|---|---|
| `fixtures/app/index.html` | 登录页（用户名 / 密码 / 登录按钮；错误提示） |
| `fixtures/app/list.html` | 任务列表（搜索、分页、空态、新建入口） |
| `fixtures/app/form.html` | 新建任务表单（必填校验） |
| `fixtures/app/app.js` | 演示逻辑（localStorage 会话与任务数据；**浏览器端代码，只能是 JS**） |

## 用它验证工具

```bash
python -m aatpy recon --url http://127.0.0.1:4173/index.html
# 写一个 plan.json 引用 .aat/facts/index-*.json 里的锚点
python -m aatpy plan lint && python -m aatpy plan lock
python -m aatpy gen && python -m aatpy run
python -m aatpy report --html --check
```

演示账号：`tester` / `Test@1234`。
