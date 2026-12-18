#!/usr/bin/env python3
"""体检：一键确认安装是否健康（给部署后用，不依赖测试框架）。

检查：包可导入、contract 能解析 traceparent、collector 能解码 demo、
store 可写可读、analytics 能出成本、doctor 项数达标。
可选 --serve 起一个临时 HTTP 服务自检后自动关闭（默认不做，避免占端口）。
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _probe_contract() -> str:
    from agentlens.contract import format_traceparent, parse_traceparent

    tid, sid, flags = parse_traceparent(
        "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01")
    assert tid == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert sid == "00f067aa0ba902b7"
    assert flags & 0x01
    assert format_traceparent(tid, sid, flags).startswith("00-4bf92f3577b34da6a3ce929d0e0e4736-")
    return "traceparent 解析/格式化 OK"


def _probe_collector() -> str:
    from agentlens.collector.otlp import decode_payload, encode_payload
    from agentlens.demo import demo_spans

    spans = demo_spans()
    decoded = decode_payload(encode_payload(spans))
    assert len(decoded) == len(spans), "decode 数量不一致"
    return "OTLP 编解码往返 OK（%d 条 span）" % len(decoded)


def _probe_store() -> str:
    from agentlens.store.repo import SpanStore
    from agentlens.demo import demo_spans

    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        store = SpanStore(path)
        store.insert_spans(demo_spans())
        count = store.span_count()
        assert count == len(demo_spans()), "span 计数不一致"
        store.close()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return "SQLite 存取 OK（%d 条）" % count


def _probe_analytics() -> str:
    from agentlens.analytics.cost import trace_cost
    from agentlens.contract.model import make_trace
    from agentlens.demo import demo_spans

    trace = make_trace("0" * 32, demo_spans())
    cost = trace_cost(trace)
    assert cost["total"] > 0, "demo 的成本应大于 0"
    return "成本归因 OK（$%.6f）" % cost["total"]


def _probe_doctor() -> str:
    from agentlens.evals.registry import load_all, run_doctor

    load_all()
    results = run_doctor()
    total = len(results)
    passed = sum(1 for r in results if r.get("ok"))
    if passed < total:
        bad = [r.get("name") for r in results if not r.get("ok")][:5]
        raise AssertionError("doctor 有 %d/%d 未通过: %s" % (total - passed, total, bad))
    return "doctor OK（%d/%d）" % (passed, total)


PROBES = [
    ("contract", _probe_contract),
    ("collector", _probe_collector),
    ("store", _probe_store),
    ("analytics", _probe_analytics),
    ("doctor", _probe_doctor),
]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="agentlens healthcheck")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)
    results = []
    failed = 0
    for name, fn in PROBES:
        try:
            msg = fn()
            results.append((name, "ok", msg))
        except Exception as exc:  # noqa: BLE001 - 体检要报告所有失败
            failed += 1
            results.append((name, "fail", str(exc)))
    if args.json:
        import json

        print(json.dumps([{"name": n, "status": s, "detail": d} for n, s, d in results],
                         ensure_ascii=False))
    else:
        for name, status, detail in results:
            print("[%s] %-10s %s" % ("PASS" if status == "ok" else "FAIL", name, detail))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
