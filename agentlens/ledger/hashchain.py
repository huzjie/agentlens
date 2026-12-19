"""哈希链：每条账目记录带 `prev`（上一条的 digest），篡改任一条 → 整链断。

用法：
    genesis = GENESIS                       # "0" * 64
    record = build_record(seq, entries, prev=genesis)
    record["digest"] 就是本条记录的哈希；下一条的 prev 指向它。

为什么不用 HMAC：哈希链只解决「事后改不动」（篡改可检测），不解决
「谁能写」。需要后者请挂 `ledger sign` / 外部签名 —— 别把两件事混在
一个哈希函数里。

内容寻址：digest = sha256(canonical_json(record 去掉 digest 字段))，
所以「同内容 = 同哈希」，重算一次即可复验（不需要重放自然语言）。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, List, Optional, Tuple

GENESIS = "0" * 64
DIGEST_LEN = 64


def canonical_json(obj: Any) -> str:
    """确定性 JSON：排序键、无空格、不转义非 ASCII。

    与 agentlens.contract.canonical_json 同一口径（ledger 不能 import
    contract 之外的层，这里重复实现一份以保证零跨层依赖）。
    """
    return json.dumps(obj, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), default=str)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content_hash(obj: Any) -> str:
    """任意可 JSON 化对象的确定性哈希。"""
    return sha256_hex(canonical_json(obj))


def compute_record_digest(record_without_digest: Dict[str, Any]) -> str:
    """记录哈希：把 digest 字段排除后对 canonical JSON 取 sha256。"""
    payload = {k: v for k, v in record_without_digest.items() if k != "digest"}
    return content_hash(payload)


def build_record(seq: int, entries: Iterable[Dict[str, Any]],
                 prev: str = GENESIS, ts: str = "",
                 meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """组装一条账记录（尚未填 digest）。"""
    return {
        "seq": int(seq),
        "ts": str(ts),
        "prev": prev or GENESIS,
        "meta": dict(meta or {}),
        "entries": list(entries),
        "digest": "",
    }


def seal(record: Dict[str, Any]) -> Dict[str, Any]:
    """给记录填上 digest（原地改并返回）。"""
    record["digest"] = compute_record_digest(record)
    return record


def verify_record(record: Dict[str, Any]) -> Tuple[bool, str]:
    """单条记录自检：digest 与内容一致。"""
    declared = str(record.get("digest") or "")
    if len(declared) != DIGEST_LEN:
        return False, "digest 长度不是 64：%r" % declared[:16]
    actual = compute_record_digest(record)
    if actual != declared:
        return False, "内容被改过：声明 %s / 实际 %s" % (declared[:12], actual[:12])
    return True, "ok"


def verify_chain(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """整链校验。返回结构（不抛异常，调用方看 ok/errors）。"""
    errors: List[str] = []
    prev = GENESIS
    for index, record in enumerate(records):
        seq = record.get("seq")
        if seq != index:
            errors.append("第 %d 条 seq=%r，期望 %d（断号或被删行）" % (index, seq, index))
        if record.get("prev") != prev:
            errors.append("第 %d 条 prev 不指向上一条（链断）" % index)
        ok, msg = verify_record(record)
        if not ok:
            errors.append("第 %d 条：%s" % (index, msg))
        digest = str(record.get("digest") or "")
        if len(digest) != DIGEST_LEN:
            errors.append("第 %d 条 digest 非法" % index)
        prev = digest
    return {"ok": not errors, "count": len(records), "errors": errors,
            "head": prev}
