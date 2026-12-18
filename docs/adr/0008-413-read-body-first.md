# ADR-0008：超限 413 之前先把 body 读完

- 状态：已采纳
- 日期：2026-12-18

## 背景

`OtlpHttpServer` 用 `http.server` 读 `Content-Length` 指定的 body。早期实现是：
先看 `Content-Length > MAX_BODY` → 立刻回 413 → `return`。
在 Windows 上，客户端还在往 socket 写 body，服务端已经 `Connection: close` +
`send_response(413)`，结果客户端报 **`ConnectionResetError: [WinError 10053]`**。

## 决策

`_read_body()` 无论是否超限，先把 body 读到一个上限（哪怕超过 `MAX_BODY`）再判定；
超限时返回 413 且回复里带 `Connection: close`。响应发完再关。

## 后果

- 好：Windows / Linux 下客户端行为一致，不会出现「收到 413 但连接被重置」；
- 坏：上限内多读了几 MB 内存（`MAX_BODY` 默认 8MB，可接受）；
- 这条同时关系到 `configs/edge-collector.json`（1MB）和 `self-hosted-otlp.json`（32MB）的选择。
