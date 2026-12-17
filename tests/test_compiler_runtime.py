import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.compiler_runtime import compiler_temp, command_for, executable


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux")
class CompilerRuntimeTests(unittest.TestCase):
    def test_noexec_fallback_cleanup(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            with patch.object(Path, "home", return_value=home), patch(
                "core.compiler_runtime.os.statvfs",
                side_effect=[SimpleNamespace(f_flag=os.ST_NOEXEC), SimpleNamespace(f_flag=0)]
            ):
                with compiler_temp("wc3_compile_") as folder:
                    self.assertEqual(Path(folder).parent, home / ".cache" / "wc3objecteditor" / "tmp")
                self.assertFalse(Path(folder).exists())

    def test_native_and_wine(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "helper.exe"
            path.write_bytes(b"#!/bin/sh\n")
            self.assertEqual(command_for(executable(path), []), [str(path)])
            self.assertEqual(path.stat().st_mode & 0o777, 0o755)
            path.write_bytes(b"MZ")
            with patch("shutil.which", return_value=None):
                with self.assertRaisesRegex(FileNotFoundError, "Wine"):
                    command_for(path, [])
            with patch("shutil.which", return_value="/usr/bin/wine"):
                self.assertEqual(command_for(path, ["--test", "/tmp/a b.j"]),
                                 ["/usr/bin/wine", str(path), "--test", r"Z:\tmp\a b.j"])
