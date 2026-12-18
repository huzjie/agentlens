"""内置看板：零依赖的只读 HTTP 服务（ThreadingHTTPServer）。

页面全部由 Python 拼字符串（`html.escape` 一切用户数据 —— 这是 XSS 的唯一防线）。
不引前端框架：**打开就是 HTML，不需要 npm**。
端点：
  /                     最近 trace 列表
  /trace/<trace_id>     单条 trace 的瀑布图 + 归因 + 报告卡
  /api/traces           列表 JSON
  /api/trace/<id>       trace JSON
  /api/summary          汇总 JSON
  /health               健康检查

路由用 `_split()` 手写，路径参数**必须**做 `^[0-9a-f]{32}$` 校验 ——
否则任何字符串都能拼进 SQL / 页面。
"""
from __future__ import annotations

import html
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote

from ..analytics.attribution import attribute
from ..analytics.cost import trace_cost
from ..analytics.latency import summarize_latency
from ..analytics.anomalies import retry_storms, tool_error_clusters, no_progress_loop
from ..analytics.report import generate_report_card
from ..contract.model import Trace
from ..semconv.conformance import grade_spans, summarize
from ..semconv.attributes import A
from ..store.repo import SpanStore, list_trace_ids

_TRACE_ID = re.compile(r"^[0-9a-f]{32}$")

_CSS = """
:root{--bg:#fafafa;--ink:#111;--muted:#666;--line:#e5e5e5;--accent:#c8102e;
      --ok:#1a7f37;--warn:#b45309;--err:#b91c1c;--bar:#3b82f6}
*{box-sizing:border-box}
body{margin:0;font:14px/1.55 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
     background:var(--bg);color:var(--ink)}
header{background:#111;color:#fff;padding:14px 24px}
header h1{margin:0;font-size:18px;letter-spacing:.5px}
header a{color:#fff;text-decoration:none}
main{max-width:1180px;margin:0 auto;padding:20px 24px 60px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line)}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);
      vertical-align:top;font-size:13px}
th{background:#f3f4f6;font-weight:600}
a{color:var(--accent)}
.badge{display:inline-block;padding:1px 6px;border-radius:3px;font-size:12px;color:#fff}
.b-err{background:var(--err)} .b-ok{background:var(--ok)} .b-warn{background:var(--warn)}
.muted{color:var(--muted)} .mono{font-family:Consolas,Menlo,monospace;font-size:12px}
.row{display:flex;gap:16px;flex-wrap:wrap}
.card{background:#fff;border:1px solid var(--line);padding:12px 14px;flex:1 1 200px}
.card .k{font-size:12px;color:var(--muted)} .card .v{font-size:22px;font-weight:600}
.tree{background:#fff;border:1px solid var(--line);padding:10px 12px;overflow-x:auto}
.tree .line{white-space:pre;font-family:Consolas,Menlo,monospace;font-size:12px}
.tree .barwrap{display:inline-block;vertical-align:middle;width:260px;
               height:10px;background:#f0f0f0;position:relative;margin:0 8px}
.tree .bar{position:absolute;top:0;height:10px;background:var(--bar)}
.tree .bar.e{background:var(--err)}
pre.card{white-space:pre-wrap;word-break:break-word;font-family:Consolas,Menlo,monospace;
         font-size:12px}
h2{font-size:15px;margin:22px 0 8px}
"""


# ---------------------------------------------------------------------- 渲染

def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _fmt_ms(ms: float) -> str:
    if ms >= 1000:
        return "%.2f s" % (ms / 1000.0)
    return "%.1f ms" % ms


def _trace_rows(store: SpanStore, limit: int = 200) -> List[Dict[str, Any]]:
    return store.list_traces(limit=limit)


