"""Persistent UI defaults only. Credentials and upload consent never live here."""
from __future__ import annotations

from dataclasses import dataclass
import math

from frameflow.ai.qwen import FLASH, PRICES
from frameflow.ui.photo_grid.delegate import NOTES
from frameflow.ui.theme.appearance import DEFAULT_ACCENT, MODES, valid_color


GRADES = ("好", "一般", "差")
GRADE_INKS = (3, 5, 1)
SORTS = ("拍摄时间 ↑", "拍摄时间 ↓", "文件名", "星级优先")


@dataclass(frozen=True, slots=True)
class Preferences:
    mode: str = "dark"
    accent: str = DEFAULT_ACCENT
    show_names: bool = True
    show_badges: bool = True
    black_canvas: bool = False
    restore: bool = True
    advance: bool = True
    above: bool = True
    remember_export: bool = True
    size: int = 218
    sort: int = 0
    notes: tuple[str, ...] = tuple(NOTES)
    mapping: tuple[int, ...] = (5, 3, 1)
    model: str = FLASH
    budget: float = 0.50
    refine: bool = False
    learning: bool = True
    strength: int = 65

    @classmethod
    def read(cls, settings):
        default = cls()
        if settings is None:
            return default

        def flag(key, fallback):
            return settings.value(key, fallback, type=bool)

        def number(key, fallback, lo, hi):
            try:
                value = type(fallback)(settings.value(key, fallback))
            except (TypeError, ValueError, OverflowError):
                return fallback
            return value if math.isfinite(value) and lo <= value <= hi else fallback

        mode = settings.value("ui/theme", default.mode)
        accent = settings.value("ui/accent", default.accent)
        model = settings.value("qwen/model", default.model)
        return cls(
            mode=mode if mode in MODES else default.mode,
            accent=accent if valid_color(accent) else default.accent,
            show_names=flag("ui/names", True),
            show_badges=flag("ui/badges", True),
            black_canvas=flag("ui/black", False),
            restore=flag("ui/restore", True),
            advance=flag("ui/advance", True),
            above=flag("ui/above", True),
            remember_export=flag("export/remember", True),
            size=number("ui/size", default.size, 116, 560),
            sort=number("ui/sort", 0, 0, len(SORTS)-1),
            notes=tuple(str(settings.value(f"stars/{i}", note)).strip()[:8] or note
                        for i, note in enumerate(NOTES)),
            mapping=tuple(number(f"mapping/{i}", stars, 0, 5)
                          for i, stars in enumerate(default.mapping)),
            model=model if isinstance(model, str) and model in PRICES else default.model,
            budget=number("qwen/budget", default.budget, .01, 100),
            refine=flag("qwen/refine", False),
            learning=flag("learning/enabled", True),
            strength=number("learning/strength", 65, 0, 100),
        )

    def save(self, settings):
        for name, value in {
            "ui/theme": self.mode, "ui/accent": self.accent, "ui/names": self.show_names,
            "ui/badges": self.show_badges, "ui/black": self.black_canvas,
            "ui/restore": self.restore, "ui/advance": self.advance, "ui/above": self.above,
            "export/remember": self.remember_export, "ui/size": self.size, "ui/sort": self.sort,
            "qwen/model": self.model, "qwen/budget": self.budget, "qwen/refine": self.refine,
            "learning/enabled": self.learning, "learning/strength": self.strength,
        }.items():
            settings.setValue(name, value)
        for i, note in enumerate(self.notes[1:], 1):
            settings.setValue(f"stars/{i}", note)
        self.save_mapping(settings)
        settings.sync()

    def save_mapping(self, settings):
        for i, stars in enumerate(self.mapping):
            settings.setValue(f"mapping/{i}", stars)
