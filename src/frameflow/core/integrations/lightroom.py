from __future__ import annotations

import logging
import platform
import subprocess
from dataclasses import dataclass
from pathlib import Path


LOGGER = logging.getLogger("frameflow.lightroom")


class LightroomError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class LightroomInstallation:
    product: str  # "classic" | "cloud"
    name: str
    executable: Path

    @property
    def label(self) -> str:
        return "Lightroom Classic" if self.product == "classic" else "Lightroom（云端版）"


class LightroomIntegration:
    def detect(self) -> list[LightroomInstallation]:
        if platform.system() == "Windows":
            return self._detect_windows()
        if platform.system() == "Darwin":
            return self._detect_macos()
        return []

    def preferred(self) -> LightroomInstallation | None:
        installs = self.detect()
        for installation in installs:
            if installation.product == "classic":
                return installation
        return installs[0] if installs else None

    def open_paths(
        self,
        paths: list[Path],
        installation: LightroomInstallation | None = None,
    ) -> None:
        paths = [Path(path).expanduser().resolve() for path in paths]
        if not paths:
            raise LightroomError("没有可交给 Lightroom 的照片")
        if any(not path.exists() for path in paths):
            raise LightroomError("部分文件已不可用，未启动 Lightroom。请重新扫描。")
        installation = installation or self.preferred()
        if installation is None:
            raise LightroomError("未检测到 Lightroom；请先安装 Lightroom Classic 或 Lightroom")
        if platform.system() == "Darwin":
            subprocess.Popen(
                ["open", "-a", str(installation.executable), *map(str, paths)],
                close_fds=True,
            )
            return
        command = [str(installation.executable), *map(str, paths)]
        if len(subprocess.list2cmdline(command).encode("utf-16-le")) // 2 > 28000:
            raise LightroomError("路径总长度超限，请从 Lightroom 本地视图打开交接目录。")
        subprocess.Popen(command, close_fds=True)

    def _detect_windows(self) -> list[LightroomInstallation]:
        candidates: list[Path] = []
        for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
            import os

            root = os.environ.get(env_name)
            if not root:
                continue
            base = Path(root) / "Adobe"
            candidates.extend(
                [
                    base / "Adobe Lightroom Classic" / "Lightroom.exe",
                    base / "Adobe Lightroom" / "lightroom.exe",
                    base / "Adobe Lightroom CC" / "lightroom.exe",
                ]
            )

        try:
            import winreg

            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                    try:
                        key = winreg.OpenKey(
                            hive,
                            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                            0,
                            winreg.KEY_READ | view,
                        )
                    except OSError:
                        continue
                    with key:
                        index = 0
                        while True:
                            try:
                                sub_name = winreg.EnumKey(key, index)
                                index += 1
                            except OSError:
                                break
                            try:
                                sub = winreg.OpenKey(key, sub_name)
                                with sub:
                                    display = str(winreg.QueryValueEx(sub, "DisplayName")[0])
                                    location = str(winreg.QueryValueEx(sub, "InstallLocation")[0])
                            except OSError:
                                continue
                            if "lightroom" not in display.casefold():
                                continue
                            root = Path(location)
                            if not root.is_dir():
                                continue
                            for pattern in ("Lightroom.exe", "lightroom.exe"):
                                for found in root.rglob(pattern):
                                    if found.is_file():
                                        candidates.append(found)
        except Exception as exc:
            LOGGER.debug("Lightroom registry detection failed: %s", exc)

        # Common non-system install roots used by this machine/user.
        for root in (Path("D:/adobe"), Path("C:/adobe")):
            if not root.is_dir():
                continue
            for pattern in ("Lightroom.exe", "lightroom.exe"):
                candidates.extend(root.rglob(pattern))

        seen: set[str] = set()
        result: list[LightroomInstallation] = []
        for candidate in candidates:
            try:
                resolved = candidate.resolve()
            except OSError:
                continue
            key = str(resolved).casefold()
            if key in seen or not resolved.is_file():
                continue
            seen.add(key)
            text = str(resolved).casefold()
            if "lightroom classic" in text:
                product = "classic"
            else:
                product = "cloud"
            result.append(
                LightroomInstallation(
                    product=product,
                    name="Adobe Lightroom Classic" if product == "classic" else "Adobe Lightroom",
                    executable=resolved,
                )
            )
        result.sort(key=lambda item: (item.product != "classic", str(item.executable).casefold()))
        return result

    def _detect_macos(self) -> list[LightroomInstallation]:
        candidates = [
            (
                "classic",
                Path("/Applications/Adobe Lightroom Classic/Adobe Lightroom Classic.app"),
            ),
            ("cloud", Path("/Applications/Adobe Lightroom/Adobe Lightroom.app")),
        ]
        return [
            LightroomInstallation(product=product, name=path.stem, executable=path)
            for product, path in candidates
            if path.exists()
        ]
