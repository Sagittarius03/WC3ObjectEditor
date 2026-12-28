"""Geometry in Warcraft world coordinates and path checks in 32-unit WPM cells."""
from dataclasses import asdict, dataclass, replace
from heapq import heappush, heappop
import math
import random
import re

import numpy as np


@dataclass(frozen=True)
class Stamp:
    kind: str
    raw: str
    x: float = 0.
    y: float = 0.
    z: float = 0.
    angle: float = 0.
    scales: tuple = (1., 1., 1.)
    owner: int = 0
    variation: int = 0
    tilt: tuple[float, float] | None = None

    @classmethod
    def parse(cls, data):
        stamp = cls(**data)
        if stamp.tilt is not None:
            if (stamp.kind not in ("doodad", "destructable") or len(stamp.tilt)!=2
                    or not all(type(v) in (float,int) and abs(v)<=180 for v in stamp.tilt)):
                raise ValueError("Некорректный наклон декорации")
            stamp = replace(stamp, tilt=tuple(stamp.tilt))
        if (stamp.kind not in ("unit", "item", "doodad", "destructable")
                or not re.fullmatch("[a-zA-Z0-9_]{4}", stamp.raw)
                or len(stamp.scales) != 3
                or not all(type(n) in (float, int) and math.isfinite(n) and abs(n) <= 1e6
                           for n in (stamp.x, stamp.y, stamp.z, stamp.angle, *stamp.scales))
                or not all(0 < s <= 100 for s in stamp.scales)
                or type(stamp.owner) is not int or not 0 <= stamp.owner <= 27
                or type(stamp.variation) is not int or not 0 <= stamp.variation <= 255):
            raise ValueError("Некорректные параметры объекта")
        return stamp

    def transform(self, center, angle=0., scale=1., mirror=False):
        a = math.radians(angle)
        x, y = self.x * scale * (-1 if mirror else 1), self.y * scale
        return replace(self, x=center[0]+x*math.cos(a)-y*math.sin(a),
                       y=center[1]+x*math.sin(a)+y*math.cos(a), z=self.z*scale,
                       angle=((180-self.angle if mirror else self.angle)+angle) % 360,
                       scales=tuple(v*scale for v in self.scales))


def layout_points(shape, points, step, limit=1000):
    """Line, box, lattice, circle or quadratic Bézier. Return x, y, tangent."""
    (x, y), (u, v) = points[:2]
    distance = math.hypot(u-x, v-y)
    if distance < .01 or step <= 0:
        raise ValueError("Укажите две разные точки")
    if shape == "circle":
        n = max(3, round(math.tau*distance/step))
        if n > limit:
            raise ValueError("Увеличьте шаг расстановки")
        return [(x+distance*math.cos(a), y+distance*math.sin(a), math.degrees(a)+90)
                for a in (i*math.tau/n for i in range(n))]
    if shape in ("box", "grid"):
        if min(abs(u-x), abs(v-y)) < .01:
            raise ValueError("Укажите противоположные углы")
        nx, ny = max(1, round(abs(u-x)/step)), max(1, round(abs(v-y)/step))
        count = (nx+1)*(ny+1) if shape == "grid" else 2*(nx+ny)
        if count > limit:
            raise ValueError("Увеличьте шаг расстановки")
        if shape == "grid":
            return [(x+(u-x)*i/nx, y+(v-y)*j/ny, 0) for i in range(nx+1) for j in range(ny+1)]
        corners = [(x,y), (u,y), (u,v), (x,v), (x,y)]
        return [p for i in range(4) for p in layout_points("line", corners[i:i+2], step, limit)[:-1]]
    if shape == "curve":
        cx, cy = points[2]
        t = np.linspace(0, 1, 257)
        xx = x*(1-t)**2+2*cx*(1-t)*t+u*t*t
        yy = y*(1-t)**2+2*cy*(1-t)*t+v*t*t
        lengths = np.r_[0., np.cumsum(np.hypot(np.diff(xx), np.diff(yy)))]
        distance = lengths[-1]
    n = max(1, round(distance/step))
    if n+1 > limit:
        raise ValueError("Увеличьте шаг расстановки")
    if shape == "curve":
        samples = np.linspace(0, distance, n+1)
        xx, yy = np.interp(samples, lengths, xx), np.interp(samples, lengths, yy)
        return list(zip(xx, yy, np.degrees(np.arctan2(np.gradient(yy), np.gradient(xx)))))
    angle = math.degrees(math.atan2(v-y, u-x))
    return [(x+(u-x)*i/n, y+(v-y)*i/n, angle) for i in range(n+1)]


def scatter(centers, choices, radius, density, spacing, scales, variations, allowed,
            occupied=(), seed=None, rotate=True, limit=1000):
    rng = random.Random(seed)
    cells = {}
    def cell(x, y):
        return math.floor(x/spacing), math.floor(y/spacing)
    for x, y in occupied:
        cells.setdefault(cell(x, y), []).append((x, y))
    result = []
    objects, weights = zip(*choices)
    for cx, cy in centers:
        for _ in range(density):
            r, a = radius * math.sqrt(rng.random()), rng.random()*math.tau
            x, y = cx+r*math.cos(a), cy+r*math.sin(a)
            i, j = cell(x, y)
            if any((x-u)**2+(y-v)**2 < spacing**2
                   for k in range(i-1, i+2) for m in range(j-1, j+2)
                   for u, v in cells.get((k, m), ())):
                continue
            base = rng.choices(objects, weights)[0]
            if not allowed(base, x, y):
                continue
            factor = rng.uniform(*scales)
            obj = replace(base, x=x, y=y, scales=(factor,)*3,
                          angle=rng.random()*360 if rotate else base.angle,
                          variation=rng.randrange(variations.get(base.raw, 1)))
            cells.setdefault((i,j), []).append((x,y))
            result.append(obj)
            if len(result) >= limit:
                return result
    return result


def walkable_grid(terrain, objects, move="foot", radius=0, decks=()):
    mask = {"fly": 4, "float": 64, "amph": 128}.get(move, 2)
    blocked = ((terrain | objects) & mask) != 0
    if mask == 2:
        for x, y in decks:
            if 0 <= y < blocked.shape[0] and 0 <= x < blocked.shape[1]:
                blocked[y, x] = bool(objects[y, x] & mask)
    # Conservative square clearance for larger units.
    r = min(32, max(0, math.ceil((radius-16)/32)))
    if r:
        padded = np.pad(blocked, r, constant_values=True)
        integral = np.pad(padded, ((1,0),(1,0))).cumsum(0, dtype=np.int32).cumsum(1, dtype=np.int32)
        d = 2*r+1
        blocked = integral[d:,d:] - integral[:-d,d:] - integral[d:,:-d] + integral[:-d,:-d] > 0
    return ~blocked


def route(grid, start, end, budget=180000):
    """Bounded eight-way A*, without diagonal corner cutting."""
    h, w = grid.shape
    def valid(x, y):
        return 0 <= x < w and 0 <= y < h and grid[y,x]
    if not valid(*start) or not valid(*end):
        raise ValueError("Начальная или конечная точка заблокирована")
    queue, costs, prev = [(0, 0, start)], {start: 0}, {}
    while queue:
        _, cost, point = heappop(queue)
        if costs[point] != cost:
            continue
        if point == end:
            path = [point]
            while path[-1] != start:
                path.append(prev[path[-1]])
            return path[::-1]
        if len(costs) > budget:
            raise ValueError("Достигнут предел поиска. Проверьте путь по частям")
        x, y = point
        for dx, dy in ((1,0),(0,1),(-1,0),(0,-1),(1,1),(-1,1),(1,-1),(-1,-1)):
            nx, ny = target = (x+dx, y+dy)
            if not valid(nx, ny) or (dx and dy and not (valid(nx,y) and valid(x,ny))):
                continue
            new = cost + (14 if dx and dy else 10)
            if new >= costs.get(target, math.inf):
                continue
            costs[target], prev[target] = new, point
            a, b = abs(nx-end[0]), abs(ny-end[1])
            heappush(queue, (new+10*max(a,b)+4*min(a,b), new, target))
    return []


def starter_presets(objects):
    """Use only definitions present in this map, including their local overrides."""
    arrangements = {
        "Привал": [("NOfp",0,0,0), ("YObw",-170,0,90), ("YObw",170,0,270),
                   ("YOec",120,160,25), ("AOlg",-90,175,10)],
        "Лесная поляна": [("ATtr",-195,115,40), ("ATtr",0,210,15), ("ATtr",190,105,115),
                          ("APbs",-135,-40,0), ("APms",80,-90,60), ("ARrk",215,-75,15)],
        "Каменная гряда": [("LRrk",-195,-60,10), ("ARrk",-60,0,125), ("LRrk",75,50,60),
                           ("APbs",132,-54,90), ("ARrk",202,77,230)],
        "Пост снабжения": [("YOec",-105,45,15), ("YOec",70,105,80),
                           ("YOec",108,-65,30), ("LOth",-125,-115,0)],
    }
    mixes = {
        # Radius, attempts, spacing, minimum and maximum size (%), slope (degrees).
        "Смешанный лес": ([("ATtr",55), ("APbs",25), ("ARrk",12), ("APms",8)], [410,19,156,85,122,32]),
        "Цветущий луг": ([("ZPfw",65), ("YPbs",20), ("ZPsh",15)], [250,17,74,65,108,22]),
        "Каменистый склон": ([("LRrk",55), ("ARrk",35), ("APbs",10)], [315,11,110,75,155,68]),
        "Грибная поляна": ([("APms",50), ("ZPms",35), ("APbs",15)], [195,14,70,70,117,30]),
    }
    def kind(raw):
        return "destructable" if raw == "ATtr" else "doodad"

    compositions, brushes = {}, {}
    for name, parts in arrangements.items():
        if all(f"{kind(raw)}:{raw}" in objects for raw, *_ in parts):
            compositions[name] = [asdict(Stamp(kind(raw), raw, x, y, angle=angle, owner=15))
                                  for raw,x,y,angle in parts]
    for name, (mix, values) in mixes.items():
        items = [(f"{kind(raw)}:{raw}", weight) for raw,weight in mix if f"{kind(raw)}:{raw}" in objects]
        if len(items) >= 2:
            brushes[name] = dict(items=items, values=values, tile=None, flags=[True,True,True])
    return compositions, brushes
