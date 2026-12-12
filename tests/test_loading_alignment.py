import unittest

from ui.loading_screen_editor import _snap_axis, normalized_layout


class LoadingScreenAlignmentTest(unittest.TestCase):
    def test_closest_guide_is_used_for_any_anchor(self):
        self.assertEqual(_snap_axis((99, 149, 199), (97, 150, 202), 6, (-10, 10)), (1, 150))

    def test_far_or_out_of_bounds_guides_are_ignored(self):
        self.assertEqual(_snap_axis((0, 20, 40), (-1, 47), 6, (0, 100)), (0, None))

    def test_extra_text_keeps_its_content_style_and_coordinates(self):
        layout = normalized_layout({
            "source": "map",
            "magnetic": False,
            "text_layers": [{"text": "Глава I\nЭвиал", "style": {"x": .25, "width": .5, "outline": 2}}],
        })
        self.assertEqual(layout["text_layers"][0]["text"], "Глава I\nЭвиал")
        self.assertEqual(layout["text_layers"][0]["style"]["x"], .25)
        self.assertEqual(layout["text_layers"][0]["style"]["outline"], 2)
        self.assertEqual(normalized_layout(layout), layout)
        self.assertFalse(layout["magnetic"])
