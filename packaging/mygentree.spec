# PyInstaller spec for the single-file desktop executable: pyinstaller packaging/mygentree.spec
import sys
from pathlib import Path

root = Path(SPECPATH).parent
pkg = root / "mygentree"

icon = None
if sys.platform == "win32":  # Linux binaries carry no icon; macOS shows one only for .app bundles
    sys.path.insert(0, SPECPATH)
    from make_icon import make_icon
    icon = make_icon(Path(workpath) / "myGenTree.ico")  # generated from favicon.svg, never committed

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
    icon=icon,
)
