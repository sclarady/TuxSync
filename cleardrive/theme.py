# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Colors, icons and styling for the TuxSync windows (Qt).

* Colors are semantic (ok / busy / warn / bad / idle) and picked to read on both light and dark themes.
* Panels use translucent tints instead of fixed backgrounds, so they follow whatever theme the desktop uses.
* Icons are drawn here with QPainter, so they look the same on every desktop and need no icon theme or extra
  package. Only the control window is styled; dialogs keep the native look.
"""
import math

ACCENT = "#4C8DF6"
KINDS = {                       # semantic color per kind of status
    "ok": "#34A853",
    "busy": "#4C8DF6",
    "warn": "#E8A200",
    "bad": "#E5484D",
    "idle": "#8A93A0",
}
# state -> (kind, icon). States come from the background process (runner.py / tray.py).
STATE_STYLE = {
    "idle": ("ok", "check"), "syncing": ("busy", "sync"), "starting": ("busy", "sync"),
    "paused": ("idle", "pause"), "stopped": ("idle", "pause"), "signed_out": ("idle", "user"),
    "offline": ("warn", "clock"), "attention": ("warn", "warning"), "error": ("bad", "warning"),
    "daemon_down": ("warn", "clock"),
}


def style_for(state):
    return STATE_STYLE.get(state, ("idle", "clock"))


def is_dark(palette):
    from .qt import QtGui
    return palette.color(QtGui.QPalette.ColorRole.Window).lightness() < 128


def _qcolor(color):
    from .qt import QtGui
    return color if isinstance(color, QtGui.QColor) else QtGui.QColor(color)


# --------------------------------------------------------------------------- icons
def _arc_arrow(p, cx, cy, r, start, span):
    """An arc from ``start`` degrees sweeping ``span`` (counter-clockwise), ending in an arrowhead."""
    from .qt import QtCore, QtGui
    rect = QtCore.QRectF(cx - r, cy - r, 2 * r, 2 * r)
    p.drawArc(rect, int(start * 16), int(span * 16))
    end = math.radians(start + span)
    ex, ey = cx + r * math.cos(end), cy - r * math.sin(end)
    tx, ty = -math.sin(end), -math.cos(end)              # direction of travel at the end
    nx, ny = -ty, tx
    s = 3.6
    tri = QtGui.QPolygonF([QtCore.QPointF(ex + tx * s * 1.1, ey + ty * s * 1.1),
                           QtCore.QPointF(ex + nx * s, ey + ny * s),
                           QtCore.QPointF(ex - nx * s, ey - ny * s)])
    p.save(); p.setBrush(p.pen().color()); p.drawPolygon(tri); p.restore()


def _draw(name, p):
    """Draw glyph ``name`` on a 24 x 24 grid with the painter's current pen (round caps, no fill)."""
    from .qt import QtCore, QtGui
    P = QtCore.QPointF
    R = QtCore.QRectF
    fill = p.pen().color()
    if name == "sync":
        _arc_arrow(p, 12, 12, 7.2, 25, 150); _arc_arrow(p, 12, 12, 7.2, 205, 150)
    elif name == "pause":
        p.setBrush(fill); p.drawRoundedRect(R(6.5, 5, 3.8, 14), 1.2, 1.2); p.drawRoundedRect(R(13.7, 5, 3.8, 14), 1.2, 1.2)
    elif name == "play":
        p.setBrush(fill); p.drawPolygon(QtGui.QPolygonF([P(8, 5.5), P(8, 18.5), P(19, 12)]))
    elif name == "folder":
        path = QtGui.QPainterPath()
        path.moveTo(3.5, 7); path.lineTo(3.5, 18.5); path.lineTo(20.5, 18.5); path.lineTo(20.5, 9)
        path.lineTo(11.5, 9); path.lineTo(9.8, 6.5); path.lineTo(5, 6.5); path.closeSubpath()
        p.drawPath(path)
    elif name == "globe":
        p.drawEllipse(R(4, 4, 16, 16)); p.drawEllipse(R(8.3, 4, 7.4, 16)); p.drawLine(P(4, 12), P(20, 12))
    elif name == "user":
        p.drawEllipse(R(8.3, 4.5, 7.4, 7.4))
        path = QtGui.QPainterPath(); path.moveTo(5, 19.5); path.cubicTo(5, 14.5, 19, 14.5, 19, 19.5); p.drawPath(path)
    elif name == "signout":
        path = QtGui.QPainterPath(); path.moveTo(10, 4.5); path.lineTo(5, 4.5); path.lineTo(5, 19.5); path.lineTo(10, 19.5); p.drawPath(path)
        p.drawLine(P(9.5, 12), P(19, 12)); p.drawLine(P(15.5, 8.2), P(19.3, 12)); p.drawLine(P(15.5, 15.8), P(19.3, 12))
    elif name == "switch":
        p.drawLine(P(5, 8.5), P(19, 8.5)); p.drawLine(P(15.2, 4.8), P(19, 8.5)); p.drawLine(P(15.2, 12.2), P(19, 8.5))
        p.drawLine(P(19, 15.5), P(5, 15.5)); p.drawLine(P(8.8, 11.8), P(5, 15.5)); p.drawLine(P(8.8, 19.2), P(5, 15.5))
    elif name == "log":
        p.drawRoundedRect(R(5.5, 3.8, 13, 16.4), 2, 2)
        for y in (9, 12.5, 16):
            p.drawLine(P(8.5, y), P(15.5, y))
    elif name == "box":
        p.drawRoundedRect(R(3.5, 4.5, 17, 4.5), 1.2, 1.2); p.drawRect(R(5, 9, 14, 10.5)); p.drawLine(P(10, 13), P(14, 13))
    elif name == "warning":
        path = QtGui.QPainterPath(); path.moveTo(12, 4.2); path.lineTo(21, 19.5); path.lineTo(3, 19.5); path.closeSubpath(); p.drawPath(path)
        p.drawLine(P(12, 9.6), P(12, 14.2)); p.setBrush(fill); p.drawEllipse(P(12, 16.9), 0.5, 0.5)
    elif name == "check":
        p.drawLine(P(5.5, 12.5), P(10, 17)); p.drawLine(P(10, 17), P(18.8, 7.5))
    elif name == "cross":
        p.drawLine(P(6.5, 6.5), P(17.5, 17.5)); p.drawLine(P(17.5, 6.5), P(6.5, 17.5))
    elif name == "plus":
        p.drawLine(P(12, 5.5), P(12, 18.5)); p.drawLine(P(5.5, 12), P(18.5, 12))
    elif name == "minus":
        p.drawLine(P(5.5, 12), P(18.5, 12))
    elif name == "edit":
        p.drawLine(P(5, 19), P(5.8, 15.3)); p.drawLine(P(5.8, 15.3), P(15.6, 5.5)); p.drawLine(P(15.6, 5.5), P(18.5, 8.4))
        p.drawLine(P(18.5, 8.4), P(8.7, 18.2)); p.drawLine(P(8.7, 18.2), P(5, 19))
    elif name == "clock":
        p.drawEllipse(R(4, 4, 16, 16)); p.drawLine(P(12, 7.5), P(12, 12)); p.drawLine(P(12, 12), P(15.5, 14))
    elif name == "shield":
        path = QtGui.QPainterPath(); path.moveTo(12, 3.8); path.lineTo(19.5, 6.5); path.lineTo(19.5, 12)
        path.cubicTo(19.5, 16.5, 15.5, 19.5, 12, 20.7); path.cubicTo(8.5, 19.5, 4.5, 16.5, 4.5, 12)
        path.lineTo(4.5, 6.5); path.closeSubpath(); p.drawPath(path)
        p.drawLine(P(8.8, 12.2), P(11.2, 14.6)); p.drawLine(P(11.2, 14.6), P(15.4, 9.8))
    elif name == "clockwise":                              # interval / schedule
        _arc_arrow(p, 12, 12, 7.6, 60, 270); p.drawLine(P(12, 8), P(12, 12)); p.drawLine(P(12, 12), P(14.6, 13.6))
    elif name == "trash":
        p.drawLine(P(5, 7), P(19, 7)); p.drawLine(P(9.5, 7), P(9.5, 4.8)); p.drawLine(P(9.5, 4.8), P(14.5, 4.8)); p.drawLine(P(14.5, 4.8), P(14.5, 7))
        path = QtGui.QPainterPath(); path.moveTo(6.5, 7); path.lineTo(7.5, 19.5); path.lineTo(16.5, 19.5); path.lineTo(17.5, 7); p.drawPath(path)
    elif name == "book":                                   # an open book: the user guide
        for sign in (-1, 1):
            page = QtGui.QPainterPath(); page.moveTo(12, 7); page.lineTo(12 + sign * 8.6, 5.6)
            page.lineTo(12 + sign * 8.6, 18); page.lineTo(12, 19.6); page.closeSubpath(); p.drawPath(page)
        p.drawLine(P(12, 7), P(12, 19.6))
    elif name == "cloud":
        path = QtGui.QPainterPath(); path.moveTo(7, 18.5); path.cubicTo(3, 18.5, 3, 12.2, 7.6, 12.2)
        path.cubicTo(8, 7, 16.2, 6.4, 16.8, 11.8); path.cubicTo(21.4, 11.6, 21.6, 18.5, 17, 18.5); path.closeSubpath(); p.drawPath(path)
    else:
        p.drawEllipse(R(6, 6, 12, 12))


