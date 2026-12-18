"""evals：评测组注册表（doctor / conformance / corpus 各一组）。

为什么用注册表而不是一串 if：
  加一条检查只往自己的组文件里加一个函数；漏注册会导致「总条数少一条」，
  一眼能看出来；写在 if 链里漏一个分支则静默跳过。
"""
from .registry import Group, register, register_group, load_all, run_group, run_doctor

__all__ = ["Group", "register", "register_group", "load_all", "run_group",
           "run_doctor"]
