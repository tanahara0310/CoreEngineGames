"""アラハビーチの地図と高さ（Blender を使わない。地形の生成とシーンの書き出しで共有する）

data/araha_map.json（OpenStreetMap の浜・海岸線）から、浜・陸・海の範囲と、地形の高さを求める。
座標はシーンの原点（浜の中央）からの平面。x = 東 [m]、y = 北 [m]、z=0 が平均水面。
エンジンへは (x, z, y) で対応する。

高さの基準: 遊歩道の舗装面 = PROMENADE（護岸 seawall の z=0 をここに置く）。浜の砂は護岸の下端で SAND_TOE。
地図の浜の陸側の縁を護岸の天端の前の線、海側の縁を波打ち際（z=0）とする。
"""
import json
import math
import os

import numpy as np

TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP_PATH = os.path.join(TOOL_DIR, "data", "araha_map.json")
DEM_PATH = os.path.join(TOOL_DIR, "data", "araha_dem.npz")
PROMENADE = 2.5
SAND_TOE = PROMENADE - 0.9
LAWN = PROMENADE + 0.05
# 護岸の線から陸側でまだ浜の下端の高さにしておく幅（陸の高さへ上がる面が遊歩道の舗装の下に入る）
WALL_SKIRT = 2.0
SEABED_MAX = -9.5
# 公園の外の街の地面: 標高（国土地理院の標高タイル）がこの高さを超えた分だけ LAWN から上げる
DEM_REF = 2.0
# 上げ始める公園の外の距離と、上げ切る距離 [m]
TOWN_RISE_BLEND = (20.0, 120.0)
# 護岸の線からこの距離までの陸は、公園の外でも芝生のまま（遊歩道とヤシ並木の下）
TOWN_WALL_CLEAR = 12.0
# 浜の外の海岸の護岸の足元の高さ（地形の陸と海の境目の点）と、護岸の前の海底を深くする量 [m]
COAST_FOOT = -1.0
COAST_DEEPEN = 1.3
# 浜の海側の縁・陸側の縁の両端（地図の浜の頂点のうち、この点にいちばん近いもの）
WATER_ENDS = ((-108.2, -276.4), (51.7, 278.0))
WALL_ENDS = ((-46.1, -310.2), (124.1, 257.5))
# 浜の北と南の外の海岸線（突堤の付け根から先）の始まり
NORTH_COAST_FROM = (133.6, 286.7)
SOUTH_COAST_TO = (-68.5, -323.3)
# 公園の施設のモデルと野外ステージの裏の広場: (中心, 方位 [度。北から時計回り], 占める範囲)。方位は野外ステージと遊具ではモデルの +X、
# ほかはモデルの +Y（長手）が向く方位。範囲は半径か (方位の向きの半分の長さ, 横の半分の長さ)。園路と木はこの範囲を避ける
PARK_FACILITIES = {
    "ArahaAmphitheater": ((9.5, -213.0), 102.0, 37.0),
    "ArahaAmphitheater_Plaza": ((57.9, -223.3), 102.0, (10.0, 15.0)),
    "ArahaCourts": ((93.5, 79.5), 14.8, (38.5, 11.0)),
    "ArahaHouse": ((44.5, -113.5), 18.0, (12.5, 13.0)),
    "ParkToilet": ((91.7, 8.5), 17.7, (7.5, 4.0)),
    "PlayTower": ((68.0, 12.0), 20.0, (7.5, 5.5)),
}


def _nearest(pts, p):
    return int(np.argmin(((pts - np.array(p)) ** 2).sum(-1)))


def _chain(pts, a, b):
    """閉じた多角形 pts（最後の点 = 最初の点）を a から b まで順にたどった点列"""
    n = len(pts) - 1
    out = [pts[a % n]]
    i = a
    while i % n != b % n:
        i += 1
        out.append(pts[i % n])
    return np.array(out)


