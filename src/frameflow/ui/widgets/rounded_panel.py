from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame


class RoundedPanel(QFrame):
    def __init__(self, object_name: str = "Panel", parent=None):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
