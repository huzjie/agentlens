# ADR-0011：不信任入参里的 id 与 HTML

- 状态：已采纳
- 日期：2026-12-18

## 背景

看板的两个入口都能被外面「塞东西」：`/api/trace/<id>` 的路径段、
以及 span 属性里的任意字符串（`agent.name`、`tool.name` 可能来自用户输入）。

## 决策

- `_TRACE_ID = re.compile(r"^[0-9a-f]{32}$")`：不匹配一律 **400**，不去拼 SQL、也不拼 HTML；
- 所有拼进 HTML 的值过 `html.escape`（`_esc`）；
- 看板不提供写接口；写入口只有 OTLP 接收端（body 上限 + JSON 解析 + 字段归一化）。

## 后果

- 好：`<script>alert(1)</script>` 这种 id 直接 400（`examples/15` 里有断言）；
- 好：即使 span 属性里带 `<b>`，渲染出来也是文本；
- 坏：真正的 trace id 大小写混写会被拒——规范里 id 本来就是小写 hex。
