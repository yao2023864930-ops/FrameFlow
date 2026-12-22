"""The studio palette is local to the window, including its modal dialogs."""
from __future__ import annotations

from dataclasses import dataclass
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication

from frameflow.ui.theme.tokens import ThemeTokens


MODES = ("dark", "light", "system")
ACCENTS = ("#0868D4", "#6554D9", "#BE418F", "#D84D55", "#DA7813", "#168754", "#008996")
DEFAULT_ACCENT = ACCENTS[0]
STAR_INKS = ("#A7ABB7", "#FF8884", "#FFB35F", "#58D9A8", "#75BBFF", "#FFD064")
LIGHT_INKS = ("#606573", "#AD3232", "#A95400", "#08704B", "#0864BE", "#945D00")


def valid_color(color):
    return bool(re.fullmatch("#[0-9a-fA-F]{6}", str(color)))


def mix(a, b, amount):
    first, second = QColor(a), QColor(b)
    return QColor(*(round(x + (y - x) * amount)
                    for x, y in zip(first.getRgb()[:3], second.getRgb()[:3]))).name()


def ink_for(color):
    def luminance(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (luminance(c / 255) for c in QColor(color).getRgb()[:3])
    return "#121317" if .2126*r + .7152*g + .0722*b > .18 else "#FFFFFF"


@dataclass(frozen=True, slots=True)
class StudioTheme(ThemeTokens):
    light: bool = False
    control: str = "#303136"
    selected: str = "#263A56"
    emphasis: str = "#75BBFF"
    primary_text: str = "#FFFFFF"
    card_text: str = "#C7C9CF"
    stars: tuple[str, ...] = STAR_INKS


def resolve(mode="dark", accent=DEFAULT_ACCENT) -> StudioTheme:
    light = mode == "light" or (mode == "system" and QGuiApplication.instance() is not None
                                and QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light)
    accent = accent if valid_color(accent) else DEFAULT_ACCENT
    if light:
        base = dict(bg="#F3F4F7", surface="#FCFCFE", surface_elevated="#FFFFFF",
                    surface_hover="#E8E9EE", control="#F0F1F4", border="#DFE1E8",
                    border_strong="#D1D4DC", text="#17181C", text_muted="#5E626F",
                    text_dim="#767A86", card_text="#444751", stars=LIGHT_INKS,
                    danger=LIGHT_INKS[1], success=LIGHT_INKS[3])
    else:
        base = dict(bg="#141518", surface="#202125", surface_elevated="#242529",
                    surface_hover="#35363D", control="#2D2F35", border="#323339",
                    border_strong="#42444B", text="#F0F1F4", text_muted="#ADAFBA",
                    text_dim="#9396A2", card_text="#CACBD2", stars=STAR_INKS,
                    danger=STAR_INKS[1], success=STAR_INKS[3])
    # Preserve readable selection states even for very pale or near-black custom colors.
    emphasis = mix(accent, base["text"], .17 if light else .37)
    if (ink_for(emphasis) == "#FFFFFF") != light:
        emphasis = mix(emphasis, base["text"], .54)
    return StudioTheme(**base, light=light, accent=accent, emphasis=emphasis,
                       accent_hover=mix(accent, "#000000" if ink_for(accent) == "#FFFFFF" else "#FFFFFF", .11),
                       primary_text=ink_for(accent), info=emphasis,
                       selected=mix(base["surface"], emphasis, .14 if light else .24))


def theme_of(widget):
    while widget is not None:
        if isinstance(getattr(widget, "tokens", None), StudioTheme):
            return widget.tokens
        widget = widget.parentWidget()
    return resolve()


def stylesheet(t: StudioTheme):
    # Dynamic properties let live theme previews recolor existing child widgets.
    text = f"""
    QWidget {{ color:{t.text}; font-family:'Microsoft YaHei UI'; font-size:13px;
      selection-background-color:{t.accent}; selection-color:{t.primary_text}; }}
    QMainWindow, #Main, QScrollArea {{ background:{t.bg}; }}
    QDialog, QMessageBox, #Side, #Header, #Footer, #SettingsRail {{ background:{t.surface}; }}
    #Side {{border-right:1px solid {t.border};}}
    #Header {{border-bottom:1px solid {t.border};}}
    #Footer, #Dock {{border-top:1px solid {t.border};}}
    #RailScroll, #RailContent, #PageScroll, #Page {{background:transparent; border:none;}}
    #SettingsRail {{border-right:1px solid {t.border};}}
    #PageStack {{ background:{t.bg}; }}
    #Brand {{font:600 19px 'Segoe UI';}}
    #Title {{font-size:17px; font-weight:600;}}
    #Hero {{font-size:23px; font-weight:600;}}
    #Muted, #Section {{color:{t.text_muted};font-size:12px;}}
    #Section {{font-weight:600;}}
    #Emphasis {{color:{t.emphasis};font-weight:600;}}
    #Bold {{font-weight:600;}}
    #Card {{background:{t.surface_elevated};border:1px solid {t.border};border-radius:12px;}}
    #Hint {{background:{t.selected};color:{t.text};border-radius:9px;padding:11px;}}
    QPushButton, QLineEdit, QAbstractSpinBox {{background:{t.control};border:1px solid {t.border_strong};
      border-radius:8px;padding:6px 11px;min-height:19px;}}
    QPushButton:hover {{background:{t.surface_hover};}}
    QPushButton:pressed {{background:{t.bg};}}
    QPushButton#Primary {{color:{t.primary_text};background:{t.accent};border-color:{t.accent};
        font-weight:600;padding:6px 16px;}}
    QPushButton#Primary:hover {{background:{t.accent_hover};}}
    QPushButton#Flat, QPushButton#Row, QPushButton#Tool {{background:transparent;border-color:transparent;}}
    QPushButton#Tool {{padding:6px;}}
    QPushButton#ClearPicks {{background:transparent;border-color:transparent;font-size:12px;
      color:{t.text_muted};min-height:18px;padding:1px 5px;border-radius:5px;}}
    QPushButton#ClearPicks:hover {{background:{t.surface_hover};color:{t.danger};}}
    QPushButton#ClearPicks:disabled {{color:{t.text_dim};}}
    QPushButton#ConfirmClear {{background:{mix(t.surface,t.danger,.12)};border-color:{t.danger};color:{t.danger};}}
    QPushButton#ConfirmClear:hover {{background:{mix(t.surface,t.danger,.21)};}}
    QPushButton#ThemeTile {{min-height:110px;padding:0;border:0;}}
    QPushButton#ColorDot {{min-height:30px;padding:0;border:0;}}
    QPushButton#Row {{text-align:left;padding:7px 9px;}}
    QPushButton#Flat:hover, QPushButton#Row:hover, QPushButton#Tool:hover {{background:{t.surface_hover};}}
    QPushButton#Row:checked,QPushButton#Flat:checked {{background:{t.selected};}}
    QPushButton:disabled, QPushButton#Primary:disabled, QAbstractSpinBox:disabled, QLineEdit:disabled {{
      color:{t.text_dim};background:{t.surface_elevated};border-color:{t.border};}}
    QPushButton:focus, QLineEdit:focus, QAbstractSpinBox:focus {{border:1px solid {t.emphasis};}}
    QLineEdit, QAbstractSpinBox {{background:{t.surface_elevated};}}
    QLineEdit#Search {{padding:6px 8px;}}
    QListView {{border:none;outline:none;color:{t.text};background:{t.bg};}}
    QComboBox QAbstractItemView, QMenu {{
      background:{t.surface_elevated};border:1px solid {t.border_strong};padding:4px;
      selection-background-color:{t.selected};selection-color:{t.text};outline:0;}}
    QComboBox QAbstractItemView::item, QMenu::item {{padding:7px 12px;border-radius:5px;}}
    QComboBox QAbstractItemView::item:selected,QMenu::item:selected {{background:{t.selected};color:{t.text};}}
    QMenu::item:disabled {{color:{t.text_dim};}}
    QMenu::separator {{background:{t.border_strong};height:1px;margin:4px 6px;}}
    QListWidget#Batches {{background:{t.bg};border-radius:10px;padding:5px;}}
    QListWidget#Batches::item {{padding:12px 10px;border-radius:6px;}}
    QListWidget#Batches::item:hover {{background:{t.surface_hover};}}
    QListWidget#Batches::item:selected {{background:{t.selected};color:{t.text};}}
    QSlider::groove:horizontal {{height:4px;background:{t.border_strong};border-radius:2px;}}
    QSlider::sub-page:horizontal {{background:{t.emphasis};border-radius:2px;}}
    QSlider::handle:horizontal {{background:#FFFFFF;width:14px;margin:-6px 0;border:1px solid {t.border_strong};border-radius:8px;}}
    QScrollBar:vertical {{background:transparent;width:9px;}}
    QScrollBar::handle:vertical {{background:{mix(t.text_dim,t.surface,.45)};border-radius:4px;min-height:32px;}}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
    QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {{background:transparent;}}
    QToolTip {{color:{t.text};background:{t.surface_elevated};border:1px solid {t.border_strong};padding:5px;}}
    QCheckBox {{spacing:7px;}}
    QCheckBox:disabled {{color:{t.text_dim};}}
    QCheckBox::indicator {{width:14px;height:14px;background:{t.control};border:1px solid {t.text_dim};border-radius:5px;}}
    QCheckBox::indicator:hover {{border-color:{t.emphasis};}}
    QCheckBox::indicator:checked {{background:{t.accent};border-color:{t.accent};}}
    QCheckBox::indicator:disabled {{background:{t.border};border-color:{t.border_strong};}}
    QProgressBar {{background:{t.control};border:0;border-radius:3px;max-height:6px;}}
    QProgressBar::chunk {{background:{t.emphasis};border-radius:3px;}}
    QPushButton#Flat[role="grade"] {{padding:4px 1px;min-height:38px;font-weight:600;}}
    QPushButton[role="rating"] {{font-size:15px;font-weight:600;}}
    QPushButton#Flat[role="level"] {{min-height:40px;padding:7px 3px;}}
    """
    for i, color in enumerate(t.stars):
        text += f"""
        QLabel[stars="{i}"],QPushButton#Flat[stars="{i}"] {{color:{color};}}
        QPushButton#Flat[stars="{i}"]:checked {{border:1px solid {color};background:{mix(t.surface,color,.12)};}}
        """
    return text
