from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from core.balance_arena import template
from core.map_to_db import parse_w3i, WtsResolver
from core.mpq import open_mpyq_archive
from core.new_map import create_map, LANDSCAPES
from core.scenario import update_scenario_script
from core.terrain import Terrain, Pathing, Placements, WATER
from core.terrain_section import Section, cells
from core.trigger_project import TriggerProject


class CreationTests(unittest.TestCase):
    def test_themes_and_scenario(self):
        with TemporaryDirectory() as folder:
            for key in LANDSCAPES:
                with self.subTest(tileset=key):
                    path = Path(folder)/(key+".w3x")
                    create_map(path, 'Тест "1"', key, 64, 96)
                    self.assertEqual(path.read_bytes()[:4], b'HM3W')
                    with open_mpyq_archive(path) as archive:
                        read = archive.read_file
                        t = Terrain(read('war3map.w3e'))
                        self.assertEqual((t.width,t.height,t.main), (65,97,key.encode()))
                        self.assertEqual(t.tiles[t.tile(10,10)], LANDSCAPES[key][-1])
                        self.assertEqual(Pathing(read('war3map.wpm'), t).width, 256)
                        parsed = parse_w3i(read('war3map.w3i'), WtsResolver({}))
                        self.assertEqual(parsed['info']['tileset'],key)
                        self.assertEqual(parsed['info']['width'],48)
                        self.assertEqual(parsed['info']['name'],'Тест "1"')
                        self.assertEqual(Placements(read('war3mapUnits.doo'),True).entries[0].rawcode,'sloc')
                        self.assertFalse(Placements(read('war3map.doo'),False).entries)
                        parsed['players'][0]['start_x'] = 128
                        updated = update_scenario_script(read('war3map.j'),parsed)
                        self.assertIn(b'DefineStartLocation(0, 128.0000', updated)

    def test_new_map_has_editable_script(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/"example.w3x"
            create_map(path, "Test", "N", 96, 128)
            with open_mpyq_archive(path) as archive:
                for name in ("war3map.j", "war3map.wtg", "war3map.wct"):
                    (root/name).write_bytes(archive.read_file(name))
            project = TriggerProject(root, root/"war3map.j", work_dir=root)
            self.assertFalse(project.error)
            self.assertTrue(project.structured)
            script, _ = project.assemble({})
            self.assertIn("call InitCustomPlayerSlots()", script)
            self.assertIn("function InitCustomPlayerSlots", script)

    def test_no_overwrite(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'test.w3x'
            path.write_bytes(b'original')
            with self.assertRaises(FileExistsError):
                create_map(path, 'Test', 'L', 32, 32)
            self.assertEqual(path.read_bytes(), b'original')


class SectionTests(unittest.TestCase):
    def setUp(self):
        files = template()
        self.t = t = Terrain(files['war3map.w3e'])
        self.p = p = Pathing(files['war3map.wpm'],t)
        self.u = u = Placements(files['war3mapUnits.doo'],True)
        self.d = d = Placements(files['war3map.doo'],False)
        u.add('hfoo',32,64,0,30,1,0)
        d.add('LTlt',100,200,4,45,1.3,15)
        t.set_tile(64,64,0)
        t.set_height(64,64,64)
        t.set_flag(64,64,WATER,True)
        cells(p)[256,257] = 18
        self.sample = Section.capture(t,p,u.entries+d.entries,64,64,3,2)

    def test_round_trip_and_rotation(self):
        s = Section.decode(self.sample.encode())
        self.assertEqual(len(s.objects),2)
        result,path,added = s.paste(self.t,self.p,64,64,1,False,True,True,self.u,self.d)
        self.assertEqual(result.tile(66,64),0)
        self.assertEqual(result.elevation(66,64),(8256,2))
        self.assertTrue(result.points[result.offset(66,64)+4]&WATER)
        self.assertEqual(cells(path)[257,263],18)
        unit = next(o for o in added if o.unit_file)
        self.assertEqual(unit.xy,(192,32))
        self.assertAlmostEqual(unit.angle,120,4)
        self.assertEqual(unit.id,4)
        self.assertEqual(self.t.tile(66,64),2)

    def test_mirror_and_remap(self):
        self.t.tiles.reverse()
        t,p,added = self.sample.paste(self.t,self.p,64,64,0,True,True,False,self.u,None)
        self.assertEqual(t.tiles[t.tile(67,64)],'Ldrt')
        self.assertEqual(p.encode(),self.p.encode())
        self.assertEqual(len(added),1)
        self.assertEqual(added[0].xy,(352,64))
        self.assertAlmostEqual(added[0].angle,150,4)

    def test_pending_tilt_survives_export_and_paste(self):
        self.sample.objects[1].tilt = (-27.5, 13.)
        data = self.sample.encode()
        self.assertEqual(data[:4], b"W3S2")
        section = Section.decode(data)
        _,_,added = section.paste(self.t,self.p,64,64,1,False,True,True,None,self.d)
        self.assertEqual(added[0].tilt,(-27.5,13.))
        with self.assertRaises(ValueError):
            Section.decode(data[:-2])

    def test_reject_invalid_inputs(self):
        with self.assertRaises(ValueError):
            Section.decode(self.sample.encode()[:-1])
        with self.assertRaises(ValueError):
            self.sample.paste(self.t,self.p,127,0,0,False,True,True,None,None)
