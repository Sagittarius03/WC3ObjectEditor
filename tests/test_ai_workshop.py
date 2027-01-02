import json
import os
import struct
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QDialog
from ui import workshop_setup as setup
from ui.workshop import WorkshopDialog


class WorkshopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, installed):
        editor = QDialog()
        editor.session = editor._save_task = editor._open_task = None
        editor._dirty = False
        for name in ("trigger_editor", "balance", "terrain", "files", "diagnostics"):
            setattr(editor, "act_" + name, QAction(editor))
        self.addCleanup(editor.close)
        states = {k: k in installed for k in setup.LABELS}
        fake = patch.object(setup, "components", return_value=states)
        fake.start()
        self.addCleanup(fake.stop)
        return WorkshopDialog(editor)

    def test_install_and_close(self):
        d = self.dialog([])
        self.assertEqual(d.pages.currentIndex(), 2)
        self.assertNotIn('gemma4:12b', d.keys())
        d.basic.setChecked(True)
        self.assertEqual(set(d.keys()), {'Assistant', 'Runtime'})
        self.assertTrue(d.close())

    def test_partial_install(self):
        d = self.dialog(['Assistant', 'Runtime'])
        self.assertEqual(d.pages.currentIndex(), 0)
        for action in ('winter', 'prepare', 'balance', 'duplicates'):
            self.assertTrue(setup.supports(action, d.states))
        d.controls['icons'].click()
        self.assertEqual(d.pages.currentIndex(), 2)
        self.assertTrue(d.close())

    def test_profile(self):
        profile = json.loads((setup.KIT/'north_all.json').read_bytes())
        objects = {o['id']: o for o in profile['objects']}
        self.assertEqual(len(objects), len(profile['objects']))
        units = {k: o['fields'] for k, o in objects.items() if o['table'] == 'w3u'}
        self.assertEqual(len(units), 172)
        for field in ('ides', 'umdl', 'unam'):
            self.assertEqual(len({u[field] for u in units.values() if u.get(field)}), len(units))
        heroes = [v['uhab'] for k,v in units.items() if k[0].isupper()]
        self.assertEqual(len(set(heroes)), 16)
        troops = [u['uabi'].split(',')[0] for u in units.values()
                  if not u.get('uhab') and not u['uabi'].startswith('Abd')]
        self.assertEqual(len(set(troops)), 119)
        self.assertTrue(all(objects[k]['table']=='w3a' for k in troops))
        reached = {profile['hall'], *profile['workers']}
        while True:
            old = reached.copy()
            for k in old:
                for field in ('ubui','utra','uupt','ures','uabi'):
                    for dest in objects[k]['fields'].get(field, '').split(','):
                        if dest in objects:
                            f = objects[dest]['fields']
                            deps = (f.get('ureq') or f.get('greq') or f.get('areq') or '').split(',')
                            if all(not dep or dep in old for dep in deps):
                                reached.add(dest)
            if reached == old:
                break
        self.assertEqual(set(objects), reached)
        with ZipFile(setup.KIT/'runerot.blp.zip') as z:
            self.assertEqual(len(set(z.namelist())), 2*len(units))
            self.assertEqual(len({z.read(n) for n in z.namelist()}), 2*len(units))
            for uid in units:
                btn, = [n for n in z.namelist() if n.startswith(f'BTNWorkshop_{uid}_')]
                for name in (btn, 'DIS'+btn):
                    data = z.read(name)
                    self.assertEqual(data[:4],b'BLP1')
                    self.assertEqual(struct.unpack_from('<II',data,12),(64,64))

    def test_brief(self):
        d = self.dialog(list(setup.LABELS))
        self.assertNotIn('runerot', d.controls)
        d.example(1)
        self.assertEqual(d.title_edit.text(), 'Тааль')
        self.assertEqual({k for k,v in d.steps.items() if v.isChecked()},
                         {'faction','all','icons','winter'})
        d.paths['reference'].setText('reference.w3x')
        self.assertTrue(d.steps['balance'].isChecked())
        d.steps['icons'].click()
        d.prompt.setPlainText('Создай фракцию и иконки')
        self.assertFalse(d.steps['icons'].isChecked())
        d.auto.setChecked(True)
        d.prompt.setPlainText('Зимний посёлок без иконок')
        self.assertEqual([k for k,v in d.steps.items() if v.isChecked()], ['winter'])

    def test_draft(self):
        from PySide6.QtWidgets import QMessageBox
        from tempfile import TemporaryDirectory
        d = self.dialog(list(setup.LABELS))
        with TemporaryDirectory() as folder:
            source = Path(folder)/'project.w3x'
            source.touch()
            d.paths['source'].setText(str(source))
            d.prompt.setPlainText('Проверь триггеры')
            with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes), \
                 patch.object(d,'run_map') as job:
                d.draft.click()
                action,path,data = job.call_args.args
                self.assertEqual(action,'draft')
                self.assertEqual(path,source.resolve())
                self.assertEqual(data['prompt'],'Проверь триггеры')

    def test_winter(self):
        from workshop.winter import plan,decorate
        from core.terrain import Placements, Terrain, Pathing, PATH_WALK
        from core.new_map import create_map
        from tempfile import TemporaryDirectory
        request = (setup.KIT/'Taal.txt').read_text(encoding='utf8')
        self.assertEqual(plan(request),{'дом':4,'фонарь':6,'костёр':2,'камень':7,'вершина':3})
        self.assertEqual(plan('2 дома без костров'),{'дом':2,'костёр':0})
        with self.assertRaises(ValueError):
            plan('99 домов')
        data = {}
        def capture(files, dest):
            data.update((k,v.read_bytes()) for k,v in files)
            dest.touch()
            return dest
        with TemporaryDirectory() as folder,patch('core.new_map.write_mpq',capture):
            create_map(Path(folder)/'empty.w3x','Test','L',96,96)
        result, layout = decorate(data,request)
        self.assertEqual(set(result),{'war3map.doo','war3map.wpm','war3map.w3e'})
        self.assertGreater(layout['y'],0)
        self.assertEqual(len(Placements(result['war3map.doo'],False).entries),19)
        terrain = Terrain(result['war3map.w3e'])
        path = Pathing(result['war3map.wpm'],terrain)
        self.assertIn('Nsnw',terrain.tiles)
        x,y = layout['x'],layout['y']
        self.assertGreater(terrain.height_at(x,y+640),terrain.height_at(x,y)+500)
        cx,cy = round((x-terrain.x)/32),round((y-terrain.y)/32)
        self.assertTrue(all(not path.cells[r*path.width+cx]&PATH_WALK for r in range(cy-24,cy+5)))
        path.cells[:] = bytes([PATH_WALK])*len(path.cells)
        data['war3map.wpm'] = path.encode()
        with self.assertRaisesRegex(ValueError,'площадки'):
            decorate(data,request)
