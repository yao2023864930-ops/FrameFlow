# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

root = Path(SPECPATH).parent
brand = root / "build" / "frameflow-brand"
source = root / "src"
a = Analysis(
    [str(source / "frameflow" / "__main__.py")],
    pathex=[str(source)],
    datas=[
        (str(root / "resources" / "exiftool"), "exiftool"),
        (str(source / "frameflow" / "ui" / "assets"), "frameflow/ui/assets"),
    ],
    excludes=[
        "cv2", "PIL.AvifImagePlugin", "PIL._avif", "PIL.ImageTk", "PIL._imagingtk",
        "PIL._imagingft", "tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
        "PySide6.QtQuick", "PySide6.QtQml",
    ],
    optimize=1,
)

# The app renders raster Qt Widgets. Remove the plugin and its dependency tree
# together. Preserve the Windows platform, SVG, image I/O, network and TLS plugins.
unused = {
    "qtvirtualkeyboardplugin.dll", "qt6virtualkeyboard.dll", "qt6quick.dll", "qt6qml.dll",
    "qt6qmlmeta.dll", "qt6qmlmodels.dll", "qt6qmlworkerscript.dll", "opengl32sw.dll",
    "qt6pdf.dll", "qpdf.dll", "qdirect2d.dll",
}


def required(record):
    name = Path(record[0])
    if name.parts[0] == "PySide6" and name.name.lower() in unused:
        return False
    # Only the bundled ExifTool needs Perl and it has a private copy.
    return name.as_posix().lower() != "perl532.dll"


a.binaries = [row for row in a.binaries if required(row)]
a.datas = [row for row in a.datas if required(row)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="FrameFlow", console=False,
          icon=str(brand / "FrameFlow.ico"), version=str(brand / "version.txt"), upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="FrameFlow", upx=False)
