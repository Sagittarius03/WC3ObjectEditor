import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
from core.icon_frames import STYLES, KINDS, FORMATS, read_image, variants, encode, render, target


class FrameTests(unittest.TestCase):
    def test_pairs_and_preservation(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "BTNGem.blp"
            p.write_bytes(encode(Image.new("RGBA", (64, 64), (215, 125, 60, 78)), "BLP"))
            pair = dict(variants(p, "Gem", ["BTN"], "ClassicSD", (64, 64), "BLP"))
            self.assertEqual(pair[Path("ReplaceableTextures/CommandButtons/BTNGem.blp")], p.read_bytes())
            self.assertIn(Path("ReplaceableTextures/CommandButtonsDisabled/DISBTNGem.blp"), pair)
            self.assertAlmostEqual(read_image(p).getpixel((32, 32))[3], 78, delta=2)
            with self.assertRaises(ValueError):
                target("../bad", "BTN", "BLP")

    def test_styles(self):
        source = Image.new("RGBA", (90, 40), "orange")
        for style in STYLES:
            for size in (64, 128, 256):
                for kind in KINDS:
                    icon = render(source, kind, style, (size, size), glow=True, border=True)
                    self.assertEqual(icon.size, (size, size))
        for fmt in FORMATS:
            self.assertTrue(encode(icon, fmt))
