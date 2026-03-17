"""Tests for DevicePool resolution logic (mocked, no real device needed)."""

import subprocess
from unittest.mock import patch, MagicMock

import pytest

from android_uiautomator_mcp.device import DevicePool, DeviceManager, DeviceError, _diagnose_device


ADB_DEVICES_PATH = "android_uiautomator_mcp.device.subprocess.run"


def _mock_adb_output(stdout: str):
    """Create a mock subprocess.run result with given stdout."""
    result = MagicMock()
    result.stdout = stdout
    return result


class TestListSerials:
    def test_parses_two_devices(self):
        pool = DevicePool()
        with patch(ADB_DEVICES_PATH, return_value=_mock_adb_output(
            "List of devices attached\n"
            "emulator-5554\tdevice\n"
            "abc123def\tdevice\n"
        )):
            serials = pool.list_serials()
        assert serials == ["emulator-5554", "abc123def"]

    def test_excludes_offline_and_unauthorized(self):
        pool = DevicePool()
        with patch(ADB_DEVICES_PATH, return_value=_mock_adb_output(
            "List of devices attached\n"
            "device1\tdevice\n"
            "device2\toffline\n"
            "device3\tunauthorized\n"
        )):
            serials = pool.list_serials()
        assert serials == ["device1"]

    def test_header_only_returns_empty(self):
        pool = DevicePool()
        with patch(ADB_DEVICES_PATH, return_value=_mock_adb_output(
            "List of devices attached\n"
        )):
            serials = pool.list_serials()
        assert serials == []

    def test_adb_not_found_returns_empty(self):
        pool = DevicePool()
        with patch(ADB_DEVICES_PATH, side_effect=FileNotFoundError):
            serials = pool.list_serials()
        assert serials == []

    def test_timeout_returns_empty(self):
        pool = DevicePool()
        with patch(ADB_DEVICES_PATH, side_effect=subprocess.TimeoutExpired("adb", 5)):
            serials = pool.list_serials()
        assert serials == []


class TestResolve:
    def test_no_devices_raises_device_error(self):
        pool = DevicePool()
        with patch.object(pool, "list_serials", return_value=[]):
            with pytest.raises(DeviceError, match="(No devices visible|infrastructure issue)"):
                pool.resolve(device=None)

    def test_one_device_auto_resolves(self):
        pool = DevicePool()
        with patch.object(pool, "list_serials", return_value=["emulator-5554"]):
            dm = pool.resolve(device=None)
        assert isinstance(dm, DeviceManager)
        assert dm.serial == "emulator-5554"

    def test_multiple_devices_without_serial_raises_with_all_serials(self):
        pool = DevicePool()
        with patch.object(pool, "list_serials", return_value=["dev1", "dev2", "dev3"]):
            with pytest.raises(DeviceError, match="dev1.*dev2.*dev3"):
                pool.resolve(device=None)

    def test_explicit_serial_skips_adb_discovery(self):
        pool = DevicePool()
        mock_list = MagicMock()
        with patch.object(pool, "list_serials", mock_list):
            dm = pool.resolve(device="specific-serial")
        mock_list.assert_not_called()
        assert dm.serial == "specific-serial"

    def test_same_serial_returns_cached_manager(self):
        pool = DevicePool()
        dm1 = pool.resolve(device="serial-A")
        dm2 = pool.resolve(device="serial-A")
        assert dm1 is dm2

    def test_different_serials_return_different_managers(self):
        pool = DevicePool()
        dm1 = pool.resolve(device="serial-A")
        dm2 = pool.resolve(device="serial-B")
        assert dm1 is not dm2
        assert dm1.serial == "serial-A"
        assert dm2.serial == "serial-B"


class TestDiagnoseDevice:
    """Tests for _diagnose_device which checks adb devices -l for diagnostics."""

    def test_no_adb_output_returns_infrastructure_message(self):
        with patch(ADB_DEVICES_PATH, return_value=_mock_adb_output(
            "List of devices attached\n"
        )):
            msg = _diagnose_device(serial=None)
        assert "infrastructure issue" in msg.lower() or "No devices visible" in msg

    def test_device_offline_diagnosed(self):
        with patch(ADB_DEVICES_PATH, return_value=_mock_adb_output(
            "List of devices attached\n"
            "emulator-5554          offline transport_id:1\n"
        )):
            msg = _diagnose_device(serial="emulator-5554")
        assert "offline" in msg

    def test_device_unauthorized_diagnosed(self):
        with patch(ADB_DEVICES_PATH, return_value=_mock_adb_output(
            "List of devices attached\n"
            "abc123          unauthorized transport_id:2\n"
        )):
            msg = _diagnose_device(serial="abc123")
        assert "unauthorized" in msg

    def test_unknown_serial_lists_available(self):
        with patch(ADB_DEVICES_PATH, return_value=_mock_adb_output(
            "List of devices attached\n"
            "real-device          device usb:1234 product:foo model:bar\n"
        )):
            msg = _diagnose_device(serial="missing-device")
        assert "missing-device" in msg
        assert "real-device" in msg
        assert "disconnected" in msg

    def test_all_devices_not_ready(self):
        with patch(ADB_DEVICES_PATH, return_value=_mock_adb_output(
            "List of devices attached\n"
            "dev1          offline\n"
            "dev2          unauthorized\n"
        )):
            msg = _diagnose_device(serial=None)
        assert "none are ready" in msg

    def test_adb_failure_returns_infrastructure_message(self):
        with patch(ADB_DEVICES_PATH, side_effect=FileNotFoundError):
            msg = _diagnose_device(serial="anything")
        assert "No devices visible" in msg
