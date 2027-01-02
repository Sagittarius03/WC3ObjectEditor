# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.config import CONF
from PyInstaller.utils.hooks import collect_all, collect_data_files

root = Path(SPECPATH)
datas = [
    *((str(root / "voice" / filename), "voice") for filename in ("worker.py", "setup.py", "model.json")),
    (str(root / "assets" / "frames"), "assets/frames"),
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
    # Keep these in PyInstaller's _internal bundle so older updaters accept them.
    (str(root / "APIs"), "APIs"),
]
# Optional offline repair kit distributed with the local Windows edition.
for package in ("Assistant.zip", "Runtime.zip", "Vulkan.zip"):
    archive = root / "workshop" / package
    if archive.is_file():
        datas.append((str(archive), "workshop"))
for filename in ("operations.py", "chronicle.json", "north_all.json", "runerot.blp.zip", "project_job.py", "model_traits.py", "winter.py", "Taal.txt"):
    datas.append((str(root / "workshop" / filename), "workshop"))
datas.append((str(root / "core" / "terrain.py"), "workshop"))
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
# Installed updaters require this exact path in the ZIP. Ship the renamed
# sample once and restore its public name when copying it beside the EXE.
sample = Path("APIs") / "MemHack v1.7.w3x"
a.datas = [
    (str(sample.with_name("TriggerAPI.w3x")) if Path(dest) == sample else dest, src, kind)
    for dest, src, kind in a.datas
]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="WC3ObjectEditor",
          debug=False, bootloader_ignore_signals=False, strip=False, upx=True,
          console=False, icon=str(root / "icon.ico"))
main_paths = {key: CONF[key] for key in ("workpath", "distpath")}
updater_work = Path(main_paths["workpath"]) / "updater"
updater_work.mkdir(exist_ok=True)
# Each analysis writes a base_library.zip. Keep the helper's files separate
# from the library collected for the editor's onedir bundle.
CONF.update(workpath=str(updater_work), distpath=str(updater_work))
try:
    updater_analysis = Analysis(
        [str(root / "utils" / "update_installer.py")], pathex=[str(root)],
    )
    updater = EXE(
        PYZ(updater_analysis.pure), updater_analysis.scripts, updater_analysis.binaries,
        updater_analysis.datas, name="WC3ObjectEditorUpdater", console=False, upx=False,
    )
finally:
    CONF.update(main_paths)
coll = COLLECT(exe, updater, a.binaries, a.datas, strip=False, upx=True,
               upx_exclude=[], name="WC3ObjectEditor")
