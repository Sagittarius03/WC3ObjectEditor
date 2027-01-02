"""Checks for camera capture and the editable scene list inside a W3X."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from core.scene_map import Camera, append_camera, read_w3c, read_montages, store_camera


class ScenePackageTests(unittest.TestCase):
    cam = Camera(123, 445, 36, 70, 310, 875, 2, 55, 4900)

    def test_classic_and_extended_records(self):
        base = append_camera(None, 'У входа', self.cam)
        for old in (base, base[:48]+bytes(12)+base[48:]):
            new = append_camera(old, 'Высота', self.cam)
            self.assertEqual(old[8:],new[8:len(old)])
            self.assertEqual(read_w3c(new), {'У входа':self.cam,'Высота':self.cam})
            with self.assertRaises(ValueError):
                append_camera(old, 'У ВХОДА', self.cam)
        with self.assertRaises(ValueError):
            append_camera(base[:-3], 'Другая', self.cam)

    def test_no_replacement_on_name_collision(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'war3map.j').write_text('call CameraSetupSetDestPosition(gg_cam_Sea_Ice, 10., 20., 0.)')
            session=SimpleNamespace(extracted_dir=root)
            with self.assertRaises(ValueError):
                store_camera(session,'Sea Ice',self.cam)

    def test_portable_tracks_and_unsafe_file(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'Voice.wav').touch()
            role='Кормчий'
            actor='gg_unit_hfoo_0012'
            clip=dict(role=role,file='Voice.wav',text='К маяку!',pause=420)
            raw=dict(title='Устье',clips=[clip],actors={role:[actor,'']},
                     looks=[[None,'head']],keys=[dict(time=0,kind='preset',value='У входа')])
            path=root/'Scenes.json'
            path.write_text(json.dumps([raw]),encoding='utf8')
            tasks,paths,draft=read_montages(root)['Устье']
            self.assertEqual(paths,[(root/'Voice.wav').resolve()])
            self.assertEqual(draft['pauses'],[420])
            self.assertEqual(tasks[0]['role'],role)
            for invalid in ('../Voice.wav','bad:voice.wav','missing.wav'):
                clip['file']=invalid
                path.write_text(json.dumps([raw]),encoding='utf8')
                with self.assertRaises(ValueError):
                    read_montages(root)