def icon(name, color, sizes=(16, 20, 24, 32, 48)):
    """A QIcon of glyph ``name`` in ``color`` (QColor or '#rrggbb')."""
    from .qt import QtCore, QtGui
    qi = QtGui.QIcon()
    col = _qcolor(color)
    for size in sizes:
        scale = 2                                              # draw at 2x so it stays crisp on HiDPI screens
        pm = QtGui.QPixmap(size * scale, size * scale)
        pm.fill(QtCore.Qt.GlobalColor.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.scale(size * scale / 24.0, size * scale / 24.0)
        pen = QtGui.QPen(col, 1.9)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap); pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen); p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        _draw(name, p)
        p.end()
        pm.setDevicePixelRatio(scale)
        qi.addPixmap(pm)
    return qi


def badge(name, color, size=44):
    """A round, tinted badge with a glyph: used for the big status icon. Returns a QPixmap."""
    from .qt import QtCore, QtGui
    scale = 2
    pm = QtGui.QPixmap(size * scale, size * scale)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    col = _qcolor(color)
    tint = QtGui.QColor(col); tint.setAlpha(46)
    p.setPen(QtCore.Qt.PenStyle.NoPen); p.setBrush(tint)
    p.drawEllipse(0, 0, size * scale, size * scale)
    inner = int(size * scale * 0.56); off = (size * scale - inner) // 2
    p.translate(off, off); p.scale(inner / 24.0, inner / 24.0)
    pen = QtGui.QPen(col, 2.1); pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap); pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen); p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    _draw(name, p)
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


