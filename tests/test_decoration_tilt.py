from pathlib import Path
import math
import shutil
import struct
import tempfile
import unittest

from core.db_to_map import build_object_file
from core.decoration_tilt import TiltPlan, angles_for, variants
from core.map_to_db import parse_object_file, WtsResolver
from core.object_db import ObjectDB
from core.placement_script import synchronize_placements
from core.terrain import Placements


class TiltTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))/"war3map.db"
        shutil.copyfile(Path(__file__).resolve().parents[1]/"wc3_metadata.db", path)
        self.db = self.enterContext(ObjectDB(path))
        self.deco = Placements(struct.pack("<4sIII", b"W3do",8,11,0)+bytes(8),False)

    def add(self, code="LRrk", tilt=(15.,-20.5)):
        e = self.deco.add(code,len(self.deco.entries)*128,0,0,90,1,15)
        e.tilt = tilt
        return e

    def apply(self, kind="doodad"):
        plan = TiltPlan(self.db,self.deco,lambda _:kind)
        with self.db._db:
            plan.write()
        self.deco = plan.decorations
        return [e.rawcode for e in self.deco.entries]

    def test_shared_across_placements_saves_and_folder_moves(self):
        self.add()
        self.add(tilt=(15.01,-20.5))
        self.add(tilt=None)
        first,second,original = self.apply()
        self.assertEqual(first,second)
        self.assertEqual(original,"LRrk")
        self.db.set_folder("doodad",first,"Камни")
        self.db.close()
        self.db.connect()
        self.add()
        self.assertEqual(self.apply()[-1], first)
        self.assertEqual(len(list(variants(self.db))),1)
        self.deco.entries[0].tilt = (0,0)
        self.assertEqual(self.apply()[:2], ["LRrk",first])
        self.assertEqual(angles_for(self.db,"doodad",first),(15,-20.5))
        self.assertEqual(len(list(variants(self.db))),1)

    def test_variant_of_custom_type_and_return_to_prior_pair(self):
        self.db.create_object("doodad","LRrk","A001")
        self.db.set_field("doodad","A001","dmap",-math.pi/2)
        self.add("A001")
        self.add("LRrk")
        a,b = self.apply()
        self.assertNotEqual(a,b)
        self.deco.entries[0].tilt=(35,10)
        c = self.apply()[0]
        self.assertNotIn(c,(a,b))
        self.deco.entries[0].tilt=(15,-20.5)
        self.assertEqual(self.apply()[0],a)
        self.deco.entries[0].tilt=(90,0)
        self.assertEqual(self.apply()[0],"A001")
        data = build_object_file(self.db._db,"w3d","doodad")
        objects = parse_object_file(data,"w3d",WtsResolver({}))["custom"]
        variant = next(o for o in objects if o["object_id"]==a)
        self.assertEqual(variant["origin_id"],"LRrk")
        self.assertEqual(len(variant["fields"]),2)
        self.assertEqual(len(list(variants(self.db))),3)

    def test_rollback_and_manual_changes(self):
        self.add()
        plan = TiltPlan(self.db,self.deco,lambda _:"doodad")
        with self.assertRaises(ValueError), self.db._db:
            plan.write()
            raise ValueError("cancel")
        self.assertEqual(list(variants(self.db)),[])
        self.assertEqual(self.deco.entries[0].rawcode,"LRrk")
        a = self.apply()[0]
        self.db.set_field("doodad",a,"dnam","Камень",value_type=3)
        self.add()
        self.assertNotEqual(self.apply()[1],a)

    def test_destructable_script_keeps_handle(self):
        self.add("LTlt")
        old = self.deco.entries
        target = self.apply("destructable")[0]
        script = b"""function CreateAllDestructables takes nothing returns nothing
    set gg_dest_LTlt_0000 = CreateDestructable('LTlt', 0, 0, 90, 1, 0)
endfunction
"""
        patched,_ = synchronize_placements(script,None,[],[],decorations=(old,self.deco.entries))
        self.assertIn(f"gg_dest_LTlt_0000 = CreateDestructable('{target}'".encode(),patched)
        data = build_object_file(self.db._db,"w3b","destructable")
        fields = parse_object_file(data,"w3b",WtsResolver({}))["custom"][0]["fields"]
        self.assertEqual({r["field_id"] for r in fields},{"bmap","bmar"})
        self.assertTrue(all(r["value_real"]<0 for r in fields))
