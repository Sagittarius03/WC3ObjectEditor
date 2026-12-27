from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

from utils.mdx_tools import process_mdx_extraction, texture_directory, texture_rules
from utils.model_textures import ModelTextureData


def model(*paths):
    slots = b"".join(struct.pack("<I260sI", 0, path.encode(), 3) for path in paths)
    return (b"MDLXTEXS" + struct.pack("<I", len(slots)) + slots
            + struct.pack("<4sI", b"ABCD", 9) + b"Body.blp\0")


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "source"
        self.src.mkdir()
        self.dst = Path(tmp.name) / "result"

    def extract(self, **kwargs):
        process_mdx_extraction(self.src, self.dst, lambda _: None, **kwargs)

    def test_nested_rules_and_icons(self):
        with zipfile.ZipFile(self.src / "models.zip", "w") as archive:
            for name in ("Body.blp", "Orc.BLP", "Foot.blp", "BTNFoot.blp"):
                archive.writestr("folder/" + name, name.encode())
            archive.writestr("unit.MDX", model("Body.blp", "Old/orc.blp", "Foot.blp", "Other.blp"))
        self.extract(texture_dir="Models/Skins/Default", rules_text="OR*.blp = Orcs/Green\nFoot.blp = .")
        data = (self.dst / "unit.MDX").read_bytes()
        self.assertTrue(data.endswith(b"Body.blp\0"))
        paths = [s.path for s in ModelTextureData(data).slots]
        self.assertEqual(paths, [r"Models\Skins\Default\Body.blp", r"Orcs\Green\Orc.BLP",
                                 "Foot.blp", "Other.blp"])
        for path in paths[:-1]:
            self.assertTrue((self.dst / path.replace("\\", "/")).is_file())
        self.assertTrue((self.dst / "ReplaceableTextures/CommandButtons/BTNFoot.blp").is_file())

    def test_name_conflicts_and_rerun(self):
        for name in ("a", "b"):
            with zipfile.ZipFile(self.src / (name + ".zip"), "w") as archive:
                archive.writestr("body.blp", name.encode())
                archive.writestr(name + ".mdx", model("body.blp"))
        self.dst.mkdir()
        untouched = self.dst / "existing.mdx"
        untouched.write_bytes(model("body.blp"))
        for _ in range(2):
            self.extract()
        self.assertEqual(len(list(self.dst.glob("*.mdx"))), 3)
        self.assertEqual(untouched.read_bytes(), model("body.blp"))
        for name in ("a", "b"):
            data = ModelTextureData((self.dst / (name + ".mdx")).read_bytes())
            path = data.slots[0].path
            self.assertTrue(path.startswith("Textures\\"))
            self.assertEqual((self.dst / path.replace("\\", "/")).read_bytes(), name.encode())

    def test_reject_invalid_folders_before_copy(self):
        for bad in ("", "../bad", r"D:\outside", r"\root", "folder/..", "folder/CON", "a?b"):
            with self.assertRaises(ValueError):
                texture_directory(bad)
        with self.assertRaises(ValueError):
            texture_rules("*.blp = ../bad")
        with self.assertRaises(ValueError):
            self.extract(rules_text="missing separator")
        self.assertFalse(self.dst.exists())