# --------------------------------------------------------------------------- stylesheet
def blend(start, end, t):
    """Hex color t of the way from start to end (t is clamped to 0..1)."""
    t = max(0.0, min(1.0, float(t)))
    a = [int(start[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(end[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def progress_color(fraction):
    """Blue at the start of a sync, green when it is nearly done."""
    return blend(KINDS["busy"], KINDS["ok"], fraction)


def progress_card_qss(fraction):
    """Widget style for the status card while syncing: its tint moves from blue to green as the sync fills."""
    c = progress_color(fraction)
    r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
    return (f"QFrame#statusCard {{ border-left: 5px solid {c}; background: rgba({r},{g},{b},0.15); }}")


def progress_bar_qss(fraction):
    return f"QProgressBar::chunk {{ background: {progress_color(fraction)}; border-radius: 4px; }}"


def muted_color(palette):
    """Secondary text: the normal text color, 38% of the way toward the background (readable on any theme)."""
    from .qt import QtGui
    t = palette.color(QtGui.QPalette.ColorRole.WindowText)
    w = palette.color(QtGui.QPalette.ColorRole.Window)
    mix = lambda a, b: int(a * 0.62 + b * 0.38)
    return QtGui.QColor(mix(t.red(), w.red()), mix(t.green(), w.green()), mix(t.blue(), w.blue())).name()


def stylesheet(palette=None):
    """QSS for the control window. Translucent tints, so it reads on light and dark themes alike."""
    ok, busy, warn, bad, idle = (KINDS[k] for k in ("ok", "busy", "warn", "bad", "idle"))
    muted = muted_color(palette) if palette is not None else "#80868e"
    return f"""
    QFrame#card {{ background: rgba(128,128,128,0.08); border: 1px solid rgba(128,128,128,0.28); border-radius: 10px; }}
    QLabel#cardTitle {{ font-weight: 600; font-size: 13px; }}
    QLabel#hint {{ color: {muted}; font-size: 11px; }}
    QLabel#appTitle {{ font-size: 20px; font-weight: 700; }}
    QLabel#appVersion {{ color: {muted}; }}
    QLabel#aboutName {{ font-size: 15px; font-weight: 700; }}
    QLabel#aboutDeveloper {{ font-size: 13px; }}
    QFrame#statusCard {{ border-radius: 12px; border: 1px solid rgba(128,128,128,0.28); border-left: 5px solid {idle}; background: rgba(138,147,160,0.12); }}
    QFrame#statusCard[kind="ok"]   {{ border-left-color: {ok};   background: rgba(52,168,83,0.13); }}
    QFrame#statusCard[kind="busy"] {{ border-left-color: {busy}; background: rgba(76,141,246,0.13); }}
    QFrame#statusCard[kind="warn"] {{ border-left-color: {warn}; background: rgba(232,162,0,0.15); }}
    QFrame#statusCard[kind="bad"]  {{ border-left-color: {bad};  background: rgba(229,72,77,0.14); }}
    QProgressBar {{ border: none; border-radius: 4px; background: rgba(128,128,128,0.25); max-height: 8px; min-height: 8px; }}
    QProgressBar::chunk {{ background: {busy}; border-radius: 4px; }}
    QLabel#statusHead {{ font-size: 16px; font-weight: 700; }}
    QLabel#statusSub {{ color: {muted}; }}
    QPushButton[role="primary"] {{ background: {ACCENT}; color: white; border: none; border-radius: 7px; padding: 6px 14px; font-weight: 600; }}
    QPushButton[role="primary"]:hover {{ background: #6AA0F8; }}
    QPushButton[role="primary"]:pressed {{ background: #3A78DD; }}
    QPushButton[role="primary"]:disabled {{ background: rgba(128,128,128,0.35); color: rgba(255,255,255,0.7); }}
    QPushButton[role="warn"] {{ background: rgba(232,162,0,0.18); border: 1px solid {warn}; border-radius: 7px; padding: 6px 14px; font-weight: 600; }}
    QPushButton[role="warn"]:hover {{ background: rgba(232,162,0,0.30); }}
    QPushButton[role="danger"] {{ border: 1px solid {bad}; border-radius: 6px; padding: 5px 12px; }}
    QPushButton[role="danger"]:hover {{ background: rgba(229,72,77,0.16); }}
    QPushButton[role="safe"] {{ border: 1px solid {ok}; border-radius: 6px; padding: 5px 12px; }}
    QPushButton[role="safe"]:hover {{ background: rgba(52,168,83,0.16); }}
    QSlider::groove:horizontal {{ height: 6px; border-radius: 3px; background: rgba(128,128,128,0.30); }}
    QSlider::sub-page:horizontal {{ height: 6px; border-radius: 3px; background: {ACCENT}; }}
    QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -5px 0; border-radius: 8px; background: {ACCENT}; border: 2px solid white; }}
    """
