import unittest
from types import SimpleNamespace
from PySide6.QtCore import QPointF
from core.terrain import Placement
from ui.terrain_editor import TerrainEditorDialog, group_key


class GroupTests(unittest.TestCase):
    def test_pivot_and_scale_lock(self):
        a, b = Placement(bytearray(64), False), Placement(bytearray(64), True)
        a.set_transform(0, 2, 30, 0)
        b.set_transform(10, 2, 50, 45)
        group = [a, b]
        context = SimpleNamespace(
            selection=group,
            selected=a,
            groups=[{group_key(a), group_key(b)}],
            checkpoint=lambda: None,
            refresh_placements=lambda **kwargs: None,
            _editable_group=lambda: group,
            selected_marks=set(),
            selected_mark=None,
            marks={},
            selected_region=None,
            grouped=lambda: True,
        )
        gesture = TerrainEditorDialog.begin_object_gesture(context, None, rotate=True)
        for angle in (30, 90):
            TerrainEditorDialog.update_object_gesture(context, gesture, QPointF(), angle)
        self.assertEqual(a.xy, (5, -3))
        self.assertEqual(b.xy, (5, 7))
        self.assertAlmostEqual(b.angle, 135, places=4)
        TerrainEditorDialog.scale_object(context, 1)
        self.assertEqual(a.scales, (0, 0, 0))

    def test_axes_and_unit_height(self):
        from ui.terrain_editor import moved_height

        unit, prop = Placement(bytearray(64), True), Placement(bytearray(64), False)
        terrain = SimpleNamespace(height_at=lambda x, y: x * 3 + y)
        ctx = SimpleNamespace(_placement_kind=lambda _: "unit")
        axes = TerrainEditorDialog.available_axes
        self.assertEqual(axes(ctx, "move", [unit, prop]), [0, 1])
        self.assertEqual(axes(ctx, "move", [prop]), [0, 1, 2])
        self.assertEqual(axes(ctx, "rotate", [prop]), [2])
        self.assertEqual(axes(ctx, "scale", [prop, unit]), [])
        self.assertEqual(axes(ctx, "scale", [unit]), [0])
        self.assertEqual(moved_height(terrain, unit, (0, 0), (2, 3), 0), 0)
        self.assertEqual(moved_height(terrain, prop, (0, 0), (2, 3), 15), 24)
