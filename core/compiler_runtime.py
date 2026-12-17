"""Launch private compiler copies on native and Wine hosts."""
import os
from pathlib import Path
import shutil
import sys
import tempfile

from utils.i18n import tr


def compiler_temp(prefix):
    base = Path(tempfile.gettempdir())
    if sys.platform.startswith("linux"):
        for folder in (base, Path.home() / ".cache" / "wc3objecteditor" / "tmp",
                       Path.home() / ".local" / "share" / "wc3objecteditor" / "tmp"):
            try:
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                if os.statvfs(folder).f_flag & os.ST_NOEXEC:
                    continue
                return tempfile.TemporaryDirectory(prefix=prefix, dir=folder)
            except OSError:
                continue
        raise PermissionError(tr("Нет доступной временной папки с разрешением на запуск (noexec)."))
    return tempfile.TemporaryDirectory(prefix=prefix)


def executable(path):
    if os.name == "posix":
        os.chmod(path, 0o755)
    return path


def command_for(path, args):
    if os.name != "posix":
        return [str(path), *args]
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            return [str(path), *args]
    wine = shutil.which("wine") or shutil.which("wine64")
    if not wine:
        raise FileNotFoundError(tr("Для запуска {name} установите Wine или выберите нативную обёртку.", name=path.name))

    def windows_arg(arg):
        prefix, sep, value = str(arg).rpartition("=")
        if value.startswith("/") and (sep or "/" in value[1:] or Path(value).exists()):
            return prefix + sep + "Z:" + value.replace("/", "\\")
        return str(arg)
    return [wine, str(path), *map(windows_arg, args)]
