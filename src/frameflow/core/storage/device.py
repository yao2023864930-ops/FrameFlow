from __future__ import annotations

import ctypes
import logging
import platform
import plistlib
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QByteArray, QStorageInfo


LOGGER = logging.getLogger("frameflow.device")


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    name: str
    mount_path: str
    volume_id: str | None
    file_system: str
    removable: bool
    total_bytes: int
    free_bytes: int

    @property
    def kind_label(self) -> str:
        return "可移动设备" if self.removable else "本机卷"


@dataclass(frozen=True, slots=True)
class VolumeIdentity:
    volume_id: str | None
    mount_root: str | None
    relative_root: str | None


def _text(value: object) -> str | None:
    if value is None:
        return None
    try:
        if isinstance(value, QByteArray):
            decoded = bytes(value).decode("utf-8", errors="replace")
        elif isinstance(value, (bytes, bytearray)):
            decoded = bytes(value).decode("utf-8", errors="replace")
        else:
            decoded = str(value)
    except Exception:
        decoded = str(value)
    decoded = decoded.strip("\x00").strip()
    return decoded or None


def _windows_volume_serial(root: str) -> int | None:
    if platform.system() != "Windows":
        return None
    try:
        serial = ctypes.c_uint()
        max_component = ctypes.c_uint()
        flags = ctypes.c_uint()
        fs_name = ctypes.create_unicode_buffer(256)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            root,
            None,
            0,
            ctypes.byref(serial),
            ctypes.byref(max_component),
            ctypes.byref(flags),
            fs_name,
            256,
        )
        return int(serial.value) if ok else None
    except Exception as exc:  # pragma: no cover - platform specific
        LOGGER.debug("volume serial probe failed for %s: %s", root, exc)
        return None


def _windows_drive_type(root: str) -> int:
    if platform.system() != "Windows":
        return 0
    try:
        return int(ctypes.windll.kernel32.GetDriveTypeW(root))
    except Exception:
        return 0


def _macos_volume_info(mount_path: str) -> dict:
    try:
        completed = subprocess.run(
            ["diskutil", "info", "-plist", mount_path],
            capture_output=True,
            check=False,
            timeout=5,
        )
        if completed.returncode != 0:
            return {}
        return plistlib.loads(completed.stdout)
    except Exception as exc:  # pragma: no cover - platform specific
        LOGGER.debug("diskutil probe failed for %s: %s", mount_path, exc)
        return {}


def volume_identity(path: Path) -> VolumeIdentity:
    source = Path(path).expanduser().resolve()
    storage = QStorageInfo(str(source))
    if not storage.isValid() or not storage.isReady():
        return VolumeIdentity(None, None, None)

    mount_root = storage.rootPath()
    if not mount_root:
        return VolumeIdentity(None, None, None)
    volume_id: str | None = None

    if platform.system() == "Windows":
        volume_id = _text(storage.device())
        if not volume_id:
            serial = _windows_volume_serial(mount_root.replace("/", "\\"))
            volume_id = f"serial:{serial:08X}" if serial is not None else None
        if volume_id and volume_id.upper().startswith("\\\\?\\VOLUME{"):
            volume_id = volume_id.upper()
    elif platform.system() == "Darwin":
        info = _macos_volume_info(mount_root)
        volume_id = info.get("VolumeUUID") or info.get("MediaUUID") or None

    try:
        relative = source.relative_to(Path(mount_root))
        relative_root = "" if str(relative) == "." else relative.as_posix()
    except ValueError:
        relative_root = None

    return VolumeIdentity(volume_id=volume_id, mount_root=mount_root, relative_root=relative_root)


def is_removable_volume(path: Path) -> bool:
    source = Path(path).expanduser().resolve()
    storage = QStorageInfo(str(source))
    if not storage.isValid() or not storage.isReady():
        return False
    if platform.system() == "Windows":
        return _windows_drive_type(storage.rootPath().replace("/", "\\")) == 2
    if platform.system() == "Darwin":
        info = _macos_volume_info(storage.rootPath())
        return bool(info.get("Removable", False))
    return False


class DeviceManager:
    def list_devices(self) -> list[DeviceInfo]:
        raise NotImplementedError


class GenericDeviceManager(DeviceManager):
    def list_devices(self) -> list[DeviceInfo]:
        devices: list[DeviceInfo] = []
        for storage in QStorageInfo.mountedVolumes():
            if not storage.isReady() or storage.bytesTotal() <= 0:
                continue
            root = storage.rootPath()
            name = storage.displayName() or storage.name() or root
            devices.append(
                DeviceInfo(
                    name=name,
                    mount_path=root,
                    volume_id=_text(storage.device()),
                    file_system=_text(storage.fileSystemType()) or "",
                    removable=False,
                    total_bytes=int(storage.bytesTotal()),
                    free_bytes=int(storage.bytesFree()),
                )
            )
        return devices


class WindowsDeviceManager(DeviceManager):
    def list_devices(self) -> list[DeviceInfo]:
        devices: list[DeviceInfo] = []
        for storage in QStorageInfo.mountedVolumes():
            if not storage.isReady() or storage.bytesTotal() <= 0:
                continue
            root = storage.rootPath()
            drive_type = _windows_drive_type(root.replace("/", "\\"))
            if drive_type not in (2, 3, 4, 6):
                continue
            name = storage.displayName() or storage.name() or root
            guid = _text(storage.device())
            serial = _windows_volume_serial(root.replace("/", "\\"))
            volume_id = guid or (f"serial:{serial:08X}" if serial is not None else None)
            devices.append(
                DeviceInfo(
                    name=name,
                    mount_path=root,
                    volume_id=volume_id,
                    file_system=_text(storage.fileSystemType()) or "",
                    removable=(drive_type == 2),
                    total_bytes=int(storage.bytesTotal()),
                    free_bytes=int(storage.bytesFree()),
                )
            )
        devices.sort(key=lambda d: (not d.removable, d.mount_path.casefold()))
        return devices


class MacOSDeviceManager(DeviceManager):
    def list_devices(self) -> list[DeviceInfo]:
        devices: list[DeviceInfo] = []
        for storage in QStorageInfo.mountedVolumes():
            if not storage.isReady() or storage.bytesTotal() <= 0:
                continue
            root = storage.rootPath()
            info = _macos_volume_info(root)
            name = str(info.get("VolumeName") or storage.displayName() or root)
            volume_id = info.get("VolumeUUID") or info.get("MediaUUID")
            devices.append(
                DeviceInfo(
                    name=name,
                    mount_path=root,
                    volume_id=volume_id,
                    file_system=_text(storage.fileSystemType()) or "",
                    removable=bool(info.get("Removable", False)),
                    total_bytes=int(storage.bytesTotal()),
                    free_bytes=int(storage.bytesFree()),
                )
            )
        devices.sort(key=lambda d: (not d.removable, d.mount_path.casefold()))
        return devices


def create_device_manager() -> DeviceManager:
    system = platform.system()
    if system == "Windows":
        return WindowsDeviceManager()
    if system == "Darwin":
        return MacOSDeviceManager()
    return GenericDeviceManager()
