from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QSettings

from frameflow.config import AppConfig
from frameflow.ai.service import AIService
from frameflow.core.analysis.grouping import GroupService
from frameflow.core.analysis.service import AnalysisService
from frameflow.core.export.service import ExportService
from frameflow.core.image.thumbnails import ThumbnailGenerator
from frameflow.core.integrations.lightroom import LightroomIntegration
from frameflow.core.scanner.service import ScanService
from frameflow.core.selection.service import SelectionService
from frameflow.core.storage.device import DeviceManager
from frameflow.core.tasks.runner import ThumbnailService
from frameflow.db.repository import PhotoRepository, ProjectRepository
from frameflow.db.session import Database
from frameflow.paths import AppPaths


@dataclass(slots=True)
class AppContext:
    paths: AppPaths
    config: AppConfig
    database: Database
    projects: ProjectRepository
    photos: PhotoRepository
    selections: SelectionService
    groups: GroupService
    analysis: AnalysisService
    ai: AIService
    exports: ExportService
    lightroom: LightroomIntegration
    devices: DeviceManager
    thumbnail_generator: ThumbnailGenerator
    thumbnail_service: ThumbnailService
    scan_service: ScanService
    settings: QSettings
