# PyInstaller spec for the single-file desktop executable: pyinstaller packaging/mygentree.spec
import sys
from pathlib import Path

root = Path(SPECPATH).parent
pkg = root / "mygentree"

a = Analysis(
    [str(root / "packaging" / "desktop_main.py")],
    pathex=[str(root)],
    datas=[
        (str(pkg / "templates"), "mygentree/templates"),
        (str(pkg / "static"), "mygentree/static"),
        (str(pkg / "sample_tree.json"), "mygentree"),
    ],
    excludes=["tkinter", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="myGenTree",
    console=sys.platform != "win32",  # no console window on Windows; the app is closed from the browser
    upx=False,
)
