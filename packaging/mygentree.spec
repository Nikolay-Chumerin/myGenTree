# PyInstaller spec for the single-file desktop executable: pyinstaller packaging/mygentree.spec
import sys
from pathlib import Path

root = Path(SPECPATH).parent
pkg = root / "mygentree"

icon = version = None
if sys.platform == "win32":  # Linux binaries carry no icon; macOS shows one only for .app bundles
    sys.path.insert(0, SPECPATH)
    from make_icon import make_icon
    icon = make_icon(Path(workpath) / "myGenTree.ico")  # generated from favicon.svg, never committed
    # version resource: an exe without one looks more suspicious to antivirus heuristics
    from PyInstaller.utils.win32 import versioninfo as vi
    sys.path.insert(0, str(root))
    from mygentree import __version__
    numbers = tuple(int(n) for n in __version__.split(".")) + (0,)
    strings = dict(CompanyName="myGenTree", FileDescription="myGenTree family tree",
                   FileVersion=__version__, InternalName="myGenTree", OriginalFilename="myGenTree.exe",
                   ProductName="myGenTree", ProductVersion=__version__)
    version = vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[vi.StringFileInfo([vi.StringTable("040904B0", [vi.StringStruct(k, v) for k, v in strings.items()])]),
              vi.VarFileInfo([vi.VarStruct("Translation", [0x0409, 1200])])],
    )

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
    version=version,
)
