# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files

root = Path(SPECPATH)
datas = [
    (str(root / "icon.ico"), "."),
    (str(root / "advanced.mix"), "."),
    (str(root / "wc3_metadata.db"), "."),
    (str(root / "ui" / "model_preview_assets"), "ui/model_preview_assets"),
    (str(root / "assets" / "about"), "assets/about"),
    (str(root / "assets" / "toolchain"), "assets/toolchain"),
    (str(root / "assets" / "loading_screen"), "assets/loading_screen"),
    (str(root / "assets" / "icons" / "loading"), "assets/icons/loading"),
    (str(root / "assets" / "icons" / "workspace"), "assets/icons/workspace"),
    (str(root / "assets" / "icons" / "map-files"), "assets/icons/map-files"),
    (str(root / "assets" / "warcraft3" / "WorldEditData.txt"),
     "assets/warcraft3"),
]
binaries = []
hiddenimports = ["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebChannel"]
for package in ("spellchecker", "spylls", "texture2ddecoder", "mpyq", "py7zr", "rarfile"):
    try:
        package_datas, package_bins, package_hidden = collect_all(package)
        datas += package_datas
        binaries += package_bins
        hiddenimports += package_hidden
    except Exception:
        pass

a = Analysis(
    [str(root / "map_editor.py")], pathex=[str(root)], binaries=binaries,
    datas=datas, hiddenimports=hiddenimports, hookspath=[], hooksconfig={},
    runtime_hooks=[], excludes=[], noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="WC3ObjectEditor",
          debug=False, bootloader_ignore_signals=False, strip=False, upx=True,
          console=False, icon=str(root / "icon.ico"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=True,
               upx_exclude=[], name="WC3ObjectEditor")
