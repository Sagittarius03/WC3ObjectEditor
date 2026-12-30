import os
from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PIL import Image
from PySide6.QtWidgets import QApplication

from core.blp_optimizer import optimize_blp
from core.loading_screen import LOADING_DIR, _blp1_jpeg, has_loading_assets, remove_loading_assets
from core.mdx_optimizer import _array, _meshes, optimize_mdx
from core.release_optimizer import read_import_table, write_import_table
from core.resource_optimizer import ResourceOptimizer, ResourceOptions
from ui.map_info_editor import MapInfoEditor
from ui.map_release_dialog import MapReleaseDialog
from utils.blp import _decode_blp1
from utils.mdx_tools import process_mdx_extraction
from utils.model_textures import ModelTextureData


def model(*textures):
    return (b"MDLX" + _array(b"VERS", struct.pack("<I", 800))
            + _array(b"TEXS", b"".join(struct.pack("<I260sI", 0, t.encode(), 0) for t in textures)))


def geometry(points, indices, bones=None, uv2=None):
    n = len(points)
    xyz = b"".join(struct.pack("<3f", x, y, 0) for x, y in points)
    uv = b"".join(struct.pack("<2f", x, y) for x, y in points)
    extra = b"".join(struct.pack("<2f", x, y) for x, y in (uv2 or points))
    body = (_array(b"VRTX", xyz, 12) + _array(b"NRMS", struct.pack("<3f", 0, 0, 1) * n, 12)
            + _array(b"PTYP", struct.pack("<I", 4), 4) + _array(b"PCNT", struct.pack("<I", len(indices)), 4)
            + _array(b"PVTX", struct.pack(f"<{len(indices)}H", *indices), 2)
            + _array(b"GNDX", bones or bytes(n)) + _array(b"MTGC", struct.pack("<2I", 1, 1), 4)
            + _array(b"MATS", struct.pack("<2I", 0, 1), 4) + bytes(44) + b"UVAS" + struct.pack("<I", 2)
            + _array(b"UVBS", uv, 8) + _array(b"UVBS", extra, 8))
    return model() + _array(b"GEOS", struct.pack("<I", len(body) + 4) + body) + _array(b"TEST", b"untouched")


class OptimizerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_compaction_keeps_uv_and_bone_seams_and_unrelated_chunks(self):
        points = [(0, 0), (1, 0), (1, 1), (0, 0), (0, 0), (0, 0), (7, 7)]
        uv2 = points.copy()
        uv2[4] = (0.5, 0.5)
        d = geometry(points, [0, 1, 2, 3, 2, 1, 4, 2, 1, 5, 2, 1, 1, 1, 1],
                     bytes([0, 0, 0, 0, 0, 1, 0]), uv2)
        result, stats = optimize_mdx(d)
        self.assertEqual((stats["vertices_removed"], stats["triangles_removed"]), (2, 1))
        self.assertTrue(result.endswith(_array(b"TEST", b"untouched")))
        start = result.index(b"GEOS") + 8
        _, mesh = next(_meshes(result[start:result.index(b"TEST")]))
        self.assertEqual(mesh.indices, [0, 1, 2, 0, 2, 1, 3, 2, 1, 4, 2, 1])
        self.assertEqual(optimize_mdx(result)[0], result)
        self.assertEqual(optimize_mdx(d, weld=False, degenerate=False)[1]["vertices_removed"], 1)

    def test_simplification_threshold_and_binding(self):
        points = [(0, 0), (-1, -1), (1, -1), (1, 1), (-1, 1)]
        indices = [0, 1, 2, 0, 2, 3, 0, 3, 4, 0, 4, 1]
        d = geometry(points, indices)
        self.assertEqual(optimize_mdx(d, reduction=50)[0], d)
        self.assertEqual(optimize_mdx(d, reduction=50, threshold=4)[1]["triangles_removed"], 2)
        skinned = geometry(points, indices, b"\1\0\0\0\0")
        self.assertEqual(optimize_mdx(skinned, reduction=50, threshold=0)[0], skinned)

    def test_corrupt_and_unsupported_files_are_preserved(self):
        op = ResourceOptimizer(ResourceOptions(models=True, textures=True))
        for name, data in [("one.mdx", b"MDLXbad"), ("two.mdx", b"MDLX" + _array(b"VERS", bytes(4))),
                           ("three.blp", b"BLP2"), ("bad.mdx", geometry([(0, 0)], [0, 1, 2]))]:
            self.assertEqual(op.process(name, data), data)
            self.assertIn("skipped", op.records[-1])

    def test_uses_existing_mips_and_never_recompresses_transparency(self):
        img = Image.new("RGBA", (128, 64), (30, 200, 255, 100))
        data = _blp1_jpeg(img, use_alpha=True)
        after, stats = optimize_blp(data, limit=64, quality=85)
        self.assertTrue(stats["resized"])
        self.assertFalse(stats["reencoded"])
        self.assertEqual(_decode_blp1(data, 1), _decode_blp1(after))
        self.assertEqual(optimize_blp(data, limit=128, quality=60)[0], data)
        self.assertEqual(optimize_blp(after, limit=64, quality=85)[0], after)
        palette = bytearray(156)
        struct.pack_into("<4s6I", palette, 0, b"BLP1", 1, 0, 128, 64, 5, 1)
        struct.pack_into("<2I", palette, 28, 1180, 1180 + 8192)
        struct.pack_into("<2I", palette, 92, 8192, 2048)
        pal = bytes(palette) + bytes(1024 + 8192 + 2048)
        self.assertEqual(_decode_blp1(optimize_blp(pal, limit=64)[0]), _decode_blp1(pal, 1))

    def test_jpeg_recompression_is_not_repeated_and_no_recompression_is_respected(self):
        image = Image.linear_gradient("L").resize((256, 256)).convert("RGB")
        data = _blp1_jpeg(image, use_alpha=True, quality=100, mipmaps=False)
        self.assertEqual(optimize_blp(data, limit=64, quality=0)[0], data)
        reduced, stats = optimize_blp(data, limit=128, quality=85)
        self.assertTrue(stats["reencoded"])
        self.assertEqual(_decode_blp1(reduced).width, 128)
        self.assertEqual(optimize_blp(reduced, limit=128, quality=85)[0], reduced)

    def test_dry_run_exclusions_and_duplicate_extraction(self):
        src, dst = self.root / "source", self.root / "out"
        src.mkdir()
        image = _blp1_jpeg(Image.new("RGB", (128, 128), "red"))
        for name in ("x.blp", "y.blp", "BTNExample.blp", "[Hero].blp"):
            (src / name).write_bytes(image)
        (src / "unit.mdx").write_bytes(model("x.blp", "y.blp"))
        options = ResourceOptions(textures=True, limit=64, duplicates=True, exclusions="[Hero].blp")
        op = process_mdx_extraction(src, dst, lambda *_: None, resources=options, analyze=True)
        self.assertFalse(dst.exists())
        self.assertTrue((Path(op.preview.name) / "preview/unit.mdx").is_file())
        op.preview.cleanup()
        for _ in range(2):
            process_mdx_extraction(src, dst, lambda *_: None, resources=options)
        slots = ModelTextureData((dst / "unit.mdx").read_bytes()).slots
        self.assertEqual(slots[0].path, slots[1].path)
        self.assertEqual(len(list((dst / "Textures").iterdir())), 2)
        self.assertEqual((dst / "Textures/[Hero].blp").read_bytes(), image)
        self.assertEqual((dst / "ReplaceableTextures/CommandButtons/BTNExample.blp").read_bytes(), image)
        self.assertEqual(_decode_blp1((dst / "Textures/x.blp").read_bytes()).width, 64)
        self.assertEqual((src / "x.blp").read_bytes(), image)

    def test_shared_custom_screen_dependencies_and_manifest(self):
        (self.root / "screen.mdx").write_bytes(model("shared.blp", "only.blp", "../outside.blp"))
        (self.root / "other.mdx").write_bytes(model("SHARED.blp"))
        for name in ("shared.blp", "only.blp", "unrelated.blp"):
            (self.root / name).touch()
        imp = self.root / "war3map.imp"
        write_import_table(imp, 1, [(13, p.name) for p in self.root.iterdir()])
        removed = remove_loading_assets(self.root, "screen.mdx", custom=True)
        self.assertEqual(set(removed), {"only.blp", "screen.mdx"})
        self.assertEqual({name for _, name in read_import_table(imp)[1]},
                         {"shared.blp", "other.mdx", "unrelated.blp"})

    def test_orphaned_loading_screen_imports_with_and_without_files(self):
        base = self.root.joinpath(*LOADING_DIR.split("\\"))
        base.mkdir(parents=True)
        (base / "LoadingScreen_0.blp").touch()
        (base / "source.png").touch()
        manifest = self.root / "war3map.imp"
        unrelated = [(13, "source.png"), (13, LOADING_DIR + r"\LoadingScreen_99.blp")]
        write_import_table(manifest, 1, unrelated + [
            (5, r"WC3ObjectEditor\LoadingScreen\LS_FHD.mdx"),
            (13, LOADING_DIR.upper().replace("\\", "/") + "/layout.json"),
            (13, LOADING_DIR + r"\LoadingScreen_0.blp"),
        ])
        self.assertTrue(has_loading_assets(self.root))
        self.assertEqual(len(remove_loading_assets(self.root, None, custom=True)), 4)
        self.assertFalse(base.exists())
        self.assertEqual(read_import_table(manifest)[1], unrelated)
        self.assertFalse(has_loading_assets(self.root))
        self.assertEqual(remove_loading_assets(self.root, None, custom=True), ())

    def test_repack_detects_loading_screen_hidden_from_listfile(self):
        from core.mpq import repack
        from core.mpq_writer import write_mpq
        name = LOADING_DIR + r"\LS_FHD.mdx"
        source = self.root / "source.w3x"
        payload = self.root / "model"
        payload.write_bytes(model())
        write_mpq([(name, payload)], source)
        extracted = self.root / "extracted"
        extracted.mkdir()
        with (patch("core.mpq._ensure_archive_ok"), patch("core.mpq.MPQ") as editor,
              patch("core.mpq._safe_list", return_value=["(listfile)"])):
            # Simulate a successful editor command that left the actual entry intact.
            editor.return_value.delete.return_value = True
            with self.assertRaisesRegex(RuntimeError, "ls_fhd"):
                repack(source, extracted, self.root / "saved.w3x", also_delete={name},
                       update_imp=False, verbose=False)
            editor.return_value.delete.assert_called_once()

    def test_delete_and_choose_builtin_background_in_properties_and_release(self):
        self.app = QApplication.instance() or QApplication([])
        name = LOADING_DIR + r"\LS_FHD.mdx"
        info = dict(loading_screen_background=0xFFFFFFFF, loading_screen_path=name)
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE map_config(key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO map_config VALUES('loading_screen_layout_v1', '{}')")
        db = SimpleNamespace(get_map_info=lambda: dict(info), get_config=lambda *a: None,
                             _db=conn, commit=conn.commit)
        session = SimpleNamespace(extracted_dir=self.root, register_imports=Mock())
        manifest = self.root / "war3map.imp"
        write_import_table(manifest, 1, [(13, name)])
        dialog = MapReleaseDialog(db, session=session)
        self.addCleanup(dialog.close)
        dialog.remove_screen_button.click()
        dialog.loading_background.setCurrentIndex(dialog.loading_background.findData(44))
        dialog._widgets["loading_screen_title"].setText("New title")
        dialog._on_ok()
        options = dialog.options()
        self.assertTrue(options["delete_loading_assets"])
        self.assertEqual(options["info"]["loading_screen_background"], 44)
        self.assertIsNone(options["info"]["loading_screen_path"])
        self.assertEqual(options["info"]["loading_screen_title"], "New title")
        self.assertTrue(has_loading_assets(self.root))

        columns = ",".join(f'"{field}"' for field in dialog._widgets)
        conn.execute(f"CREATE TABLE map_info(pk INTEGER PRIMARY KEY, {columns})")
        conn.execute("INSERT INTO map_info(pk) VALUES (1)")
        for orphan in (False, True):
            if orphan:
                info.update(loading_screen_background=44, loading_screen_path=None)
                write_import_table(manifest, 1, [(13, name)])
            dialog = MapInfoEditor(db, session=session)
            self.addCleanup(dialog.close)
            self.assertTrue(dialog.remove_screen_button.isEnabled())
            dialog.remove_screen_button.click()
            if not orphan:
                dialog.loading_background.setCurrentIndex(dialog.loading_background.findData(44))
            dialog._apply(dialog._read_values(), {}, None)
            self.assertEqual(conn.execute("SELECT loading_screen_background,loading_screen_path "
                                          "FROM map_info").fetchone(), (44, None))
            self.assertFalse(has_loading_assets(self.root))
            self.assertEqual(conn.execute("SELECT count(*) FROM map_config").fetchone(), (0,))

    def test_properties_cancel_detach_delete_and_release_isolation(self):
        self.app = QApplication.instance() or QApplication([])
        base = self.root.joinpath(*LOADING_DIR.split("\\"))
        base.mkdir(parents=True)
        name = LOADING_DIR + r"\LS_512.mdx"
        tile = LOADING_DIR + r"\LoadingScreen512x512.blp"
        (base / "LS_512.mdx").write_bytes(model(tile))
        (base / "LoadingScreen512x512.blp").touch()
        (base / "keep.txt").touch()
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE map_config(key TEXT PRIMARY KEY, value TEXT)")
        info = dict(loading_screen_background=0xFFFFFFFF, loading_screen_path=name)
        db = SimpleNamespace(get_map_info=lambda: dict(info), get_config=lambda *a: None,
                             _db=conn, commit=conn.commit)
        session = SimpleNamespace(extracted_dir=self.root, register_imports=Mock())
        dialog = MapReleaseDialog(db, session=session)
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.resources.options().enabled)
        dialog.resources.profile.setCurrentIndex(2)
        dialog.remove_screen_button.click()
        dialog._on_ok()
        self.assertTrue(dialog.options()["resources"].textures)
        self.assertTrue(dialog.options()["delete_loading_assets"])
        self.assertIsNone(dialog.options()["info"]["loading_screen_path"])
        self.assertTrue((base / "LS_512.mdx").is_file())
        dialog = MapInfoEditor(db, session=session)
        self.addCleanup(dialog.close)
        dialog.remove_screen_button.click()
        dialog.reject()
        self.assertTrue((base / "LS_512.mdx").is_file())
        columns = ",".join(f'"{field}"' for field in dialog._widgets)
        conn.execute(f"CREATE TABLE map_info(pk INTEGER PRIMARY KEY, {columns})")
        conn.execute("INSERT INTO map_info(pk) VALUES (1)")
        for delete in (False, True):
            dialog = MapInfoEditor(db, session=session)
            self.addCleanup(dialog.close)
            dialog._detach_loading_screen(delete)
            dialog._apply(dialog._read_values(), {}, None)
            self.assertEqual((base / "LS_512.mdx").exists(), not delete)
            self.assertEqual((base / "LoadingScreen512x512.blp").exists(), not delete)
            self.assertTrue((base / "keep.txt").exists())
        self.assertEqual(conn.execute("SELECT loading_screen_background,loading_screen_path FROM map_info").fetchone(),
                         (0xFFFFFFFF, None))
        session.register_imports.assert_called_once()
