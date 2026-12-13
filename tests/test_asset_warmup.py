from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from ui.asset_warmup import AssetWarmup, _object_assets
from ui.model_preview import _Assets
from utils import asset_cache


def _model(texture):
    slots = struct.pack("<I260sI", 0, texture.encode("ascii"), 0)
    return b"MDLX" + struct.pack("<4sI", b"TEXS", len(slots)) + slots


class AssetWarmupTests(unittest.TestCase):
    def test_preloads_unused_models_and_icons_game_first_without_overrides(self):
        with TemporaryDirectory() as work:
            work = Path(work).resolve()
            game, map_root = work / "game", work / "map"
            for root, color in ((game, "red"), (map_root, "blue")):
                (root / "CommandButtons").mkdir(parents=True)
                bitmap = root / "CommandButtons" / "BTNUnused.png"
                Image.new("RGBA", (24, 20), color).save(bitmap)
                (root / "Unused.mdx").write_bytes(_model("CommandButtons/BTNUnused.png"))
            reader = _Assets(map_root, [])
            reader.loose = [game]
            database = work / "assets.db"
            conn = sqlite3.connect(database)
            conn.execute("CREATE TABLE map_asset_edge (asset_type TEXT, asset_path TEXT)")
            conn.execute("INSERT INTO map_asset_edge VALUES ('model','ReferencedOnly.mdl')")
            conn.commit()
            conn.close()
            self.assertIn("referencedonly.mdl", _object_assets(database)["model"])

            steps = []
            warm = AssetWarmup(reader, database)
            original_prepare = warm._prepare

            def record_phase(models, icons, *, game):
                steps.append(game)
                original_prepare(models, icons, game=game)

            with (patch.object(asset_cache, "CACHE_ROOT", work / "cache"),
                  patch.object(warm, "_model", wraps=warm._model) as models,
                  patch.object(warm, "_icon", wraps=warm._icon) as icons,
                  patch.object(warm, "_prepare", side_effect=record_phase)):
                warm._run()
                self.assertEqual(steps, [True, False])
                self.assertIn("Unused.mdx", [str(call.args[0]) for call in models.call_args_list
                                            if call.kwargs["game"]])
                self.assertEqual([call.kwargs["game"] for call in icons.call_args_list],
                                 [True, False])
                self.assertEqual(len(list((work / "cache" / "model-png").glob("*/*"))), 2)
                self.assertEqual(len(list((work / "cache" / "bitmaps-128").glob("*/*"))), 2)
                game_value = reader.model("Unused.mdl", Event(), game_only=True)
                map_value = reader.model("Unused.mdl", Event())
                self.assertEqual(game_value[1], game)
                self.assertEqual(map_value[1], map_root)
                self.assertEqual(len(map_value), 4)
                self.assertEqual(reader.model("Unused.mdl", Event(), with_path=True)[-1],
                                 map_root / "Unused.mdx")

    def test_archive_cache_reuses_bytes_and_changes_with_archive(self):
        with TemporaryDirectory() as work:
            root = Path(work).resolve()
            archive = root / "war3.mpq"
            archive.write_bytes(b"game archive")
            raw = _model("texture.blp")
            context = MagicMock()
            reader = context.__enter__.return_value
            reader.get_hash_table_entry.return_value = SimpleNamespace(block_table_index=0)
            reader.block_table = [SimpleNamespace(size=len(raw))]
            reader.read_file.return_value = raw
            with (patch.object(asset_cache, "CACHE_ROOT", root / "cache"),
                  patch("ui.model_preview.HAS_MPYQ", True),
                  patch("ui.model_preview.open_mpyq_archive", return_value=context) as opening):
                self.assertEqual(_Assets(None, [archive]).model("unit.mdx", Event())[0], raw)
                self.assertEqual(_Assets(None, [archive]).model("unit.mdx", Event())[0], raw)
                self.assertEqual(opening.call_count, 1)
                archive.write_bytes(b"new copy of game archive")
                self.assertEqual(_Assets(None, [archive]).model("unit.mdx", Event())[0], raw)
                self.assertEqual(opening.call_count, 2)