class Map:
    def __init__(self, path=MAP_PATH):
        data = json.load(open(path, encoding="utf-8"))
        beach = np.array(data["beach"]["points"], float)
        if not np.allclose(beach[0], beach[-1]):
            beach = np.vstack([beach, beach[:1]])
        w0, w1 = _nearest(beach[:-1], WATER_ENDS[0]), _nearest(beach[:-1], WATER_ENDS[1])
        water = _chain(beach, w0, w1)
        # 海側の縁が南 → 北の順に、浜の頂点の半分より短くたどれる向きにそろえる
        if len(water) > len(beach) * 0.7:
            beach = beach[::-1].copy()
            w0, w1 = _nearest(beach[:-1], WATER_ENDS[0]), _nearest(beach[:-1], WATER_ENDS[1])
            water = _chain(beach, w0, w1)
        self.beach = beach
        s0, s1 = _nearest(beach[:-1], WALL_ENDS[1]), _nearest(beach[:-1], WALL_ENDS[0])
        self.water = water                         # 波打ち際（南 → 北）
        # 護岸の線（南 → 北）。地図の角をならし、護岸のモジュールもこの線に並べる
        self.wall = smooth_curve(resample(_chain(beach, s0, s1)[::-1], 0.5), passes=800)
        # 浜の範囲（地図の浜の、陸側の縁をならした護岸の線に置き換えたもの）
        north_end = _chain(beach, w1, s0)
        south_end = _chain(beach, s1, w0)
        self.beach_area = np.vstack([water, north_end[1:-1], self.wall[::-1], south_end[1:-1], water[:1]])
        north = south = None
        for c in data["coastline"]:
            pts = np.array(c["points"], float)
            if ((pts - np.array(NORTH_COAST_FROM)) ** 2).sum(-1).min() < 1.0:
                i = _nearest(pts, NORTH_COAST_FROM)
                north = pts[:i + 1][::-1] if pts[0][1] > pts[-1][1] else pts[i:]
            if ((pts - np.array(SOUTH_COAST_TO)) ** 2).sum(-1).min() < 1.0:
                i = _nearest(pts, SOUTH_COAST_TO)
                south = pts[i:] if pts[0][1] > pts[-1][1] else pts[:i + 1][::-1]
        self.north_coast = north                   # 北の突堤の付け根から北へ
        self.south_coast = south                   # 南の突堤の付け根から南へ
        far = 900.0
        self.land = np.vstack([self.wall, self.north_coast,
                               [[self.north_coast[-1][0], far], [far, far], [far, -far],
                                [self.south_coast[-1][0], -far]],
                               self.south_coast[::-1], self.wall[:1]])
        self.park = np.array(data["park"]["points"], float)
        self.attribution = data["attribution"]


_DEM = None


def _dem():
    """標高の格子（0.1 m 単位の整数、海は -1）を m に直し、3x3 でならしたもの"""
    global _DEM
    if _DEM is None:
        d = np.load(DEM_PATH)
        h = np.maximum(d["h"].astype(float), 0.0) * 0.1
        p = np.pad(h, 1, mode="edge")
        h = sum(p[1 + dy:p.shape[0] - 1 + dy, 1 + dx:p.shape[1] - 1 + dx]
                for dy in (-1, 0, 1) for dx in (-1, 0, 1)) / 9.0
        _DEM = (h, float(d["x0"]), float(d["y0"]), float(d["step"]))
    return _DEM


def dem_height(px, py):
    """標高 [m]（双線形。海と範囲の外は 0）"""
    h, x0, y0, step = _dem()
    fx = np.clip((np.asarray(px, float) - x0) / step, 0.0, h.shape[1] - 1.001)
    fy = np.clip((np.asarray(py, float) - y0) / step, 0.0, h.shape[0] - 1.001)
    ix = np.floor(fx).astype(int)
    iy = np.floor(fy).astype(int)
    tx = fx - ix
    ty = fy - iy
    return (h[iy, ix] * (1 - tx) * (1 - ty) + h[iy, ix + 1] * tx * (1 - ty)
            + h[iy + 1, ix] * (1 - tx) * ty + h[iy + 1, ix + 1] * tx * ty)


def signed_dist(px, py, poly):
    """多角形の縁までの距離（中は正、外は負）"""
    px = np.asarray(px, float)
    py = np.asarray(py, float)
    d = dist(px, py, np.vstack([poly, poly[:1]]))
    return np.where(inside(px, py, poly), d, -d)