def render_index(store: SpanStore) -> str:
    rows = _trace_rows(store)
    total_spans = store.span_count()
    body: List[str] = []
    body.append("<h2>最近 trace</h2>")
    if not rows:
        body.append('<p class="muted">库里还没有 trace。先跑 `python -m agentlens '
                    'ingest examples/…json` 或 `python -m agentlens demo --view`。</p>')
    else:
        body.append("<table><tr><th>trace</th><th>开始时间</th><th>时长</th>"
                    "<th>span</th><th>错误</th><th>服务</th></tr>")
        for row in rows:
            tid = row["trace_id"]
            started = _iso_ns(row["start_ns"])
            dur = (row["end_ns"] - row["start_ns"]) / 1e6
            err = int(row.get("error_spans") or 0)
            err_html = ('<span class="badge b-err">%d</span>' % err) if err else \
                '<span class="badge b-ok">0</span>'
            body.append(
                '<tr><td><a class="mono" href="/trace/%s">%s</a></td>'
                '<td>%s</td><td>%s</td><td>%d</td><td>%s</td><td>%s</td></tr>' % (
                    _esc(tid), _esc(tid[:12] + "…"), _esc(started), _esc(_fmt_ms(dur)),
                    int(row["span_count"]), err_html, _esc(row.get("service") or "-")))
        body.append("</table>")
    body.append('<div class="row">')
    body.append('<div class="card"><div class="k">trace 数</div><div class="v">%d</div></div>'
                % len(rows))
    body.append('<div class="card"><div class="k">span 数</div><div class="v">%d</div></div>'
                % total_spans)
    body.append("</div>")
    return _page("trace 列表", "\n".join(body))


def render_trace(store: SpanStore, trace_id: str) -> Optional[str]:
    trace = store.get_trace(trace_id)
    if trace is None:
        return None
    cost = trace_cost(trace)
    attr = attribute(trace)
    grade = grade_spans(trace.spans)
    storms = retry_storms(trace)
    loop = no_progress_loop(trace)
    tools = tool_error_clusters(trace.spans)
    lat = summarize_latency([s.duration_ms for s in trace.spans])

    body: List[str] = []
    body.append('<p><a href="/">← 返回列表</a></p>')
    body.append('<h2 class="mono">%s</h2>' % _esc(trace_id))
    body.append('<div class="row">')
    for label, value in (
        ("总时长", _fmt_ms(trace.duration_ms)),
        ("span 数", str(len(trace.spans))),
        ("成本", "$%.4f" % cost["total"]),
        ("符合性", "%s · %.1f" % (grade["grade"], grade["average"])),
        ("p95 延迟", _fmt_ms(lat["p95"])),
    ):
        body.append('<div class="card"><div class="k">%s</div><div class="v">%s</div></div>'
                    % (_esc(label), _esc(value)))
    body.append("</div>")

    body.append("<h2>瀑布图</h2>")
    body.append('<div class="tree">%s</div>' % _waterfall_html(trace))

    body.append("<h2>瓶颈归因</h2><p>%s</p>" % _esc(attr["headline"]))
    body.append("<table><tr><th>span</th><th>操作</th><th>self</th>"
                "<th>总时长</th><th>占比</th></tr>")
    for row in attr["bottlenecks"]:
        body.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%.1f%%</td></tr>" % (
            _esc(row["name"]), _esc(row["operation"]), _esc(_fmt_ms(row["self_ms"])),
            _esc(_fmt_ms(row["total_ms"])), row["share"] * 100))
    body.append("</table>")

    problems: List[str] = []
    for storm in storms:
        problems.append("重试风暴：%s ×%d" % (storm["key"], storm["count"]))
    if loop["suspected"]:
        problems.append("疑似无进展循环：最长重复 %d 次" % loop["longest_repeat"])
    for tool in tools:
        if tool["failures"]:
            problems.append("工具 %s 失败 %d/%d" % (tool["tool"], tool["failures"],
                                                tool["calls"]))
    body.append("<h2>异常</h2>")
    if problems:
        body.append("<ul>%s</ul>" % "".join("<li>%s</li>" % _esc(p) for p in problems))
    else:
        body.append('<p class="muted">未发现异常</p>')

    body.append("<h2>报告卡（Markdown）</h2>")
    card = generate_report_card(trace, grade=grade)
    body.append('<pre class="card">%s</pre>' % _esc(card))
    return _page("trace %s" % trace_id[:12], "\n".join(body))


