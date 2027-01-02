import unittest
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from core.campaign import info
from core.campaign_archive import descriptor
from core.director import Campaign,Chapter,load_project,dump_project
from core.scene_map import Camera,append_camera,move_camera,read_w3c
from workshop.model_traits import has_halo,identity
from workshop.saga_story import STORY,CAST,scenes
from workshop.saga_land import NAMES,ROUTES,LAYOUT


class TwelveTests(unittest.TestCase):
    def test_w3n_and_relative_source(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            chapters=[Chapter("Одиночная"),Chapter("Перевал",root/"1.w3x",member="Snow\\Map.w3x")]
            campaign=Campaign("Кампания",container=str((root/"Original.w3n").resolve()),automatic=False)
            doc=root/"test.json"
            doc.write_text(dump_project(chapters,root,campaign),encoding="utf8")
            self.assertEqual(load_project(doc,with_campaign=True),(chapters,campaign))
            raw=info(campaign,chapters[1:],[chapters[1].member])
            meta,_,rows,_=descriptor(raw)
            self.assertEqual(meta[0],campaign.title)
            self.assertEqual(rows[0][2:],("Перевал",chapters[1].member))
            with self.assertRaises(ValueError):
                descriptor(info(campaign,chapters[1:],["..\\fake.w3x"]))

    def test_move_only_selected_lens(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            lens=Camera(0,10,110,180,325,1400,0,70,6000)
            other=Camera(300,-100,0,90,340,760,0,50,5000)
            path=root/"war3map.w3c"
            data=append_camera(append_camera(None,"Ракурс",lens),"Вторая",lens)
            path.write_bytes(data)
            session=SimpleNamespace(extracted_dir=root,write_map_files=lambda change:path.write_bytes(change[path.name]))
            move_camera(session,"Вторая",other)
            self.assertEqual(read_w3c(path.read_bytes()),{"Ракурс":lens,"Вторая":other})
            move_camera(session,"Вторая",lens)
            self.assertEqual(path.read_bytes(),data)

    def test_halo_and_gender(self):
        glow=b'MDLX'+b'TEXS'+pack('<II',268,2)+bytes(264)
        self.assertFalse(has_halo(glow))
        self.assertTrue(has_halo(glow+b'SEQS'+pack('<I',132)+b'Dissipate'+bytes(123)))
        self.assertEqual(identity(r"Units\WinterMage1.5.mdx")[0],"Sorceress")
        self.assertEqual(identity("Hero_Grida3.mdx")[0],"Jaina")

    def test_story(self):
        self.assertEqual(len(STORY),12)
        profiles,parts=scenes()
        self.assertEqual(len(parts),36)
        self.assertGreaterEqual(sum(map(len,parts)),240)
        for idx,(row,route,names,layout) in enumerate(zip(STORY,ROUTES,NAMES,LAYOUT,strict=True)):
            self.assertEqual(len(route),len(names))
            speakers={l["role"] for p in parts[3*idx:3*idx+3] for l in p}
            self.assertEqual(speakers,set(CAST) if layout==5 else {"Грида",row[1]})