def park_distance(m, px, py):
    """公園の外の点の、公園の縁までの距離（公園の中は 0）"""
    px = np.asarray(px, float)
    py = np.asarray(py, float)
    d = dist(px, py, np.vstack([m.park, m.park[:1]]))
    return np.where(inside(px, py, m.park), 0.0, d)


def town_rise(m, px, py):
    """街の地面を LAWN から上げる高さ（公園の近くは 0）"""
    r = np.maximum(dem_height(px, py) - DEM_REF, 0.0)
    return r * smoothstep(TOWN_RISE_BLEND[0], TOWN_RISE_BLEND[1], park_distance(m, px, py))


def inside(px, py, poly):
    res = np.zeros(np.shape(px), bool)
    x, y = poly[:, 0], poly[:, 1]
    for i in range(len(poly)):
        j = i - 1
        xi, yi, xj, yj = x[i], y[i], x[j], y[j]
        if yi == yj:
            continue
        res ^= ((yi > py) != (yj > py)) & (px < (xj - xi) * (py - yi) / (yj - yi) + xi)
    return res


def dist(px, py, pts):
    d = np.full(np.shape(px), 1e9)
    for a, b in zip(pts[:-1], pts[1:]):
        vx, vy = b[0] - a[0], b[1] - a[1]
        L2 = vx * vx + vy * vy
        if L2 < 1e-9:
            continue
        t = np.clip(((px - a[0]) * vx + (py - a[1]) * vy) / L2, 0.0, 1.0)
        d = np.minimum(d, np.hypot(px - (a[0] + t * vx), py - (a[1] + t * vy)))
    return d


def in_facility(px, py, margin=0.0, skip=()):
    """公園の施設の範囲（PARK_FACILITIES。skip の名前は除く）に入る点"""
    px = np.asarray(px, float)
    py = np.asarray(py, float)
    res = np.zeros(np.shape(px), bool)
    for name, ((cx, cy), az, ext) in PARK_FACILITIES.items():
        if name in skip:
            continue
        dx, dy = px - cx, py - cy
        if np.isscalar(ext):
            res |= np.hypot(dx, dy) < ext + margin
            continue
        a = math.radians(az)
        along = dx * math.sin(a) + dy * math.cos(a)
        across = dx * math.cos(a) - dy * math.sin(a)
        res |= (np.abs(along) < ext[0] + margin) & (np.abs(across) < ext[1] + margin)
    return res


def park_footways(m, wall_clear=8.0, margin=1.5):
    """公園の中の歩道の線。地図の歩道を 1 m おきに取り、護岸の遊歩道の近くと施設の範囲を除いて切った点列のリスト"""
    data = json.load(open(MAP_PATH, encoding="utf-8"))
    park = np.array(data["park"]["points"], float)
    out = []
    for fw in data["footways"]:
        pts = resample(np.array(fw["points"], float), 1.0)
        ok = inside(pts[:, 0], pts[:, 1], park) & inside(pts[:, 0], pts[:, 1], m.land)
        ok &= dist(pts[:, 0], pts[:, 1], m.wall) > wall_clear
        ok &= ~in_facility(pts[:, 0], pts[:, 1], margin=margin)
        run = []
        for p, k in zip(pts, ok):
            if k:
                run.append(p)
                continue
            if len(run) >= 4:
                out.append(np.array(run))
            run = []
        if len(run) >= 4:
            out.append(np.array(run))
    return out


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def waves(px, py, comps):
    """なだらかな起伏（いくつかの向きの正弦の和）"""
    v = np.zeros(np.shape(px))
    for wl, ang, ph, amp in comps:
        a = math.radians(ang)
        v = v + amp * np.sin((px * math.cos(a) + py * math.sin(a)) * math.tau / wl + ph)
    return v