def _waterfall_html(trace: Trace) -> str:
    index = {s.span_id: s for s in trace.spans}
    start = trace.start_ns or 1
    total = max(1, trace.end_ns - trace.start_ns)
    lines: List[str] = []

    def walk(span, depth: int) -> None:
        left = max(0.0, (span.start_ns - start) / total * 100.0)
        width = max(0.4, span.duration_ns / total * 100.0)
        label = "%s%s  %s  [%s]" % ("  " * depth, span.name or "(unnamed)",
                                    _fmt_ms(span.duration_ms),
                                    span.operation or "-")
        cls = "bar e" if span.failed else "bar"
        lines.append(
            '<div class="line">%s<span class="barwrap">'
            '<span class="%s" style="left:%.2f%%;width:%.2f%%"></span></span></div>'
            % (_esc(label), cls, left, width))
        for kid in sorted(trace.children.get(span.span_id, []),
                          key=lambda i: index[i].start_ns if i in index else 0):
            if kid in index:
                walk(index[kid], depth + 1)

    for root in sorted(trace.roots, key=lambda s: s.start_ns):
        walk(root, 0)
    if not lines:
        return '<div class="line muted">(空 trace 或无根 span)</div>'
    return "".join(lines)


def _page(title: str, body: str) -> str:
    return ("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>agentlens · %s</title><style>%s</style></head><body>"
            "<header><h1><a href=\"/\">agentlens</a>"
            "<span style=\"font-size:12px;opacity:.7;margin-left:10px\">"
            "GenAI 语义约定 · 采集 · 成本 · 归因</span></h1></header>"
            "<main>%s</main></body></html>") % (_esc(title), _CSS, body)


def _iso_ns(ns: int) -> str:
    from datetime import datetime, timezone

    if not ns:
        return "-"
    return datetime.fromtimestamp(ns / 1e9, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC")


# ---------------------------------------------------------------------- 服务

def summary_payload(store: SpanStore) -> Dict[str, Any]:
    spans = store.all_spans()
    return {
        "traces": store.trace_count(),
        "spans": store.span_count(),
        "latency_ms": summarize_latency([s.duration_ms for s in spans]),
        "errors": sum(1 for s in spans if s.failed),
        "operations": sorted({s.operation for s in spans if s.operation}),
        "services": sorted({s.service for s in spans if s.service}),
    }


class ViewerServer:
    """看板服务。`handler` 是内部类，路由集中在这一个方法里。"""

    def __init__(self, store: SpanStore, host: str = "127.0.0.1",
                 port: int = 8787) -> None:
        self.store = store
        self.host = host
        self.port = port
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> "ViewerServer":
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args) -> None:   # 静默
                pass

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def _json(self, obj: Any, code: int = 200) -> None:
                self._send(code, json.dumps(obj, ensure_ascii=False, default=str)
                           .encode("utf-8"), "application/json; charset=utf-8")

            def _html(self, text: str, code: int = 200) -> None:
                self._send(code, text.encode("utf-8"), "text/html; charset=utf-8")

            def do_GET(self) -> None:      # noqa: N802
                path = unquote(self.path.split("?", 1)[0]).rstrip("/") or "/"
                try:
                    self._route(path)
                except Exception as exc:    # noqa: BLE001
                    self._json({"error": str(exc)}, 500)

            def _route(self, path: str) -> None:
                if path == "/":
                    self._html(render_index(owner.store))
                elif path == "/health":
                    self._json({"status": "ok", "spans": owner.store.span_count()})
                elif path == "/api/summary":
                    self._json(summary_payload(owner.store))
                elif path == "/api/traces":
                    self._json({"traces": owner.store.list_traces(limit=200)})
                elif path.startswith("/api/trace/"):
                    tid = path[len("/api/trace/"):]
                    if not _TRACE_ID.match(tid):
                        self._json({"error": "invalid trace id"}, 400)
                        return
                    trace = owner.store.get_trace(tid)
                    if trace is None:
                        self._json({"error": "not found"}, 404)
                        return
                    self._json({"trace_id": tid, "spans": [s.to_dict() for s in trace.spans],
                                "cost": trace_cost(trace),
                                "attribution": attribute(trace)})
                elif path.startswith("/trace/"):
                    tid = path[len("/trace/"):]
                    if not _TRACE_ID.match(tid):
                        self._html(_page("参数错误", "<p>trace id 格式非法</p>"), 400)
                        return
                    page = render_trace(owner.store, tid)
                    if page is None:
                        self._html(_page("未找到", "<p>trace 不存在</p>"), 404)
                    else:
                        self._html(page)
                else:
                    self._html(_page("404", "<p>404</p>"), 404)

        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        daemon=True, name="agentlens-viewer")
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    @property
    def url(self) -> str:
        return "http://%s:%d" % (self.host, self.port)
