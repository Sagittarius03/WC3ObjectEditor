"""Small winter outposts on classic W3E / WPM / DOO maps."""
import math
import re
import numpy as np
if __package__:
    from core.terrain import Terrain, Pathing, Placements, WATER, RAMP, BLIGHT, PATH_WALK, PATH_BUILD
else:
    from terrain import Terrain, Pathing, Placements, WATER, RAMP, BLIGHT, PATH_WALK, PATH_BUILD

# Doodad IDs and pathing widths from the classic editor metadata.
PROPS = {
    'дом': ('VSvb', 4, 3, [(-4,0), (4,0), (-4,-3), (4,-3), (-4,-6), (4,-6)]),
    'фонарь': ('LOlp', 2, 2, [(-1,-6),(1,-6),(-1,-3),(1,-3),(-1,0),(1,0),(-1,2),(1,2)]),
    'костёр': ('NOfp', 4, 1, [(-2.5,-1.5),(2.5,-4.5),(-2.5,-5.5)]),
    'камень': ('IRrs', 4, 10, [(-6,2),(-4,2.5),(-2,2.5),(2,2.5),(4,2),(6,2.5),
                                    (-6,-4),(6,-2),(-6,-1),(6,-6),(-6,-6),(6,0)]),
}
WORDS = {'дом':r'дом(?:а|ик\w*|ов|ами)?\b','фонарь':r'фонар\w*','костёр':r'кост[ер]\w*',
         'камень':r'кам(?:н\w*|ень)','вершина':r'(?:гор(?:ы|у|а|ных|ные|ами)?(?:\s+вершин\w*)?|вершин\w*)\b'}

def plan(text):
    text = text.casefold().replace('ё','е')
    values = {}
    for kind, pattern in WORDS.items():
        amount = re.search(r'\b(\d+)\s+(?:заснеженн\w+\s+)?'+pattern,text)
        if re.search(r'\b(?:без|не ставь|не добавляй|не делай)\s+'+pattern,text):
            values[kind] = 0
        elif amount:
            values[kind] = int(amount[1])
        elif re.search(r'\b'+pattern,text):
            values[kind] = {'дом':4,'фонарь':6,'костёр':2,'камень':7,'вершина':3}[kind]
    if not values:
        values = {'дом':4,'фонарь':6,'костёр':2,'камень':7,'вершина':3}
    for k,v in values.items():
        limit = 3 if k=='вершина' else len(PROPS[k][3])
        if v>limit:
            raise ValueError(f'Один посёлок вмещает до {limit} объектов типа «{k}». Уменьшите число в запросе.')
    if not sum(values.values()):
        raise ValueError('Задайте хотя бы один объект зимнего оформления.')
    return values

def site(t, path, props, units, text):
    # Reserve a continuous, dry, walkable square and an untouched perimeter.
    w, h = t.width-1,t.height-1
    if min(w,h)<32:
        raise ValueError('Для посёлка нужна карта от 32 × 32.')
    flags = np.frombuffer(t.points,dtype=np.uint8).reshape(h+1,w+1,7)
    bad = (flags[:,:,4] & (WATER|RAMP|BLIGHT)) != 0
    cliff = flags[:,:,6] & 15
    bad[1:,:] |= cliff[1:,:] != cliff[:-1,:]
    bad[:,1:] |= cliff[:,1:] != cliff[:,:-1]
    blocked = np.frombuffer(path.cells,dtype=np.uint8).reshape(h,4,w,4)
    bad[:h,:w] |= ((blocked & (PATH_WALK|PATH_BUILD)) != 0).any(axis=(1,3))
    for obj in props.entries + units.entries:
        x,y = obj.xy
        x,y = round((x-t.x)/128),round((y-t.y)/128)
        r = 7 if obj.rawcode in ('sloc','ngol','egol','ugol') else max(1,min(8,math.ceil(obj.scale*1.5)))
        if -r<=x<=w+r and -r<=y<=h+r:
            bad[max(y-r,0):y+r+1,max(x-r,0):x+r+1]=True
    total = np.pad(bad.astype(np.int32),((1,0),(1,0))).cumsum(0).cumsum(1)
    west,east,south,north = [bool(re.search(p,text.lower())) for p in
        ('на запад','на восток','на юг','на север')]
    aim = (w*(.5+.27*(east-west)),h*(.5+.27*(north-south)))
    choices = []
    for y in range(15,h-14):
        for x in range(15,w-14):
            if total[y+9,x+9]-total[y-8,x+9]-total[y+9,x-8]+total[y-8,x-8]:
                continue
            choices.append((math.dist((x,y),aim),x,y))
    for _,x,y in sorted(choices):
        heights=[t.elevation(x+i,y+j)[0] for i in range(-6,7) for j in range(-6,3)]
        if max(heights)-min(heights)<=320:
            return x,y
    raise ValueError('Нет свободной ровной площадки 17 × 17 вне стартов и воды. Попробуйте другую карту или отключите декор.')