def _cut_convex(poly, col):
    """凸多角形 poly [n, k] を、列 col の値の符号で切り分けた凸多角形の一覧

    辺の上で値が 0 になる点（各辺に高々 1 つ）を周に沿って並べ、隣り合う点のあいだの周の部分ごとに 1 つ、
    点が 4 つ以上なら全部の点を結んだ真ん中の多角形も返す（どれも凸で、合わせると元の多角形になる）。
    """
    s = poly[:, col]
    pos = s > 0
    if pos.all() or (~pos).all():
        return [poly]
    n = len(poly)
    ring = []
    cuts = []
    for a in range(n):
        pa, pb = poly[a], poly[(a + 1) % n]
        ring.append(pa)
        if pos[a] != pos[(a + 1) % n]:
            t = pa[col] / (pa[col] - pb[col])
            cuts.append(len(ring))
            ring.append(pa + (pb - pa) * t)
    out = []
    m = len(ring)
    for q in range(len(cuts)):
        a, b = cuts[q], cuts[(q + 1) % len(cuts)]
        part = [ring[a]]
        k = (a + 1) % m
        while k != b:
            part.append(ring[k])
            k = (k + 1) % m
        part.append(ring[b])
        if len(part) >= 3:
            out.append(np.array(part))
    if len(cuts) >= 4:
        out.append(np.array([ring[c] for c in cuts]))
    return out


