from __future__ import annotations

from frameflow.ui.theme.tokens import ThemeTokens


def build_stylesheet(t: ThemeTokens) -> str:
    return f"""
    * {{
        outline: none;
    }}
    QMainWindow, QWidget#Root {{
        background: {t.bg};
    }}
    QWidget {{
        color: {t.text};
        font-size: {t.font_size}px;
    }}
    QFrame#Panel {{
        background: {t.surface};
        border: 1px solid {t.border};
        border-radius: {t.radius_xl}px;
    }}
    QFrame#Card {{
        background: {t.surface_elevated};
        border: 1px solid {t.border};
        border-radius: {t.radius_lg}px;
    }}
    QFrame#Chip {{
        background: {t.surface_elevated};
        border: 1px solid {t.border};
        border-radius: {t.radius_md}px;
    }}
    QFrame#Divider {{
        background: {t.border};
        max-height: 1px;
        min-height: 1px;
        border: none;
    }}
    QLabel {{
        background: transparent;
    }}
    QLabel#Brand {{
        font-size: {t.font_title}px;
        font-weight: 700;
        color: {t.text};
    }}
    QLabel#Title {{
        font-size: {t.font_title}px;
        font-weight: 600;
        color: {t.text};
    }}
    QLabel#H2 {{
        font-size: {t.font_h2}px;
        font-weight: 600;
        color: {t.text};
    }}
    QLabel#Section {{
        font-size: {t.font_small}px;
        font-weight: 600;
        color: {t.text_muted};
        letter-spacing: 0.5px;
    }}
    QLabel#Muted {{
        color: {t.text_muted};
    }}
    QLabel#Dim {{
        color: {t.text_dim};
    }}
    QLabel#Accent {{
        color: {t.accent};
    }}
    QLabel#Danger {{
        color: {t.danger};
    }}
    QLabel#Info {{
        color: {t.info};
    }}
    QLabel#Success {{
        color: {t.success};
    }}
    QPushButton {{
        background: {t.surface_elevated};
        color: {t.text};
        border: 1px solid {t.border};
        border-radius: {t.radius_md}px;
        padding: 7px 13px;
        min-height: 18px;
    }}
    QPushButton:hover {{
        background: {t.surface_hover};
        border-color: {t.border_strong};
    }}
    QPushButton:pressed {{
        background: {t.surface};
    }}
    QPushButton:disabled {{
        color: {t.text_dim};
        background: {t.surface};
    }}
    QPushButton#Primary {{
        background: {t.accent};
        color: #17130A;
        border: 1px solid {t.accent};
        font-weight: 600;
    }}
    QPushButton#Primary:hover {{
        background: {t.accent_hover};
        border-color: {t.accent_hover};
    }}
    QPushButton#Primary:disabled {{
        background: #302B20;
        color: #7D6D48;
        border-color: #302B20;
    }}
    QPushButton#Keep {{
        background: rgba(111, 191, 143, 0.13);
        color: {t.success};
        border: 1px solid rgba(111, 191, 143, 0.42);
    }}
    QPushButton#Keep:hover {{
        background: rgba(111, 191, 143, 0.22);
    }}
    QPushButton#Reject {{
        background: rgba(217, 108, 108, 0.12);
        color: {t.danger};
        border: 1px solid rgba(217, 108, 108, 0.40);
    }}
    QPushButton#Reject:hover {{
        background: rgba(217, 108, 108, 0.20);
    }}
    QPushButton#Undecided {{
        background: transparent;
        color: {t.text_muted};
        border: 1px solid {t.border};
    }}
    QPushButton#Choice {{
        background: {t.surface};
        color: {t.text_muted};
        border: 1px solid {t.border};
        border-radius: {t.radius_sm}px;
        padding: 3px 8px;
    }}
    QPushButton#Choice:hover {{
        color: {t.text};
        border-color: {t.border_strong};
    }}
    QPushButton#Choice:checked {{
        background: {t.accent};
        color: #17130A;
        border-color: {t.accent};
        font-weight: 600;
    }}
    QPushButton#Star {{
        background: transparent;
        border: none;
        padding: 0;
        font-size: 17px;
        color: {t.text_dim};
    }}
    QPushButton#Star:hover {{
        color: {t.accent};
    }}
    QPushButton#Ghost {{
        background: transparent;
        border: 1px solid transparent;
        color: {t.text_muted};
        padding: 6px 9px;
    }}
    QPushButton#Ghost:hover {{
        background: {t.surface_elevated};
        color: {t.text};
    }}
    QToolButton {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: {t.radius_md}px;
        padding: 5px 8px;
        color: {t.text_muted};
    }}
    QToolButton:hover {{
        background: {t.surface_elevated};
        color: {t.text};
    }}
    QLineEdit, QComboBox {{
        background: {t.surface_elevated};
        border: 1px solid {t.border};
        border-radius: {t.radius_md}px;
        padding: 6px 9px;
        selection-background-color: {t.accent};
        selection-color: #17130A;
    }}
    QLineEdit:focus, QComboBox:focus {{
        border-color: {t.accent};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 20px;
    }}
    QComboBox QAbstractItemView {{
        background: {t.surface_elevated};
        border: 1px solid {t.border};
        selection-background-color: {t.surface_hover};
        selection-color: {t.text};
        outline: none;
    }}
    QProgressBar {{
        background: {t.surface_elevated};
        border: 1px solid {t.border};
        border-radius: 3px;
        min-height: 6px;
        max-height: 6px;
        text-align: center;
    }}
    QProgressBar::chunk {{
        background: {t.accent};
        border-radius: 3px;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {t.border_strong};
        border-radius: 4px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {t.text_dim};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
    }}
    QScrollBar:horizontal {{
        height: 0;
    }}
    QListView {{
        background: transparent;
        border: none;
        outline: none;
    }}
    QListView::item {{
        background: transparent;
    }}
    QSplitter::handle {{
        background: transparent;
    }}
    QSlider::groove:horizontal {{
        height: 4px;
        background: {t.border};
        border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        width: 12px;
        margin: -4px 0;
        border-radius: 6px;
        background: {t.text_muted};
    }}
    QSlider::handle:horizontal:hover {{
        background: {t.text};
    }}
    QMenu {{
        background: {t.surface_elevated};
        border: 1px solid {t.border};
        border-radius: {t.radius_md}px;
        padding: 4px;
    }}
    QMenu::item {{
        padding: 6px 18px 6px 12px;
        border-radius: {t.radius_sm}px;
    }}
    QMenu::item:selected {{
        background: {t.surface_hover};
    }}
    QToolTip {{
        background: {t.surface_elevated};
        color: {t.text};
        border: 1px solid {t.border};
        border-radius: {t.radius_sm}px;
        padding: 5px 8px;
    }}
    QDialog {{
        background: {t.surface};
    }}
    """
