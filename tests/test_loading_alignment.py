import unittest
from unittest.mock import patch

from ui.loading_screen_editor import _LayoutHistory, _snap_axis, loading_preview_size, normalized_layout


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

    def test_preview_aspect_can_be_disabled_without_changing_the_saved_ratio(self):
        layout = normalized_layout({"preview_aspect": "2:1", "simulate_aspect": False})
        self.assertEqual(loading_preview_size(layout), (1280, 720))
        layout["simulate_aspect"] = True
        self.assertEqual(loading_preview_size(layout), (1440, 720))

    def test_history_coalesces_edits_and_drops_redo_after_diverging(self):
        history = _LayoutHistory({"text": ""})
        with patch("ui.loading_screen_editor.monotonic", return_value=1):
            history.record({"text": "a"}, "typing")
            history.record({"text": "ab"}, "typing")
        self.assertEqual(history.move(-1), {"text": ""})
        self.assertEqual(history.move(1), {"text": "ab"})
        self.assertEqual(history.move(-1), {"text": ""})
        history.record({"text": "c"}, "typing")
        self.assertIsNone(history.move(1))
