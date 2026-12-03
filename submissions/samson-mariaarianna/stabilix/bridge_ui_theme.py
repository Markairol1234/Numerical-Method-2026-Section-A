"""Palette and styles for the ribbon dashboard.

This module is now a thin backward-compatible wrapper around
:mod:`theme_manager`.  All colour definitions and theme application live in
the centralized :class:`theme_manager.ThemeManager`.  The names and functions
here (``STYLE``, ``DARK_STYLE``, ``set_theme``, ``apply_theme``,
``member_color``, ``dark_member_color``) are kept so existing callers in
``bridge_ribbon_ui.py`` and ``bridge_dashboard_1.1.py`` continue to work.
"""

from __future__ import annotations

from zlib import crc32

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

from theme_manager import (
    LIGHT_ALIASES,
    DARK_ALIASES,
    get_theme_manager,
    set_theme as _tm_set_theme,
    apply_theme as _tm_apply_theme,
)

# ---------------------------------------------------------------------------
# Backward-compatible colour aliases (resolve against the current theme)
# ---------------------------------------------------------------------------
# These are resolved lazily via the ThemeManager so they always reflect the
# active theme.  Code that imports RIBBON_BLUE etc. at module load time will
# get the default (restored-from-settings-or-dark) value.


def _resolve(name: str, default: str = "#000000") -> str:
    mgr = get_theme_manager()
    return mgr.aliases.get(name, default)


# Expose as module-level attributes for `from bridge_ui_theme import X`.
# Note: these reflect the theme at import time; use get_theme_manager().color()
# for live values.
RIBBON_BLUE = _resolve("RIBBON_BLUE")
ACCENT_BLUE = _resolve("ACCENT_BLUE")
RIBBON = _resolve("RIBBON")
WORKSPACE = _resolve("WORKSPACE")
WORKFLOW_BLUE = _resolve("WORKFLOW_BLUE")
SELECTED = _resolve("SELECTED")
TITLE = _resolve("TITLE")
ACTIVE_TITLE = _resolve("ACTIVE_TITLE")
INK = _resolve("INK")
MUTED = _resolve("MUTED")
LINE = _resolve("LINE")
WHITE = _resolve("WHITE")
DARK = _resolve("DARK")
MEMBERS = _resolve("MEMBERS")
COLUMN = _resolve("COLUMN")
AXES = _resolve("AXES")

# Backward-compatible style sheet strings.  These are generated once at import
# time from the current theme; callers that need live updates should use
# theme_manager directly.
STYLE = ""
DARK_STYLE = ""

# Deprecated: kept so `from bridge_ui_theme import STYLE, DARK_STYLE` works.
# The actual stylesheet is now owned by ThemeManager.


def set_theme(window, dark: bool = False) -> None:
    """Apply light/dark theme to a window (delegates to ThemeManager)."""
    _tm_set_theme(window, dark)
    # Refresh module-level aliases so imports see the new colours.
    global RIBBON_BLUE, ACCENT_BLUE, RIBBON, WORKSPACE, WORKFLOW_BLUE
    global SELECTED, TITLE, ACTIVE_TITLE, INK, MUTED, LINE, WHITE, DARK
    global MEMBERS, COLUMN, AXES
    mgr = get_theme_manager()
    RIBBON_BLUE = mgr.aliases["RIBBON_BLUE"]
    ACCENT_BLUE = mgr.aliases["ACCENT_BLUE"]
    RIBBON = mgr.aliases["RIBBON"]
    WORKSPACE = mgr.aliases["WORKSPACE"]
    WORKFLOW_BLUE = mgr.aliases["WORKFLOW_BLUE"]
    SELECTED = mgr.aliases["SELECTED"]
    TITLE = mgr.aliases["TITLE"]
    ACTIVE_TITLE = mgr.aliases["ACTIVE_TITLE"]
    INK = mgr.aliases["INK"]
    MUTED = mgr.aliases["MUTED"]
    LINE = mgr.aliases["LINE"]
    WHITE = mgr.aliases["WHITE"]
    DARK = mgr.aliases["DARK"]
    MEMBERS = mgr.aliases["MEMBERS"]
    COLUMN = mgr.aliases["COLUMN"]
    AXES = mgr.aliases["AXES"]


def apply_theme(window) -> None:
    """Apply the current theme to a window (delegates to ThemeManager)."""
    _tm_apply_theme(window)
    # Refresh aliases after applying.
    global RIBBON_BLUE, ACCENT_BLUE, RIBBON, WORKSPACE, WORKFLOW_BLUE
    global SELECTED, TITLE, ACTIVE_TITLE, INK, MUTED, LINE, WHITE, DARK
    global MEMBERS, COLUMN, AXES
    mgr = get_theme_manager()
    RIBBON_BLUE = mgr.aliases["RIBBON_BLUE"]
    ACCENT_BLUE = mgr.aliases["ACCENT_BLUE"]
    RIBBON = mgr.aliases["RIBBON"]
    WORKSPACE = mgr.aliases["WORKSPACE"]
    WORKFLOW_BLUE = mgr.aliases["WORKFLOW_BLUE"]
    SELECTED = mgr.aliases["SELECTED"]
    TITLE = mgr.aliases["TITLE"]
    ACTIVE_TITLE = mgr.aliases["ACTIVE_TITLE"]
    INK = mgr.aliases["INK"]
    MUTED = mgr.aliases["MUTED"]
    LINE = mgr.aliases["LINE"]
    WHITE = mgr.aliases["WHITE"]
    DARK = mgr.aliases["DARK"]
    MEMBERS = mgr.aliases["MEMBERS"]
    COLUMN = mgr.aliases["COLUMN"]
    AXES = mgr.aliases["AXES"]


def _member_color(member, palette):
    group = member.group or member.section
    if 'column' in group.casefold() or 'vertical' in group.casefold():
        return QColor(palette["COLUMN"]).getRgbF()
    colors = palette["MEMBERS"]
    return QColor(colors[crc32(group.encode('utf-8')) % len(colors)]).getRgbF()


def member_color(member):
    return _member_color(member, LIGHT_ALIASES)


def dark_member_color(member):
    return _member_color(member, DARK_ALIASES)
