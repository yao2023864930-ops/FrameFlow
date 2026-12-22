from __future__ import annotations

from pathlib import Path

from frameflow.core.storage.device import create_device_manager, volume_identity


def test_device_enumeration_does_not_crash():
    devices = create_device_manager().list_devices()
    assert isinstance(devices, list)
    # The development host always has at least one mounted volume.
    assert devices
    for device in devices:
        assert device.mount_path
        assert device.total_bytes > 0


def test_volume_identity_for_current_drive(tmp_path: Path):
    identity = volume_identity(tmp_path)
    assert identity.mount_root is not None
    assert identity.relative_root is not None
    assert identity.volume_id is not None
