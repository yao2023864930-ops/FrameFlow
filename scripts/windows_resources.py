"""Build an icon group and Windows version resource from the application sources."""
import os
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication

from frameflow import __version__
from frameflow.ui.icons import ARTWORK, render


def icon_group():
    sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    header = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    images = bytearray()
    for size in sizes:
        output = QBuffer()
        output.open(QIODevice.OpenModeFlag.WriteOnly)
        if not render(ARTWORK.read_bytes(), size).save(output, "PNG"):
            raise RuntimeError("Cannot render FrameFlow icon")
        data = bytes(output.data())
        offset = 6 + 16 * len(sizes) + len(images)
        header.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        images.extend(data)
    return header + images


def banner():
    image = QImage(328, 628, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(0, 0, 328, 628)
    gradient.setColorAt(0, QColor("#183578"))
    gradient.setColorAt(.48, QColor("#0D1B43"))
    gradient.setColorAt(1, QColor("#22235D"))
    painter.fillRect(image.rect(), gradient)
    for i in range(26):
        painter.setPen(QPen(QColor(85 + i * 5, 205 - i * 3, 255, 130), 1.6))
        path = QPainterPath()
        path.moveTo(-8, 400 + 7 * i)
        path.cubicTo(100, 355 + 6 * i, 167, 555 + 7 * i, 340, 330 + 8 * i)
        painter.drawPath(path)
    painter.drawPixmap(68, 85, render(ARTWORK.read_bytes(), 192))
    painter.end()
    return image


if __name__ == "__main__":
    app = QApplication([])
    target = ROOT / "build" / "frameflow-brand"
    target.mkdir(parents=True, exist_ok=True)
    (target / "FrameFlow.ico").write_bytes(icon_group())
    if not banner().save(str(target / "wizard.bmp")):
        raise RuntimeError("Cannot create setup artwork")
    number = tuple(map(int, __version__.split("."))) + (0,)
    (target / "version.txt").write_text(f"""
VSVersionInfo(
  ffi=FixedFileInfo(filevers={number}, prodvers={number}, mask=63, flags=0,
                    OS=0x40004, fileType=1, subtype=0, date=(0,0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', 'FrameFlow'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('ProductName', 'FrameFlow'),
      StringStruct('ProductVersion', '{__version__}'),
      StringStruct('InternalName', 'FrameFlow'),
      StringStruct('OriginalFilename', 'FrameFlow.exe')
    ])]), VarFileInfo([VarStruct('Translation', [1033,1200])])
  ])
""", encoding="utf-8")
