# PyInstaller spec for the MedRad desktop agent:  pyinstaller --noconfirm --clean medrad-agent.spec
# (or build-agent.ps1). Produces one windowed executable: dist/MedRad Agent.exe
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# pynput and pywin32 load their backends lazily, so PyInstaller's import scan
# misses them; without these the app crashes the moment it reads a window.
hidden = (
    collect_submodules("pynput")
    + collect_submodules("websockets")  # live screen view socket
    + ["win32gui", "win32process", "win32api", "win32con", "win32crypt", "win32timezone", "win32com.client", "pythoncom", "pywintypes", "psutil", "PIL.ImageGrab"]
)

# httpx verifies TLS against certifi's CA bundle; it must ship inside the exe.
datas = collect_data_files("certifi") + [("packaging/medrad-agent.ico", "packaging")]  # the window icon

excludes = ["pytest", "alembic", "fastapi", "uvicorn", "sqlalchemy"]

_icon = "packaging/medrad-agent.ico"

a = Analysis(["run_agent.py"], pathex=["."], binaries=[], datas=datas, hiddenimports=hidden, excludes=excludes, noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="MedRad Agent",
    debug=False,
    strip=False,
    upx=False,  # UPX makes antivirus twitchier
    console=False,
    icon=_icon if os.path.exists(_icon) else None,
)
