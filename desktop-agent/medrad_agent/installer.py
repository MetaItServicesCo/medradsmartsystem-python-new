"""Install for the signed-in Windows user, without admin rights.

Running the downloaded MedRad Agent.exe from anywhere else installs it:
  * copies itself to %LOCALAPPDATA%\\Programs\\MedRad Agent\\MedRad Agent.exe
    (replacing an older version: the running copy is asked to quit first);
  * starts with Windows (HKCU Run, minimised);
  * registers medrad-agent:// links, so MedRad's "Open MedRad Agent" button works;
  * adds a Start menu shortcut and an entry in Settings > Apps, whose Uninstall
    runs this app with --uninstall;
then starts the installed copy. Per user is the right scope: tracking is per
person, and a second person on the same laptop gets their own install.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, instance, token_store

log = logging.getLogger(__name__)

APP_NAME = "MedRad Agent"
EXE_NAME = "MedRad Agent.exe"
INSTALL_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Programs" / APP_NAME
INSTALLED_EXE = INSTALL_DIR / EXE_NAME
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
PROTOCOL_KEY = r"Software\Classes\medrad-agent"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\MedRadAgent"
SHORTCUT = Path(os.environ.get("APPDATA") or Path.home()) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / f"{APP_NAME}.lnk"


def is_packaged() -> bool:
    return bool(getattr(sys, "frozen", False)) and sys.platform == "win32"


def needs_install() -> bool:
    """True when this is the packaged app running from somewhere other than its install folder."""
    if not is_packaged():
        return False
    try:
        return Path(sys.executable).resolve() != INSTALLED_EXE.resolve()
    except OSError:
        return True


def _set(root, path: str, name: str, value, kind=None) -> None:
    import winreg

    with winreg.CreateKey(root, path) as key:
        winreg.SetValueEx(key, name, 0, kind if kind is not None else winreg.REG_SZ, value)


def _delete_tree(root, path: str) -> None:
    import winreg

    try:
        with winreg.OpenKey(root, path) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_tree(root, f"{path}\\{child}")
        winreg.DeleteKey(root, path)
    except FileNotFoundError:
        pass


def _register(exe: Path) -> None:
    import winreg

    hkcu = winreg.HKEY_CURRENT_USER
    quoted = f'"{exe}"'
    _set(hkcu, RUN_KEY, APP_NAME, f"{quoted} --background")
    _set(hkcu, PROTOCOL_KEY, "", "URL:MedRad Agent")
    _set(hkcu, PROTOCOL_KEY, "URL Protocol", "")
    _set(hkcu, PROTOCOL_KEY + r"\DefaultIcon", "", f"{quoted},0")
    _set(hkcu, PROTOCOL_KEY + r"\shell\open\command", "", f'{quoted} "%1"')
    _set(hkcu, UNINSTALL_KEY, "DisplayName", APP_NAME)
    _set(hkcu, UNINSTALL_KEY, "DisplayVersion", __version__)
    _set(hkcu, UNINSTALL_KEY, "Publisher", "MedRad")
    _set(hkcu, UNINSTALL_KEY, "DisplayIcon", f"{quoted},0")
    _set(hkcu, UNINSTALL_KEY, "InstallLocation", str(INSTALL_DIR))
    _set(hkcu, UNINSTALL_KEY, "UninstallString", f"{quoted} --uninstall")
    _set(hkcu, UNINSTALL_KEY, "NoModify", 1, winreg.REG_DWORD)
    _set(hkcu, UNINSTALL_KEY, "NoRepair", 1, winreg.REG_DWORD)
    try:
        from win32com.client import Dispatch

        SHORTCUT.parent.mkdir(parents=True, exist_ok=True)
        link = Dispatch("WScript.Shell").CreateShortcut(str(SHORTCUT))
        link.TargetPath = str(exe)
        link.WorkingDirectory = str(exe.parent)
        link.IconLocation = f"{exe},0"
        link.save()
    except Exception as exc:  # noqa: BLE001 - a missing shortcut is cosmetic
        log.warning("Start menu shortcut not created: %s", exc)


def _ask_running_copy_to_quit() -> None:
    if instance.send("quit"):
        time.sleep(2.0)  # let it upload what is queued and exit


def install_and_relaunch(args: list[str]) -> None:
    """Install this exe for the current user, start the installed copy with the same arguments, and return."""
    _ask_running_copy_to_quit()
    INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    for attempt in range(10):
        try:
            shutil.copy2(sys.executable, INSTALLED_EXE)
            break
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(1.0)  # the old copy is still closing
    _register(INSTALLED_EXE)
    subprocess.Popen([str(INSTALLED_EXE), *args], close_fds=True)


def uninstall() -> None:
    """Remove the app for this user: sign the laptop out, drop the registrations, delete the files."""
    import winreg

    _ask_running_copy_to_quit()
    token = token_store.load()
    if token:
        try:
            from .api import ServerClient
            from .links import saved_server

            server = saved_server()
            if server:
                with ServerClient(server, token, timeout=5) as client:
                    client.logout()
        except Exception as exc:  # noqa: BLE001 - offline: HR can revoke the laptop in MedRad
            log.warning("could not sign out of MedRad while uninstalling: %s", exc)
    token_store.clear()
    hkcu = winreg.HKEY_CURRENT_USER
    try:
        with winreg.OpenKey(hkcu, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, APP_NAME)
    except FileNotFoundError:
        pass
    _delete_tree(hkcu, PROTOCOL_KEY)
    _delete_tree(hkcu, UNINSTALL_KEY)
    try:
        SHORTCUT.unlink()
    except FileNotFoundError:
        pass
    # The running exe cannot delete itself: a short-lived cmd removes the folder once it has exited.
    subprocess.Popen(
        f'cmd /c ping 127.0.0.1 -n 3 > nul & rmdir /s /q "{INSTALL_DIR}"',
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )
