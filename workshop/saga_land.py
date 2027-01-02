"""Snow roads, fjords, marked regions and winter-only set dressing for the saga."""
import math
from random import Random
from struct import pack_into
from collections import deque
from core.terrain import Terrain, Pathing, Placements, PATH_WALK, PATH_BUILD, WATER
from core.regions import MapRegion, write_regions
from core.terrain_minimap import minimap_blp, decoration_overlay

ROUTES = [
    [(-29,-26),(-19,0),(4,-9),(22,17)],
    [(25,-27),(4,-16),(-18,-5),(-19,23)],
    [(0,-3),(-26,14),(3,30),(27,7)],
    [(-26,21),(-18,-12),(8,-22),(24,9)],
    [(-27,-22),(-23,12),(1,-7),(22,4),(4,21)],
    [(-27,-23),(-20,12),(5,-4),(26,12)],
    [(2,-4),(-26,2),(1,20),(29,5)],
    [(26,-25),(7,-12),(-21,-15),(-18,15)],
    [(-29,10),(-9,-12),(16,-16),(27,15)],
    [(20,-29),(25,-5),(1,9),(-20,-9),(-26,20)],
    [(-2,-8),(-28,-13),(-18,18),(22,12)],
    [(0,-28),(-24,-3),(24,-3),(0,10),(0,22)],
]
NAMES = [
    ['Стоянка людей Рун','Низовой огонь','Кряж ворона','Дымный перевал'],
    ['Разбитые нарты','Синий лёд','След стрелы','Зубчатая переправа'],
    ['Камень сердец','Западный склон','Дальний склон','Восточный склон'],
    ['Подкоп Медуна','Надзиратель','Клеть охотников','Клеть кузнецов'],
    ['Устье','Кит','Клык','Глаз','Верфь Сива'],
    ['След волокуши','Нижний лес','Смоляная яма','Брёвна у спуска'],
    ['Стоянка тауриенов','Западный лазарет','Хлебный склад','Восточный лагерь'],
    ['Пустой двор','Дозор у моста','Дом сборщиков','Кузнечная стража'],
    ['Зимняя верфь','Узкая гряда','След Урма','Привал у воды'],
    ['Ночной причал','Первый ложный огонь','Второй ложный огонь','Утёс','Северный причал'],
    ['Дом схода','Тропа топоров','Ущелье рога','Лагерь стрелков'],
    ['Последняя верфь','Западная цепь','Восточная цепь','Ставка Вейда','Сходни'],
]
VAR={'NTtw':10,'IRrs':10,'IRgc':10,'IRic':4,'IRcy':9,'IOob':3,'IOpr':3,'NRic':10,'NRrk':10,'NObo':10,
     'NSrb':3,'NObc':2,'NOtb':3,'NPth':7,'NRfs':2}
HAVENS=[(7,14),(-3,11),(-14,-16),(6,2),(12,-22)]
LAYOUT=(0,1,2,3,4,0,2,3,1,4,2,5)

def world(n):
    return [(128*x,128*y) for x,y in ROUTES[n]]

def segment(pt,a,b):
    x,y=pt
    dx,dy=b[0]-a[0],b[1]-a[1]
    f=max(0,min(1,((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy)))
    return math.hypot(x-a[0]-dx*f,y-a[1]-dy*f)

def connected(path, points):
    # Check a corridor of at least three cells, including the whole escort path.
    start,*goals=[(int(48+x),int(48+y)) for x,y in points]
    queue=deque([start])
    seen={start}
    while queue:
        x,y=queue.popleft()
        for p in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
            if p in seen or not all(9<=v<87 for v in p):continue
            if any(v&PATH_WALK for v in path.tile_bytes(*p)):continue
            seen.add(p)
            queue.append(p)
    if not all(p in seen for p in goals):
        raise ValueError('Нет маршрута к цели')

def paint(data,n):
    t=Terrain(data['war3map.w3e'])
    path=Pathing(data['war3map.wpm'],t)
    props=Placements(data['war3map.doo'],False)
    rnd=Random(9187+37*n)
    kind=LAYOUT[n]
    sites=ROUTES[n]
    edges={2:[(0,1),(0,2),(0,3)],
           4:[(0,1),(0,2),(1,2),(1,4),(2,3),(3,4)],
           5:[(0,1),(0,2),(1,3),(2,3),(3,4),(0,3)]}.get(kind,[(0,1),(1,2),(2,3)])
    if n<5:
        sites = [*sites, HAVENS[n]]
        edges = [*edges, ((0 if n==2 else 2),len(sites)-1)]
    if n==6:edges.extend([(1,2),(2,3)])
    if n==7:edges.extend([(0,3),(0,2)])
    if n==3:edges.append((1,3))
    def camp(x,y):
        return n in (0,2,5,10,11) and max(abs(x-sites[0][0]),abs(y-sites[0][1]))<=10
    def road(x,y):
        return min(segment((x,y),sites[a],sites[b]) for a,b in edges)
    def town(x,y):
        return min(math.dist((x,y),pt) for pt in sites)
    def coast(x):
        return (28 if n>=4 else 43)+1.4*math.sin(.26*x+n)+math.sin(.63*x)
    ridges=[(rnd.uniform(-47,47),rnd.uniform(-47,47),rnd.uniform(4,11),rnd.uniform(270,850)) for _ in range(95)]
    rgb=bytearray(96*96*3)
    for i in range(97):
        for j in range(97):
            x,y=i-48,j-48
            d,r=road(x,y),town(x,y)
            noise=math.sin(x*.42+y*.31)+math.cos(.7*y-.07*x+n)+.4*math.cos(.7*x)
            sea=y-coast(x)
            h=max((z*(1-((x-a)**2+(y-b)**2)/w**2)**2 for a,b,w,z in ridges
                   if (x-a)**2+(y-b)**2<w*w),default=0)
            h=(h+23*noise+42)*min(1,max(0,(d-4)/5),max(0,(r-6)/4))
            h=h*max(0,min(1,(-sea-1)/4))-min(300,max(0,(sea+1)*120))
            if camp(x,y):
                h=0
                path.set_tile(i,j,PATH_WALK|PATH_BUILD,False)
            tile='Nsnw'
            if d < 1.8+.32*noise:tile='Nice' if kind in (1,4) or r<3 else 'Nsnr'
            elif h>310 or noise < -1.55:tile='Nsnr'
            elif sea>-2 or (noise>1.85 and h<110):tile='Nice'
            t.set_tile(i,j,t.tiles.index(tile))
            t.set_height(i,j,round(4*h))
            if sea>-.8:
                t.set_flag(i,j,WATER,True)
                pack_into('<H',t.points,t.offset(i,j)+2,8192+320)
            if h>153 or sea>-.95 or max(abs(x),abs(y))>39:
                path.set_tile(i,j,PATH_WALK|PATH_BUILD,True)
            if i<96 and j<96:
                base=(38,77,105) if sea>0 else (75,148,171) if tile=='Nice' else (115,143,163) if tile=='Nsnr' else (194,216,226)
                q=((95-j)*96+i)*3
                rgb[q:q+3]=bytes(max(0,min(255,int(v+noise*6-h*.08))) for v in base)
    reserved=[]
    def prop(raw,x,y,scale=1,angle=None,block=0):
        if camp(x,y) and raw!="NTtw":return
        X,Y=x*128,y*128
        z=t.height_at(X,Y) if not raw.startswith('NW') else -10
        obj=props.create(raw,X,Y,z,rnd.randrange(360) if angle is None else angle,scale,15,False,len(props.entries))
        obj.variation=rnd.randrange(VAR.get(raw,1))
        props.entries.append(obj)
        reserved.append((x,y,scale))
        for u in range(round((48+x)*4)-block,round((48+x)*4)+block):
            for v in range(round((48+y)*4)-block,round((48+y)*4)+block):
                if 0<=u<384 and 0<=v<384:path.cells[384*v+u]|=PATH_WALK|PATH_BUILD
    for k,(x,y) in enumerate(sites):
        if n<5 and k==len(sites)-1:
            prop('NOfg',x,y+1,.84)
            for j in range(5):
                prop('NOgv',x-3+j*1.5,y+3,.85,250)
                prop('NOtb',x-3+j*1.5,y+3.6,.67,250)
            prop('NOok',x+2.8,y+1,1.1)
        if k==0:
            for j in range(4):
                prop('NOfl',x-5.5+j*1.25,y+5,.97,0)
            prop('NOfg',x-4.8,y+3.4,.84)
            prop('NObo',x-3.9,y+3,.72)
            prop('IOpr',x-5.8,y-1,.77)
        if kind>=4 and k==len(ROUTES[n])-1:
            for j in range(6):
                for sign in (-1,1):
                    prop('IOst' if j%2==0 else 'NOfl',x+sign*2.3,y+j*1.1,.8,90)
        for side in (-1,1):
            prop('IOst',x+side*2.8,y-1.9,.88)
            prop('IRrs',x+side*3.2,y-2.35,.66)
            for m in range(4):
                a=math.radians((m*15+22)*side)
                px,py=x+4.7*math.sin(a),y+4.7*math.cos(a)
                if road(px,py)>3:prop(['NOfl','NObc','NOal','IOpr'][m],px,py,.84,360-m*15*side)
        if k==0 or kind==1:
            prop('NOfp',x,y+1.7,.85)
            for j in range(6):
                prop('IRrs',x+.9*math.cos(j*1.05),y+1.7+.9*math.sin(j*1.05),.37)
        if n==5 and k:
            for side in (-1,1):
                for j in range(6):
                    prop('NOfl',x+side*3.5,y-2+j*.65,.75,90)
            prop('NObo',x-2,y+3,.9)
        if kind==0 and 0<k<4:
            prop('NOft',x,y+1,1.05)
            prop('NOok',x-2.6,y+2.5,1.15)
        if n==10 and k==0:
            for j in range(6):
                a=j*math.pi/3
                prop('NOfg',x+5*math.cos(a),y+5*math.sin(a),.8)
        if kind==2:
            for z in range(10):
                a=z*.628
                prop('IRcy' if k==0 else 'NObo',x+3.7*math.cos(a),y+3.7*math.sin(a),.72)
        if kind==3 and 0<k<4:
            for ix in range(-2,3):
                for iy in (2.4,4.5):prop('NOfl',x+ix,y+iy,.82,0)
            prop('NObo',x+1,y+3,.72)
        if kind==4 and 0<k<4:
            prop(('NWwh','NRic','IOob')[k-1],x+1.9,y+1.5,1.05)
        if kind==5 and k in (1,2):
            for j in range(1,10):
                prop('IOpr',x*(1-j/10),y+j*1.6,.61)
    for a,b in edges:
        x,y=sites[a]
        u,v=sites[b]
        steps=int(math.hypot(x-u,y-v)/4)
        for j in range(2,steps-1):
            for sign in (-1,1):
                dx,dy=(u-x)/steps,(v-y)/steps
                X=x+j*dx-sign*dy*.83
                Y=y+j*dy+sign*dx*.83
                if road(X,Y)<2.7 or town(X,Y)<5:continue
                prop('IOst' if j%3==0 else rnd.choice(['NRrk','NObk','NPth','IRrs']),X,Y,rnd.uniform(.54,.95))
    if n>=4:
        for x in range(-34,37,7):
            prop('NWsp' if kind==5 or x%2 else 'NWrw',x,coast(x)+4.4,1.3,75+rnd.randrange(31))
            prop('NWf2',x+2.7,coast(x)+2,.95)
        for j in range(60):
            x=rnd.uniform(-43,43)
            prop('NWi'+str(rnd.randint(1,4)),x,rnd.uniform(36,45),rnd.uniform(.5,1.7))
    for j in range(260):
        x,y=rnd.uniform(-43,43),rnd.uniform(-43,43)
        species=[['IRrs','NRrk','NPth'],['IRgc','IRrs','IRcy'],['NRic','NRfs','IRic'],
                            ['NObo','NOtb','NOgv'],['NSrb','NObc','IOpr']][(n+j%3)%5]
        for _ in range(rnd.randint(5,13)):
            X,Y=x+rnd.gauss(0,2.1),y+rnd.gauss(0,2.1)
            if camp(X,Y) or max(abs(X),abs(Y))>45 or Y>coast(X)-1 or town(X,Y)<6.3 or road(X,Y)<4.25:continue
            if any(abs(a-X)<.9 and abs(b-Y)<.9 for a,b,_ in reserved):continue
            h=t.height_at(128*X,128*Y)
            code=rnd.choice(species)
            if kind in (0,1,3) and h<165 and j%4==0:
                prop('NTtw',X,Y,rnd.uniform(.82,1.21),block=2)
                continue
            if h>185:code=rnd.choice(['IRgc','NRrk','IRrs'])
            prop(code,X,Y,rnd.uniform(.65,1.45),block=2 if code in ('IRgc','NRrk','NRic','IRic','IRrs') else 0)
    bx,by=sites[0]
    if camp(bx,by):
        # The engine adds and removes tree collision as trees are harvested.
        for dx in range(-8,1):
            for dy in range(6,10):
                prop('NTtw',bx+dx,by+dy,rnd.uniform(.85,1.15))
    connected(path,sites)
    regions=[MapRegion(x-400,y-400,x+400,y+400,NAMES[n][k],k,color=(93,214,243) if not k else (255,187,69))
             for k,(x,y) in enumerate(world(n))]
    if n<5:
        x,y=HAVENS[n]
        regions.append(MapRegion(x*128-400,y*128-400,x*128+400,y*128+400,'Память берега',len(regions),color=(109,240,155)))
    regions.append(MapRegion(-4980,-4980,4980,4980,'Полярный снег',len(regions),'SNls',color=(130,170,215)))
    overlay=decoration_overlay(t,props.entries,lambda *args:(104,125,148))
    data.update({'war3map.w3e':t.encode(),'war3map.wpm':path.encode(),'war3map.doo':props.encode(),
                 'war3map.w3r':write_regions(regions),
                 'war3mapMap.blp':minimap_blp(t,(8,8,8,8),bytes(rgb),overlay)})
    return t,regions,len(props.entries)
