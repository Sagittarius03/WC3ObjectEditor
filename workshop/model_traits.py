"""Use MDX material assignments, animation tracks and filenames as separate signals."""
import re
from pathlib import PureWindowsPath
from struct import unpack_from,iter_unpack,error


def records(data,start=0):
    while start+4<=len(data):
        size=unpack_from('<I',data,start)[0]
        if size<4 or start+size>len(data):return
        yield data[start:start+size]
        start+=size


def has_halo(raw):
    if raw[:4]!=b'MDLX':return False
    chunks={}
    pos=4
    while pos+8<=len(raw):
        tag,size=unpack_from('<4sI',raw,pos)
        pos+=8
        if pos+size>len(raw):return False
        chunks[tag]=raw[pos:pos+size]
        pos+=size
    tex=chunks.get(b'TEXS',b'')
    glow={i//268 for i in range(0,len(tex)-267,268)
          if unpack_from('<I',tex,i)[0]==2 or b'heroglow' in tex[i:i+268].lower()}
    if not glow:return False
    if b'dissipate' in chunks.get(b'SEQS',b'').lower():return True
    # Some authors put the glow into the same mesh as the axe or horns.
    try:
        mats=set()
        for j,mt in enumerate(records(chunks.get(b'MTLS',b''))):
            if b'LAYS' not in mt:continue
            for layer in records(mt,mt.index(b'LAYS')+8):
                if unpack_from('<I',layer,12)[0] in glow:mats.add(j)
        for ge in records(chunks.get(b'GEOS',b'')):
            k=ge.index(b'MATS')+4
            mid=unpack_from('<I',ge,k+4+4*unpack_from('<I',ge,k)[0])[0]
            if mid not in mats:continue
            k=ge.index(b'VRTX')+4
            n=unpack_from('<I',ge,k)[0]
            if n>200000 or k+4+12*n>len(ge):continue
            floor=[(x,y) for x,y,z in iter_unpack('<fff',ge[k+4:k+4+12*n]) if -28<z<36]
            if floor and all(min(axis)<-74 and max(axis)>74 for axis in zip(*floor)):return True
    except (error,ValueError):return False
    return False


def identity(model):
    stem=re.sub('[^a-z]','',PureWindowsPath(model).stem.lower())
    for pattern,voice,face in [
        ('wintermage','Sorceress','young woman ice sorceress, glowing blue eyes, long blonde hair, white collar, blue gemstone, raven staff'),
        ('grida','Jaina','woman warrior with an engraved black winged helmet, black feather mantle, steel cheek guards'),
        ('femaletauren|taurenwoman','Tyrande','female bovine warrior, brown fur, wide horns, two braids, turquoise bindings'),
        ('huntress|blademistress|herowarden','Huntress','female warrior with a dark hood, sharp eyes and painted cheekbones'),
        ('sylvan|archerwoman','Archer','female elven archer, hooded, determined eyes'),
        ('sorceress|aegwynn|morphgirl|priestess|female','Sorceress','woman spellcaster, luminous eyes, close up, clean face'),
    ]:
        if re.search(pattern,stem):return voice,face
    return None,None


def apply_traits(project,archive,roster):
    units=[o for o in project['objects'] if o['table']=='w3u']
    taken={o['id'] for o in project['objects']}
    renamed={}
    skills={o['fields'].get('uhab','') for o in units}
    for obj in units:
        f=obj['fields']
        path=f.get('umdl','')
        if not path or not archive.exists(path):continue
        sound,_=identity(path)
        if sound:f['usnd']=sound
        if obj['id'][0].isupper() or not has_halo(archive.read(path)):continue
        if obj['base'] in ('opeo','hpea') or f.get('ubui'):continue
        code=next('Y%03d'%n for n in range(1,1000) if 'Y%03d'%n not in taken)
        taken.add(code)
        renamed[obj['id']]=code
        caster=bool(re.search('mage|priest|shaman|druid|wizard',path,re.I))
        obj.update(id=code,base='Hamg' if caster else 'Otch')
        obj.setdefault('focus',path)
        f.update(upro=f['unam'],upru=1,urva='or04',udty='hero',ua1t='hero',
                 uabi=','.join(dict.fromkeys(['AInv',*filter(None,f.get('uabi','').split(','))])))
        f['uhpm']=max(100,int(f.get('uhpm',500))-375)
        roster.hero_skills(obj,skills)
    for obj in project['objects']:
        for k,v in obj['fields'].items():
            if isinstance(v,str) and k in ('utra','ubui','ureq','uupt','udep','urva','usei','usui','umki','greq'):
                obj['fields'][k]=','.join(renamed.get(x,x) for x in v.split(','))
    return renamed

