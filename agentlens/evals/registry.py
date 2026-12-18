"""评测组注册表。

一个「组」= 一类检查（例如 contract / store / semconv / collector / analytics）。
每个检查函数返回 `(ok: bool, detail: str)`，或者抛异常（会被折算成 fail）。
"""
from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Tuple

CheckFn = Callable[[], Tuple[bool, str]]


@dataclass
class Group:
    name: str
    label: str
    checks: List[Tuple[str, CheckFn]] = field(default_factory=list)


_GROUPS: Dict[str, Group] = {}


def register_group(name: str, label: str = "") -> Group:
    group = _GROUPS.get(name)
    if group is None:
        group = Group(name, label or name)
        _GROUPS[name] = group
    return group


def register(group_name: str, label: str = ""):
    """装饰器：`@register("contract", "trace 上下文")` 把函数注册进组里。"""

    def deco(fn: CheckFn) -> CheckFn:
        group = register_group(group_name, label or group_name)
        group.checks.append((fn.__name__, fn))
        return fn

    return deco


_REGISTRY: Dict[str, Group] = _GROUPS


def _alias(group_name: str, label: str = ""):
    """允许 `@register("x")` 之后再 `@register_group("x", "X 组")` 补标签。"""
    return register_group(group_name, label)


def load_all() -> Dict[str, Group]:
    """导入 evals 包下所有 `g_*` 子模块（注册副作用在 import 时发生）。"""
    import agentlens.evals as pkg

    for mod in pkgutil.iter_modules(pkg.__path__):
        if mod.name.startswith("g_"):
            importlib.import_module("%s.%s" % (pkg.__name__, mod.name))
    return _GROUPS


def run_group(group: Group) -> List[Dict[str, object]]:
    results: List[Dict[str, object]] = []
    for name, fn in group.checks:
        try:
            ok, detail = fn()
        except Exception as exc:        # noqa: BLE001
            ok, detail = False, "异常：%s" % exc
        results.append({"group": group.name, "name": name,
                        "ok": bool(ok), "detail": str(detail)})
    return results


def run_doctor(only: str = "") -> List[Dict[str, object]]:
    groups = load_all()
    if only:
        groups = {k: v for k, v in groups.items() if k == only}
    results: List[Dict[str, object]] = []
    for name in sorted(groups):
        results.extend(run_group(groups[name]))
    return results
