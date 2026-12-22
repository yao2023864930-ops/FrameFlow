"""FrameFlow vector artwork, rendered at device-independent sizes."""
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


ARTWORK = Path(__file__).with_name("assets") / "frameflow.svg"

# Common 24-unit grid, rounded joins and caps. All paths are owned by FrameFlow.
_PATHS = {
    "sidebar": '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16M5.7 8h.5M5.7 11h.5"/>',
    "folder": '<path d="M3 8.5h18v9Q21 20 18.5 20h-13Q3 20 3 17.5V6Q3 4 5 4h4l3 3h7q2 0 2 2M12 11v6M9 14h6"/>',
    "drive": '<path d="M3 14l2.5-9Q6 4 7 4h10q1 0 1.5 1L21 14"/><rect x="3" y="13" width="18" height="7" rx="2.5"/><path d="M16 16.5h1"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1.6"/><rect x="14" y="3" width="7" height="7" rx="1.6"/><rect x="3" y="14" width="7" height="7" rx="1.6"/><rect x="14" y="14" width="7" height="7" rx="1.6"/>',
    "photo": '<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="15.8" cy="9" r="1.7"/><path d="M3 16l4-4q1-1 2 0l6 6m-1-1 2-2q1-1 2 0l3 3"/>',
    "export": '<path d="M12 15V3m-5 5 5-5 5 5M4 13v5q0 3 3 3h10q3 0 3-3v-5"/>',
    "more": '<g fill="currentColor" stroke="none"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></g>',
    "search": '<circle cx="10.5" cy="10.5" r="6.9"/><path d="M16 16l5 5"/>',
    "ai": '<path d="M9.5 4C10.5 10 12 12 17.5 13 12 14 10.5 16 9.5 22 8.5 16 7 14 1.5 13 7 12 8.5 10 9.5 4ZM18 2v6m-3-3h6"/>',
    "stars": '<path d="M12 3l2.9 5.9 6.6 1-4.8 4.6 1.1 6.5-5.8-3.1L6.2 21l1.1-6.5-4.8-4.6 6.6-1Z"/>',
    "reset": '<path d="M3 10a9 9 0 1 1 2.5 8.3M3 4v6h6"/>',
    "keyboard": '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15h8"/>',
    "left": '<path d="M14.5 5 7.5 12l7 7"/>',
    "right": '<path d="m9.5 5 7 7-7 7"/>',
    "gear": '<circle cx="12" cy="12" r="3.2"/><path d="M10 2h4l.6 2.5 2 1.2 2.5-.7 2 3.5-1.9 1.8v3.4l1.9 1.8-2 3.5-2.5-.7-2 1.2L14 22h-4l-.6-2.5-2-1.2-2.5.7-2-3.5 1.9-1.8v-3.4L2.9 8.5l2-3.5 2.5.7 2-1.2Z"/>',
    "theme": '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 0 0 18Z" fill="currentColor"/>',
    "general": '<path d="M3 7h3m5 0h10M3 17h10m5 0h3"/><circle cx="8.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/>',
    "about": '<circle cx="12" cy="12" r="9"/><path d="M12 8v.25M12 11v5"/>',
    "learning": '<path d="M4 19V9m5 10V5m5 14v-6m5 6V8"/>',
    "check": '<path d="m5 12 4 4 10-10" stroke-width="2.6"/>',
    "close": '<path d="m6 6 12 12M6 18 18 6"/>',
}


def render(data: bytes, pixels: int) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(data))
    if not renderer.isValid():
        raise ValueError("Invalid FrameFlow artwork")
    pixmap = QPixmap(pixels, pixels)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


def logo(size=32):
    pix = render(ARTWORK.read_bytes(), 2 * size)
    pix.setDevicePixelRatio(2)
    return pix


def app_icon():
    result = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
        result.addPixmap(render(ARTWORK.read_bytes(), size))
    return result


@lru_cache(maxsize=160)
def icon(name, color):
    ink = QColor(color).name()
    body = _PATHS[name].replace("currentColor", ink)
    data = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
            f'fill="none" stroke="{ink}" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round">{body}</svg>')
    pix = render(data.encode(), 54)
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


def set_icon(widget, name, color, size=17):
    widget.setIcon(icon(name, color))
    widget.setIconSize(QSize(size, size))
