import struct
import unittest

from utils.model_textures import ModelTextureData, TextureSlot


def chunk(tag, payload):
    return struct.pack("<4sI", tag, len(payload)) + payload


class ModelTextureTests(unittest.TestCase):
    def test_mdx_preserves_materials_flags_and_texture_indices(self):
        version = chunk(b"VERS", struct.pack("<I", 800))
        materials = chunk(b"MTLS", b"opaque material data")
        source = (b"MDLX" + version + chunk(b"TEXS",
                  struct.pack("<I260sI", 0, b"Textures\\Old.blp", 3)
                  + struct.pack("<I260sI", 1, b"", 2)) + materials)
        model = ModelTextureData(source)
        self.assertEqual(model.render(["Textures\\Old.blp", ""]), source)
        output = model.render(["", "", "war3mapImported/New.blp"])
        self.assertTrue(output.startswith(b"MDLX" + version))
        self.assertTrue(output.endswith(materials))
        self.assertEqual(ModelTextureData(output).slots, [
            TextureSlot(""), TextureSlot("", 1), TextureSlot("war3mapImported\\New.blp"),
        ])
        self.assertEqual(struct.unpack_from("<I", output, 4 + len(version) + 8 + 264)[0], 3)
        with self.assertRaises(ValueError):
            model.render(["../outside.blp", ""])

    def test_mdl_preserves_comments_and_material_references(self):
        source = (b'Version { FormatVersion 800, }\r\n'
                  b'Textures 2 {\r\n'
                  b' Bitmap { Image "Textures\\Old.blp", WrapWidth, }\r\n'
                  b' Bitmap { ReplaceableId 1, }\r\n'
                  b'}\r\n'
                  b'// Original material section\r\n'
                  b'Materials 1 { Material { Layer { static TextureID 0, } } }\r\n')
        model = ModelTextureData(source)
        output = model.render(["", "", "Textures\\New.blp"])
        self.assertIn(b'Textures 3 {\r\n Bitmap { Image "", WrapWidth, }', output)
        self.assertEqual(output.split(b'// Original')[1], source.split(b'// Original')[1])
        self.assertEqual(ModelTextureData(output).slots, [
            TextureSlot(""), TextureSlot("", 1), TextureSlot("Textures\\New.blp"),
        ])