class Field:
    """高さと面の種類"""

    def __init__(self, m):
        self.m = m
        self.sea_edges = [m.beach_area, m.north_coast, m.south_coast]
        self.coasts = [m.north_coast, m.south_coast]

    def classify(self, px, py):
        """0 = 海, 1 = 浜, 2 = 陸"""
        land = inside(px, py, self.m.land)
        beach = inside(px, py, self.m.beach_area) & ~land
        return np.where(land, 2, np.where(beach, 1, 0))

    def height(self, px, py, region=None):
        m = self.m
        px = np.asarray(px, float)
        py = np.asarray(py, float)
        if region is None:
            region = self.classify(px, py)
        d_wall = dist(px, py, m.wall)
        d_water = dist(px, py, m.water)
        d_sea = np.minimum.reduce([dist(px, py, e) for e in self.sea_edges])
        d_coast = np.minimum.reduce([dist(px, py, e) for e in self.coasts])
        # 浜: 波打ち際から上がり、護岸の下端で SAND_TOE
        z_beach = SAND_TOE * (1.0 - np.exp(-d_water / 12.0))
        z_beach = z_beach + 0.05 * waves(px, py, [(37.0, 20, 0.3, 1.0), (23.0, 110, 1.1, 0.6)]) \
            * smoothstep(3.0, 10.0, d_water)
        z_beach = z_beach + (SAND_TOE - z_beach) * smoothstep(3.0, 0.0, d_wall)
        z_beach = np.minimum(z_beach, SAND_TOE)
        # 海: 遠浅の砂地、170 m あたりから深くなる
        z_sea = -(1.8 * (1.0 - np.exp(-d_sea / 25.0)) + 0.012 * d_sea) - 3.0 * smoothstep(110.0, 170.0, d_sea)
        z_sea = z_sea + 0.18 * waves(px, py, [(41.0, 75, 0.0, 1.0), (17.0, 160, 2.0, 0.5), (63.0, 10, 4.0, 0.7)]) \
            * smoothstep(8.0, 40.0, d_sea)
        # 浜から離れた海岸（護岸）の前は、足元から深くする
        d_beach = dist(px, py, np.vstack([m.beach_area, m.beach_area[:1]]))
        z_sea = z_sea - COAST_DEEPEN * np.exp(-d_coast / 10.0) * smoothstep(8.0, 25.0, d_beach)
        z_sea = np.maximum(z_sea, SEABED_MAX)
        # 陸: 遊歩道の下は舗装のすぐ下、その先の公園は平ら、公園の外の街は標高に沿って上がる。浜の外の海岸は護岸で下がる
        z_land = np.where(d_wall < 4.6, PROMENADE - 0.05, LAWN + town_rise(m, px, py))
        z_land = z_land + (-1.0 - z_land) * smoothstep(5.0, 0.0, d_coast) * (d_wall > 4.6)
        z = np.where(region == 2, z_land, np.where(region == 1, z_beach, z_sea))
        # 護岸の線から陸側 WALL_SKIRT までは浜の下端の高さ（護岸の本体と遊歩道の下に隠れる）
        return np.where((region == 2) & (d_wall < WALL_SKIRT), SAND_TOE, z)

    def surface(self, region, z, px=None, py=None):
        """面の種類の番号（0 乾いた砂, 1 濡れた砂, 2 水中の砂, 3 深い海底, 4 芝生, 5 街の地面）

        街の地面は、位置 (px, py) を渡したときだけ分ける（公園の外で、護岸の線から TOWN_WALL_CLEAR より離れた陸）。
        """
        s = np.full(np.shape(z), 4)
        if px is not None:
            town = ~inside(px, py, self.m.park) & (dist(px, py, self.m.wall) > TOWN_WALL_CLEAR)
            s = np.where(town, 5, s)
        s = np.where(region == 1, np.where(z > 0.3, 0, 1), s)
        return np.where(region == 0, np.where(z > -0.5, 1, np.where(z > -3.0, 2, 3)), s)

    def boundaries(self, px, py, z):
        """面の種類の境目を決める値 [..., 6]（どれも 0 が境目）: 陸の内外・浜の内外・z-0.3・z+0.5・z+3・街の内外"""
        m = self.m
        s_land = signed_dist(px, py, m.land)
        s_beach = signed_dist(px, py, m.beach_area)
        s_town = np.minimum(-signed_dist(px, py, m.park), dist(px, py, m.wall) - TOWN_WALL_CLEAR)
        return np.stack([s_land, s_beach, z - 0.3, z + 0.5, z + 3.0, s_town], -1)

    @staticmethod
    def surface_of(b):
        """boundaries の値 → 面の種類の番号（classify と surface と同じ決まり）"""
        land = b[..., 0] > 0
        beach = (b[..., 1] > 0) & ~land
        z = b[..., 2] + 0.3
        s = np.where(b[..., 5] > 0, 5, 4)
        s = np.where(beach, np.where(z > 0.3, 0, 1), s)
        return np.where(~land & ~beach, np.where(z > -0.5, 1, np.where(z > -3.0, 2, 3)), s)

    def split_grid(self, P):
        """格子 P [ns, nt, 2] を面の種類ごとの三角形に分ける。境目を通る四角は境目の線で切り分ける

        戻り値: {面の種類: (頂点 [n, 3], 三角形 [m, 3])}。境目の点は格子の辺の上で値を線形に補間して求めるので、
        隣の四角とは同じ点で切れる（どの値の符号が変わる辺も、その辺を持つ両方の四角で切る）。
        """
        ns, nt = P.shape[:2]
        px, py = P[..., 0], P[..., 1]
        Z = self.height(px, py)
        B = self.boundaries(px, py, Z)
        V = np.concatenate([P, Z[..., None], B], -1)          # x, y, z, 境目の値 6 つ
        sign = B > 0
        corners = np.stack([sign[:-1, :-1], sign[1:, :-1], sign[1:, 1:], sign[:-1, 1:]], 0)
        mixed = (corners.any(0) & ~corners.all(0)).any(-1)
        out = {}

        def emit(poly):
            g = poly.mean(axis=0)
            k = int(self.surface_of(g[3:])[()])
            out.setdefault(k, []).append(poly)

        # 境目を通らない四角はそのまま
        surf = self.surface_of(V[:-1, :-1, 3:] * 0.25 + V[1:, :-1, 3:] * 0.25 + V[1:, 1:, 3:] * 0.25
                               + V[:-1, 1:, 3:] * 0.25)
        whole = {}
        for i, j in np.argwhere(~mixed):
            whole.setdefault(int(surf[i, j]), []).append((i, j))
        for i, j in np.argwhere(mixed):
            pieces = [np.array([V[i, j], V[i + 1, j], V[i + 1, j + 1], V[i, j + 1]])]
            for f in range(B.shape[-1]):
                nxt = []
                for poly in pieces:
                    nxt += _cut_convex(poly, 3 + f)
                pieces = nxt
            for poly in pieces:
                emit(poly)
        result = {}
        for k in set(whole) | set(out):
            verts, tris, index = [], [], {}

            def vid(p):
                key = (round(float(p[0]), 4), round(float(p[1]), 4))
                if key not in index:
                    index[key] = len(verts)
                    verts.append(p[:4])
                return index[key]

            for i, j in whole.get(k, []):
                a, b, c, d = (vid(V[i, j]), vid(V[i + 1, j]), vid(V[i + 1, j + 1]), vid(V[i, j + 1]))
                tris += [(a, b, c), (a, c, d)]
            for poly in out.get(k, []):
                ids = [vid(p) for p in poly]
                # 同じ所を通る境目どうしでできた重なった点を除く
                ids = [q for n, q in enumerate(ids) if q != ids[n - 1]]
                tris += [(ids[0], ids[q], ids[q + 1]) for q in range(1, len(ids) - 1)]
            tr = np.array([t for t in tris if len(set(t)) == 3], int)
            vt = np.array(verts, float)
            # 浜の外の海岸（陸と海の境目）で切った点は護岸の足元の高さ（陸側は護岸の天端の下、海側は水の下）
            cut = np.abs(vt[:, 3]) < 1e-6
            if cut.any():
                cx, cy = vt[cut, 0], vt[cut, 1]
                coast = (np.minimum.reduce([dist(cx, cy, e) for e in self.coasts]) < 1.0)                     & (dist(cx, cy, self.m.wall) > WALL_SKIRT + 4.0)
                z = vt[cut, 2]
                z[coast] = COAST_FOOT
                vt[cut, 2] = z
            vt = vt[:, :3]
            # 上を向く並びにそろえ、面積の無い三角形を除く
            e1 = vt[tr[:, 1]] - vt[tr[:, 0]]
            e2 = vt[tr[:, 2]] - vt[tr[:, 0]]
            cr = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
            tr[cr < 0] = tr[cr < 0][:, ::-1]
            tr = tr[np.abs(cr) > 1e-8]
            result[k] = (vt, tr)
        return result


