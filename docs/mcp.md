# MCP：SEP-414 透传与 stdio 观察桥

MCP 2026-07-28 规范引入了 **SEP-414**：把 `traceparent` / `tracestate` / `baggage`
放在 JSON-RPC 的 `params._meta` 里，**键名不带 DNS 前缀**（不是
`io.modelcontextprotocol/traceparent`，就是 `traceparent`）。

## 透传（`mcp/propagate.py`）

```python
from agentlens.contract import TraceContext
from agentlens.mcp.propagate import inject, extract, strip, has_trace

msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
       "params": {"name": "search_docs", "arguments": {"q": "otel"}}}
msg = inject(msg, TraceContext("4bf92f3577b34da6a3ce929d0e0e4736", "00f067aa0ba902b7", 1))
# msg["params"]["_meta"] == {"traceparent": "00-4bf92f...-00f067aa0ba902b7-01"}
ctx = extract(msg)            # 取回 TraceContext，取不到返回 None
clean = strip(msg)            # 去掉这些键（对外暴露时用）
```

约定：

- **注入只写 `params._meta`**。绝不把 traceparent 塞到顶层 JSON-RPC 字段（那会破坏协议）。
- `extract` 对缺失/畸形一律返回 `None`，**不抛异常**（桥不能因为上游给错就断）。
- `sanitize_for_export` 会把上下文键剥掉，用于「把消息转给第三方」的场景。

## stdio 桥（`mcp/bridge.py`）

Claude Desktop / IDE 只会说 stdio 的 MCP。想看它们的 trace，在中间放一个桥：

```
stdin(父) -> 桥 -> 子进程(MCP server) -> 桥 -> stdout(父)
```

桥不改消息语义（**原样转发、保留 `_meta`**），只旁路观察：

- `tools/call` → 产出一条 CLIENT span，`gen_ai.operation.name = execute_tool`、
  `gen_ai.tool.name = <target>`；
- 响应回来时结束 span，错误码映射成低基数 `error.type`
  （`-32601` → `method_not_found`，`-32001` → `unknown_tool`，`-32603` → `internal_error`）；
- 结果里的 `isError: true` → `tool_error`；
- 请求 id 一律 `str()` 后做字典键（数字/字符串混用会查不到——踩过）。

三条铁律（写在文件头注释里）：

1. **stdout 只有协议帧**。日志一律走 stderr，否则客户端会被非 JSON 行噎死。
2. **桥不吞行**：上下行原样透传，哪怕解析失败。
3. 请求 id → 发起时间的表用来算 `tools/call` 的往返延迟。

## 服务端那一侧（`mcp/observe.py`）

`McpOtelRecorder` 给服务端自己用：`begin_request` 从 `_meta` 取出「调用方上下文」作为父 span，
`tool_call` / `outbound_message` 产出子 span，`drain()` 取出累积的 span。
这样 CLIENT 侧（桥）与 SERVER 侧（recorder）能拼成一棵完整的树。

## 一个自检

```bash
python examples/14_mcp_bridge_selftest.py
```

它会起一个假 MCP 服务（三行 JSON-RPC 的循环），经桥转发 3 个请求，
期望看到至少一条 span。
