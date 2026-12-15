"""What installing registers for the Windows user, with the registry faked."""

import sys
from pathlib import Path

import pytest

from medrad_agent import installer


class FakeRegistry:
    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1
    REG_DWORD = 4
    KEY_SET_VALUE = 2

    def __init__(self):
        self.values = {}

    def CreateKey(self, root, path):  # noqa: N802 - winreg's names
        registry = self

        class Key:
            def __enter__(self):
                return path

            def __exit__(self, *exc):
                return False

        registry.values.setdefault(path, {})
        return Key()

    def SetValueEx(self, path, name, _reserved, kind, value):  # noqa: N802
        self.values[path][name] = (kind, value)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows registry layout")
def test_register_writes_what_windows_needs(monkeypatch, tmp_path):
    fake = FakeRegistry()
    monkeypatch.setitem(sys.modules, "winreg", fake)
    monkeypatch.setattr(installer, "SHORTCUT", tmp_path / "MedRad Agent.lnk")
    monkeypatch.setitem(sys.modules, "win32com.client", None)  # no shortcut in the test: logged, not fatal
    exe = Path(r"C:\Users\x\AppData\Local\Programs\MedRad Agent\MedRad Agent.exe")
    installer._register(exe)
    quoted = f'"{exe}"'
    assert fake.values[installer.RUN_KEY]["MedRad Agent"] == (1, f"{quoted} --background")
    assert fake.values[installer.PROTOCOL_KEY]["URL Protocol"] == (1, "")
    assert fake.values[installer.PROTOCOL_KEY + r"\shell\open\command"][""] == (1, f'{quoted} "%1"')
    uninstall = fake.values[installer.UNINSTALL_KEY]
    assert uninstall["UninstallString"] == (1, f"{quoted} --uninstall")
    assert uninstall["DisplayName"] == (1, "MedRad Agent")
    assert uninstall["NoModify"] == (4, 1)


def test_only_the_packaged_app_installs(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert installer.needs_install() is False
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(installer.INSTALLED_EXE))
    assert installer.needs_install() is False
    monkeypatch.setattr(sys, "executable", r"C:\Users\x\Downloads\MedRad-Agent.exe")
    assert installer.needs_install() is True