# ---------------------------------------------------------------------------
# 線の補助
# ---------------------------------------------------------------------------
def resample(pts, step):
    """点列を step [m] おきに取り直す（最後の点も含める）"""
    seg = np.hypot(*(pts[1:] - pts[:-1]).T)
    acc = np.concatenate([[0.0], np.cumsum(seg)])
    s = np.append(np.arange(0.0, acc[-1], step), acc[-1])
    return np.stack([np.interp(s, acc, pts[:, 0]), np.interp(s, acc, pts[:, 1])], -1)


def smooth_curve(pts, passes=60):
    p = pts.copy()
    for _ in range(passes):
        p[1:-1] = p[1:-1] * 0.5 + (p[:-2] + p[2:]) * 0.25
    return p


def normals(c):
    """点列の左（南 → 北の線なら西）の向き"""
    tang = np.gradient(c, axis=0)
    tang /= np.linalg.norm(tang, axis=-1, keepdims=True)
    return np.stack([-tang[:, 1], tang[:, 0]], -1)


def grid_points(m, ds=2.0, ext=(250.0, 250.0)):
    """波打ち際に沿って曲がる格子の点 [ns, nt, 2]。s は南 → 北、t は海側が正"""
    base = smooth_curve(resample(m.water, 2.0))
    t0 = base[1] - base[0]
    t0 /= np.linalg.norm(t0)
    t1 = base[-1] - base[-2]
    t1 /= np.linalg.norm(t1)
    pre = np.array([base[0] - t0 * d for d in np.arange(ext[0], 0.0, -2.0)])
    post = np.array([base[-1] + t1 * d for d in np.arange(2.0, ext[1], 2.0)])
    curve = smooth_curve(resample(np.vstack([pre, base, post]), ds), passes=20)
    n_near = normals(curve)
    n_far = normals(smooth_curve(curve, passes=6000))
    t = np.concatenate([np.arange(-420.0, -100.0, 8.0), np.arange(-100.0, -20.0, 1.5), np.arange(-20.0, 40.0, 1.0),
                        np.arange(40.0, 220.01, 4.0)])
    P = np.empty((len(curve), len(t), 2))
    for j, tj in enumerate(t):
        # 浜から離れた行ほど、伸ばす向きを全体でならした向きへ寄せる（曲がりの内側で格子が折り重ならない）
        w = float(smoothstep(20.0, 120.0, abs(tj)))
        n = n_near * (1.0 - w) + n_far * w
        n /= np.linalg.norm(n, axis=-1, keepdims=True)
        P[:, j] = curve + n * tj
    return P


def offset_line(pts, d, step=2.0, passes=60):
    """線を左（海側）へ d [m] ずらした点列（ならしてから）"""
    c = smooth_curve(resample(pts, step), passes)
    return c + normals(c) * d