def decorate(data, text):
    t = Terrain(data['war3map.w3e'])
    path = Pathing(data['war3map.wpm'],t)
    props = Placements(data['war3map.doo'],False)
    units = Placements(data['war3mapUnits.doo'],True)
    amounts = plan(text)
    cx,cy = site(t,path,props,units,text)
    snow = next((t.tiles.index(k) for k in ('Nsnw','Wsnw','Isnw') if k in t.tiles),None)
    if snow is None:
        snow=t.add_tile('Nsnw')
    stone = next((t.tiles.index(k) for k in ('Nsnr','Wrok','Nrck','Irbk') if k in t.tiles),snow)
    road = next((t.tiles.index(k) for k in ('Ndrd','Wdro','Idrt','Ldrt','Vdrt','Ndrt') if k in t.tiles),stone)
    peaks = [(0,5,535),(-4,4.5,390),(4,5,440)][:amounts.get('вершина',0)]
    for dx in range(-7,8):
        for dy in range(-7,8):
            x,y = cx+dx,cy+dy
            relief = max([0]+[height*max(0,1-((dx-a)**2+(dy-b)**2)/9)**2 for a,b,height in peaks])
            if relief:
                t.set_height(x,y,round(relief*4))
                if relief>85:
                    path.set_tile(x,y,PATH_BUILD|PATH_WALK,True)
            if abs(dx)+abs(dy)<=12 or relief:
                tile = stone if 80<relief<300 else snow
                if amounts.get('дом') and abs(dx)<=1 and dy<=1:
                    tile=road
                t.set_tile(x,y,tile)
    placed=[]
    for kind,(raw,width,variants,offsets) in PROPS.items():
        for j,(dx,dy) in enumerate(offsets[:amounts.get(kind,0)]):
            gx,gy = cx+dx,cy+dy
            if width==2:
                gx+=.25 if dx>0 else -.25
                gy+=.25
            x,y=t.x+gx*128,t.y+gy*128
            entry=props.add(raw,x,y,t.height_at(x,y),315 if dx<0 else 225,1,15)
            entry.variation=j%variants
            for yy in range(int(gy*4)-width//2,int(gy*4)+width//2):
                for xx in range(int(gx*4)-width//2,int(gx*4)+width//2):
                    path.cells[yy*path.width+xx] |= PATH_WALK|PATH_BUILD
            placed.append(dict(kind=kind,code=raw,x=x,y=y))
    result={'war3map.w3e':t.encode(),'war3map.wpm':path.encode(),'war3map.doo':props.encode()}
    check=Terrain(result['war3map.w3e'])
    Pathing(result['war3map.wpm'],check)
    check_props=Placements(result['war3map.doo'],False)
    if len(check_props.entries)!=len(props.entries):
        raise ValueError('Не удалось проверить размещение декораций.')
    return result,dict(x=t.x+cx*128,y=t.y+cy*128,counts=amounts,objects=placed)
