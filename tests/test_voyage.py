import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from core.campaign_assets import asset,catalogue,compact,slk_index,with_library
from core.mpq_writer import write_mpq
from core.mpq import open_mpyq_archive
from core.release_optimizer import write_import_table,read_import_table
from core.voice_dialogue import signature
from core.voice_studio import Voice,dialogue
from workshop.saga_story import read_book,chapters,selected_takes
from workshop.screenplay import repetitions,scene_context
from workshop.saga_cast import BUILDINGS,RECRUITS


class VoyageTests(unittest.TestCase):
    def test_pause_reuse(self):
        voice=Voice('Грида','ru_ekaterina')
        spoken=dialogue("[Грида] Где Тор? {пауза 1,25}",voice,[voice])[0]
        self.assertEqual(spoken["text"],"Где Тор?")
        self.assertEqual(spoken["pause_ms"],1250)
        self.assertEqual(signature(spoken),signature(voice.task("Где Тор?")))
        for value in ["61","-5","не знаю","120"]:
            with self.assertRaises(ValueError):dialogue("Эй! {пауза "+value+"}",voice,[voice])

    def test_scene_continuity(self):
        book=read_book()
        self.assertEqual(len(chapters(book)),12)
        ctx=scene_context(book,3,0)
        self.assertIn(book[2]['after'],ctx)
        self.assertIn(book[4]['before'],ctx)
        self.assertIn(book[2]['scenes'][2].splitlines()[-1],ctx)
        for chapter in book:
            for section in chapter['scenes']:
                self.assertFalse(list(repetitions(section)))
        self.assertTrue(list(repetitions("[А] Если он жив, он пришёл сюда за нами. Его имя здесь не имеет значения.\n[Б] Если он жив, он пришёл сюда за нами. Его имя здесь не имеет значения.")))
        book[1]['scenes'][0]+="\n[Вейд] Опоздали."
        with self.assertRaises(ValueError):chapters(book)

    def test_voice_variant_follows_text(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            (root/'Voice').mkdir()
            a=dict(engine='clone',text='Закрой ворота.',role='Грида',seed=1)
            b=dict(a,text='Открой ворота.')
            (root/'Voice/choices.json').write_text(json.dumps({signature(a):5}),encoding='utf8')
            result=selected_takes(root,[[b,a]])
            self.assertEqual([row['seed'] for row in result[0]],[1,5])

    def test_economy(self):
        self.assertIn('z096',BUILDINGS['or01'][-1])
        self.assertIn('z093',BUILDINGS['or05'][-1])
        gold=sum(BUILDINGS[b][1] for b in ['or07','or07','or05'])+3*RECRUITS['z093'][1]
        self.assertLessEqual(gold,630)

    def test_campaign_optimisation(self):
        for path in ['war3map.w3u','Voice\\clip.wav','Units\\data.slk','war3mapMap.blp','..\\a.mdx','a/b.mdx']:
            self.assertFalse(asset(path))
        with TemporaryDirectory() as d:
            root=Path(d)
            shared=root/'shared'
            shared.write_bytes(random.Random(18).randbytes(1024*64))
            maps=[]
            for i in (1,2):
                local=root/f'local{i}'
                local.write_bytes(bytes([i])*128)
                rows=[(13,r'Winter\camp.mdx'),(13,'banner.blp'),(13,r'Voice\a.wav')]
                write_import_table(root/'imp',1,rows)
                path=root/f'chap{i}.w3x'
                write_mpq([('war3map.imp',root/'imp'),(r'Winter\camp.mdx',shared),
                           ('banner.blp',local),(r'Voice\a.wav',shared),('war3map.j',local)],path)
                maps.append((path.name,path))
            output=write_mpq(maps,root/'Original.w3n')
            self.assertEqual(compact(output,lambda _:None),1)
            self.assertEqual(len(catalogue(output)),1)
            self.assertIn(b'camp.mdx',slk_index(catalogue(output)))
            self.assertEqual(compact(output,lambda _:None),0)
            with open_mpyq_archive(output) as ar:
                self.assertEqual(ar.read_file(r'Winter\camp.mdx'),shared.read_bytes())
                for i,(key,file) in enumerate(maps,1):
                    copy=root/'check'
                    copy.write_bytes(ar.read_file(key))
                    with open_mpyq_archive(copy) as chapter:
                        self.assertFalse(chapter.get_hash_table_entry(r'Winter\camp.mdx'))
                        self.assertEqual(chapter.read_file('banner.blp'),bytes([i])*128)
                        self.assertEqual(chapter.read_file(r'Voice\a.wav'),shared.read_bytes())
                        (root/'imp').write_bytes(chapter.read_file('war3map.imp'))
                        self.assertEqual(read_import_table(root/'imp')[1],rows[1:])
            self.assertEqual(with_library(root/'A.work/extracted',[]),[])
            (root/'Campaign.json').write_text('{}')
            self.assertEqual(with_library(root/'A.work/extracted',[]),[output])

