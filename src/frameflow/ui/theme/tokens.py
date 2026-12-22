from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ThemeTokens:
    bg: str = "#0E1013"
    surface: str = "#15181C"
    surface_elevated: str = "#1B1F24"
    surface_hover: str = "#22272E"
    border: str = "#292F36"
    border_strong: str = "#3A424C"
    text: str = "#E8EAED"
    text_muted: str = "#9AA2AC"
    text_dim: str = "#6E7680"
    accent: str = "#D9A441"
    accent_hover: str = "#E6B65C"
    danger: str = "#D96C6C"
    info: str = "#6FA8DC"
    success: str = "#6FBF8F"

    radius_sm: int = 6
    radius_md: int = 8
    radius_lg: int = 12
    radius_xl: int = 16
    radius_xxl: int = 20

    space_xs: int = 4
    space_sm: int = 8
    space_md: int = 12
    space_lg: int = 16
    space_xl: int = 24

    font_family: str = "Microsoft YaHei UI"
    font_size: int = 13
    font_small: int = 11
    font_title: int = 22
    font_h2: int = 15


DARK = ThemeTokens()
