from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QPixmapCache
from PySide6.QtWidgets import QApplication

from frameflow import __version__
from frameflow.app_context import AppContext
from frameflow.ai.service import AIService
from frameflow.config import AppConfig
from frameflow.core.analysis.grouping import GroupService
from frameflow.core.analysis.service import AnalysisService
from frameflow.core.export.service import ExportService
from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.core.integrations.lightroom import LightroomIntegration
from frameflow.core.scanner.service import ScanService
from frameflow.core.selection.service import SelectionService
from frameflow.core.storage.device import create_device_manager
from frameflow.core.tasks.runner import ThumbnailService
from frameflow.db.repository import PhotoRepository, ProjectRepository
from frameflow.db.session import Database
from frameflow.logging_setup import setup_logging
from frameflow.paths import AppPaths
from frameflow.ui.main_window import MainWindow


LOGGER = logging.getLogger("frameflow.bootstrap")


def _choose_font() -> QFont:
    available = set(QFontDatabase.families())
    if sys.platform == "win32" and not available:
        # Qt's offscreen platform has no Windows font database. Use installed
        # system faces for headless screenshots without bundling font files.
        folder = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for filename in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "seguisb.ttf", "seguisym.ttf"):
            face = QFontDatabase.addApplicationFont(str(folder / filename))
            if face != -1:
                available.update(QFontDatabase.applicationFontFamilies(face))
    for family in ("Microsoft YaHei UI", "PingFang SC", "Segoe UI", "SF Pro Text"):
        if family in available:
            font = QFont(family)
            font.setPointSize(9)
            return font
    return QFont()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="frameflow", description="FrameFlow photo culling workstation")
    parser.add_argument("--open", type=str, default=None, help="open a photo directory and scan it")
    parser.add_argument("--data-dir", type=str, default=None, help="override application data directory")
    parser.add_argument(
        "--effects",
        choices=("full", "reduced", "off"),
        default=None,
        help="edge blur effect level",
    )
    parser.add_argument(
        "--screenshot",
        type=str,
        default=None,
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--analyze", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"FrameFlow {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.open:
        from frameflow.core.storage.device import is_removable_volume
        source = Path(args.open).expanduser().resolve()
        for path in (args.data_dir or os.environ.get("FRAMEFLOW_DATA_DIR"), args.screenshot):
            if path:
                target = Path(path).expanduser().resolve()
                if target.is_relative_to(source) or (
                    is_removable_volume(source) and source.anchor == target.anchor
                ):
                    raise SystemExit("数据与截图目录不能位于源目录或源卡内")
    if args.data_dir:
        os.environ["FRAMEFLOW_DATA_DIR"] = args.data_dir

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FrameFlow.Desktop")
    app = QApplication([sys.argv[0]])
    app.setApplicationName("FrameFlow")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("FrameFlow")
    app.setApplicationDisplayName("FrameFlow")
    app.setStyle("Fusion")
    app.setFont(_choose_font())
    QPixmapCache.setCacheLimit(256 * 1024)

    paths = AppPaths.create(Path(args.data_dir) if args.data_dir else None)
    logger = setup_logging(paths.logs_dir)
    logger.info("FrameFlow starting; data=%s", paths.data_dir)

    config = AppConfig(raw_only=True)
    if args.effects:
        config.effects = args.effects

    database = Database(paths.db_path)
    database.create_schema()
    projects = ProjectRepository(database)
    photos = PhotoRepository(database)
    selections = SelectionService(database)
    groups = GroupService(database)
    devices = create_device_manager()
    generator = ThumbnailGenerator(
        paths,
        size=config.thumbnail_size,
        quality=config.thumbnail_quality,
    )
    thumbnail_service = ThumbnailService(generator, photos, max_threads=4)
    scan_service = ScanService(projects, photos, config)
    analysis_service = AnalysisService(database, photos, groups, generator)
    ai_service = AIService(database, photos, generator)
    export_service = ExportService()
    lightroom = LightroomIntegration()
    settings = QSettings(str(paths.data_dir / "settings.ini"), QSettings.Format.IniFormat)
    if args.effects:
        settings.setValue("ui/effects", args.effects)

    context = AppContext(
        paths=paths,
        config=config,
        database=database,
        projects=projects,
        photos=photos,
        selections=selections,
        groups=groups,
        analysis=analysis_service,
        ai=ai_service,
        exports=export_service,
        lightroom=lightroom,
        devices=devices,
        thumbnail_generator=generator,
        thumbnail_service=thumbnail_service,
        scan_service=scan_service,
        settings=settings,
    )

    window = MainWindow(context, restore=not args.open)
    window.show()

    if args.open:
        target = Path(args.open)
        QTimer.singleShot(80, lambda: window.open_path(target, scan=True))

    if args.screenshot:
        screenshot_path = Path(args.screenshot)
        screenshot_path.parent.mkdir(parents=True, exist_ok=True)

        def save_screenshot() -> None:
            window.grab().save(str(screenshot_path), "PNG")
            logger.info("screenshot saved: %s", screenshot_path)
            app.quit()

        def wait_for_scan() -> None:
            if window._scan_task is None:
                QTimer.singleShot(2200, save_screenshot)
            else:
                QTimer.singleShot(300, wait_for_scan)

        if not args.analyze:
            QTimer.singleShot(500, wait_for_scan)

    if args.analyze:
        analysis_started = {"value": False}

        def wait_for_analysis() -> None:
            if window._scan_task is not None:
                QTimer.singleShot(400, wait_for_analysis)
                return
            if not analysis_started["value"]:
                analysis_started["value"] = True
                window.run_analysis()
                QTimer.singleShot(500, wait_for_analysis)
                return
            if window._analysis_task is not None:
                QTimer.singleShot(500, wait_for_analysis)
                return
            if args.screenshot:
                window.grab().save(str(args.screenshot), "PNG")
                logger.info("analysis screenshot saved: %s", args.screenshot)
            app.quit()

        QTimer.singleShot(600, wait_for_analysis)

    app.aboutToQuit.connect(database.dispose)
    return app.exec()
