"""Exercise the W3E cliff layer independently of the displayed Z coordinate."""
import struct
import unittest

from core.terrain import (
    PATH_BUILD, PATH_FLOAT, PATH_FLY, PATH_WALK, RAMP, WATER, Pathing, Terrain,
)


class FlattenTests(unittest.TestCase):
    def setUp(self):
        header = (b"W3E!" + struct.pack("<Icii4siIIff", 11, b"L", 0, 1, b"Ldrt",
                                        0, 5, 5, 0., 0.))
        self.t = Terrain(header + struct.pack("<HHBBB", 8192, 8192, 0, 0, 0xf2) * 25)
        self.p = Pathing(struct.pack("<4sIII", b"MP3W", 0, 16, 16) + bytes([PATH_FLOAT])*256,
                         self.t)

    def flatten(self, vertices, target=(8192, 2), *, margins=(0, 0, 0, 0), flags=0, stroke=None):
        self.t.flatten(vertices, target, self.p, water_offset=-.7, tile_flags=[flags],
                       margins=margins, stroke=stroke)

    def test_old_compensated_pond_is_flat_in_game_too(self):
        # The old brush wrote 9216 at layer 0. This displays at Z=0, but the
        # game still builds a two-level cliff around it.
        p = self.t.offset(2, 2)
        struct.pack_into("<HHBBB", self.t.points, p, 9216, 0x6000,
                         WATER | RAMP | 0x20, 0x47, 0x10)
        self.assertEqual(self.t.height_at(256, 256), 0)
        for x, y, mask in [(1, 1, 202), (1, 2, 10), (2, 1, 8), (2, 2, 202)]:
            self.p.set_tile(x, y, 255, False)
            self.p.set_tile(x, y, mask, True)
        self.flatten([(2, 2)])
        reopened = Terrain(self.t.encode())
        self.assertEqual(reopened.elevation(2, 2), (8192, 2))
        self.assertEqual(struct.unpack_from("<HBBB", reopened.points, p+2),
                         (0x6000, 0x20, 0x47, 0x12))
        self.assertEqual(set(Pathing(self.p.encode(), reopened).cells), {PATH_FLOAT})

    def test_first_point_height_and_layer_persist_across_dabs(self):
        self.t.set_height(0, 0, 31)
        self.t.points[6] = 0xf4
        target = self.t.elevation(0, 0)
        stroke = {}
        for x in range(5):
            self.flatten([(x, y) for y in range(5)], target, stroke=stroke)
        self.assertEqual({self.t.elevation(x, y) for x in range(5) for y in range(5)}, {target})
        self.assertEqual(self.t.height_at(300, 100), 263.75)
        self.assertEqual(set(self.p.cells), {PATH_FLOAT})

    def test_dab_edges_do_not_erase_hand_painted_paths(self):
        stroke = {}
        self.p.cells[0] |= PATH_WALK
        self.p.cells[1] |= PATH_FLY
        self.p.cells[2] |= PATH_BUILD
        before = self.p.encode()
        self.flatten([(0, 0)], (8192, 3), stroke=stroke)
        self.assertTrue(all(cell & PATH_WALK for cell in self.p.tile_bytes(0, 0)))
        self.flatten([(1, 0), (0, 1), (1, 1)], (8192, 3), stroke=stroke)
        self.assertEqual(self.p.tile_bytes(0, 0)[:4], before[16:20])
        self.assertEqual(self.p.tile_bytes(3, 3), bytes([PATH_FLOAT])*16)

    def test_preserve_wet_floor_and_map_boundary(self):
        p = self.t.offset(1, 1)
        self.t.points[p+4] |= WATER
        self.t.points[p+6] = 0x10
        self.p.cells[:] = bytes([PATH_BUILD | PATH_WALK])*256
        self.p.set_tile(0, 0, 206, True)
        self.p.cells[4*16+4] |= PATH_FLY
        self.flatten([(1, 1)], (8192, 1), margins=(1, 0, 1, 0))
        self.assertTrue(self.t.points[p+4] & WATER)
        self.flatten([(1, 1)], margins=(1, 0, 1, 0), flags=PATH_BUILD)
        self.assertFalse(self.t.points[p+4] & WATER)
        self.assertEqual(set(self.p.tile_bytes(0, 0)), {206})
        self.assertEqual(self.p.tile_bytes(1, 1)[0], PATH_FLOAT | PATH_BUILD | PATH_FLY)
        self.assertEqual(self.p.tile_bytes(1, 1)[1], PATH_FLOAT | PATH_BUILD)

    def test_ramp_removal_does_not_open_a_remaining_cliff(self):
        p = self.t.offset(1, 1)
        self.t.points[p+4] |= RAMP
        self.t.points[self.t.offset(2, 2)+6] = 1
        self.flatten([(1, 1)])
        self.assertTrue(all(v & PATH_WALK for v in self.p.tile_bytes(1, 1)))
        self.assertEqual(self.t.elevation(2, 2), (8192, 1))
        self.assertEqual(set(self.p.tile_bytes(0, 0)), {PATH_FLOAT})
