"""Tiny static checker (standard library only): finds names that are used but never defined or imported - the kind of mistake
(NameError at the moment a dialog opens) that an import test cannot see.  Used by the validation suite (B25) on every source file."""
from __future__ import annotations

import builtins
import os
import symtable

_ALLOWED = {"__file__", "__name__", "__doc__", "__builtins__", "__class__", "__path__", "__spec__"}


def undefined_names(path):
    src = open(path, encoding="utf-8").read()
    top = symtable.symtable(src, path, "exec")
    defined = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace() or s.is_parameter()}
    bad = []

    def known(name):
        return name in defined or hasattr(builtins, name) or name in _ALLOWED

    def walk(tab):
        for s in tab.get_symbols():
            if not s.is_referenced():
                continue
            is_free_global = (tab.get_type() != "module" and s.is_global()) or (tab.get_type() == "module" and not (s.is_assigned() or s.is_imported() or s.is_namespace()))
            if is_free_global and not known(s.get_name()):
                bad.append((tab.get_name(), s.get_name(), tab.get_lineno()))
        for ch in tab.get_children():
            walk(ch)
    walk(top)
    return bad


def check_tree(root, folders=("gg_solver", "ui", "bridge", "tests"), files=("main.py",)):
    out = {}
    paths = [os.path.join(root, f) for f in files]
    for d in folders:
        for dp, _, fn in os.walk(os.path.join(root, d)):
            paths += [os.path.join(dp, f) for f in fn if f.endswith(".py")]
    for p in paths:
        if os.path.exists(p):
            r = undefined_names(p)
            if r:
                out[os.path.relpath(p, root)] = r
    return out
