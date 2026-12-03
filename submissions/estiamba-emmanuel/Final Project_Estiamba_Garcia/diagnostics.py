"""Crash protection and diagnostics.

PyQt6 TERMINATES the whole process when a Python exception escapes from a slot or a Qt virtual method (paintEvent, mouse events ...).
That is how a harmless error turns into 'the application closes'.  This module:
  * installs sys.excepthook / threading.excepthook that write the traceback to  diagnostics/gg_solver_diagnostic.log
  * enables faulthandler (native crashes write a Python traceback to  diagnostics/native_crash.log)
  * wraps every slot of the main classes with safe(): the exception is logged, a message box shows the summary and the
    full traceback (Details), and the application keeps running with the model and loads intact."""
from __future__ import annotations

import datetime
import faulthandler
import functools
import inspect
import os
import sys
import threading
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(ROOT, "diagnostics")
LOG_FILE = os.path.join(LOG_DIR, "gg_solver_diagnostic.log")
_native = None
_shown = set()
STRICT = False            # tests set True: errors propagate instead of being logged and swallowed


def log_text(text, level="ERROR"):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {level}\n{text}\n")
    except OSError:
        pass
    return LOG_FILE


def show_error(summary, details, title="Error"):
    """Message box with a Details section; never raises."""
    try:
        from PyQt6.QtWidgets import QMessageBox, QApplication
        if QApplication.instance() is None:
            return
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(title)
        box.setText(summary)
        box.setInformativeText(f"The model and the loads are unchanged. A diagnostic log was written to:\n{LOG_FILE}")
        box.setDetailedText(details)
        box.exec()
    except Exception:
        pass


def report_exception(where, exc=None):
    tb = traceback.format_exc() if exc is None else "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    log_text(f"in {where}\n{tb}")
    summary = (str(exc) if exc is not None else tb.strip().splitlines()[-1])[:400]
    sig = (where, summary)
    if sig not in _shown:                              # a failing paintEvent must not open a dialog on every repaint
        _shown.add(sig)
        show_error(f"{summary}", tb, title=f"Error in {where}")
    return tb


def safe(fn):
    """Decorator for slots / event handlers: log + message instead of process termination."""
    try:
        params = list(inspect.signature(fn).parameters.values())
    except (TypeError, ValueError):
        params = []
    var_pos = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
    max_pos = sum(p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD) for p in params)

    @functools.wraps(fn)
    def wrapper(*args, **kw):
        if not var_pos and params:                     # Qt passes signal arguments the slot may not accept (e.g. clicked(bool))
            args = args[:max_pos]
        try:
            return fn(*args, **kw)
        except Exception as ex:
            if STRICT:
                raise
            report_exception(fn.__qualname__, ex)
            return None
    wrapper._is_safe = True
    return wrapper


def wrap_class(cls, skip=("__init__",)):
    """Wrap every plain method of `cls` (slots, event handlers, helpers) with safe()."""
    for name, attr in list(vars(cls).items()):
        if name in skip or name.startswith("__") or not inspect.isfunction(attr) or getattr(attr, "_is_safe", False):
            continue
        setattr(cls, name, safe(attr))
    return cls


def install():
    """Call once, before QApplication is created."""
    global _native
    os.makedirs(LOG_DIR, exist_ok=True)
    try:
        _native = open(os.path.join(LOG_DIR, "native_crash.log"), "a")
        faulthandler.enable(file=_native, all_threads=True)
    except Exception:
        pass

    def hook(tp, val, tb):
        text = "".join(traceback.format_exception(tp, val, tb))
        log_text(f"UNHANDLED EXCEPTION\n{text}")
        show_error(f"{tp.__name__}: {val}", text, "Unexpected error")
    sys.excepthook = hook
    threading.excepthook = lambda a: log_text("EXCEPTION IN THREAD\n" + "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))
    try:
        from PyQt6.QtCore import qInstallMessageHandler
        qInstallMessageHandler(lambda mode, ctx, msg: log_text(msg, "QT"))
    except Exception:
        pass
    log_text(f"session start: python {sys.version.split()[0]} on {sys.platform}", "INFO")
