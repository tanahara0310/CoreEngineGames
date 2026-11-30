"""アラハビーチの両端の突堤（丸い大石を積んだ捨て石の堤）をつないで作る部品

断面は天端の幅 3.2 m（z=+2.0）、勾配 1:1.4 の斜面が海底（z=-2.2）まで下がる台形。
中の芯（暗い砕石の面）の上に、0.9〜1.6 m の丸みのある石を 1 個ずつ並べる。

座標: z=0 が平均水面。曲がる部品の原点は始まりの天端の中心の真下で、-Y へ 5 m 進みながら +X（進む向きの左）へ曲がる。
  Jetty_S5   : 直線 5 m
  Jetty_B40  : 半径 40 m で左へ曲がる 5 m
  Jetty_B20  : 半径 20 m で左へ曲がる 5 m
  Jetty_Curl : 半径 6.5 m で左へ曲がる 5 m（先端の巻き込み）
  Jetty_Mound: 丸い石の山。原点は山の中心の真下（堤の端をふさぐ・巻き込みの内側を埋める）
右へ曲がるときは左へ曲がる部品を逆向きに置く（その区間の終わりの点に原点を置き、進む向きの逆へ向ける）。
つなぎ目の前後 SEAM [m] の石はどの部品でも同じ並びで、原点について点対称にしてある。
"""
import math
import random

import bmesh
import numpy as np
from mathutils import Matrix, Vector

from .. import common as C
from .. import geo
from ..common import pbr_material, srgb
from . import _timber as T

CREST = 2.0
CREST_HALF = 1.6
SLOPE = 1.4
SEABED = -2.2
STONE_MIN_Z = -1.7
MODULE_LEN = 5.0
CURL_R = 6.5
SEAM = 0.8
REACH = CREST_HALF + (CREST - SEABED) * SLOPE + 0.5          # 芯の端までの横の距離
STONE_REACH = CREST_HALF + (CREST - STONE_MIN_Z) * SLOPE     # 石を置く横の範囲
SPACING = 0.92 / 2.5                                         # 石の中心どうしの間隔 = SPACING × (大きさの和)
MODULES = {"Jetty_S5": 0.0, "Jetty_B40": 1.0 / 40.0, "Jetty_B20": 1.0 / 20.0, "Jetty_Curl": 1.0 / CURL_R}


def _preview_extra(objs):
    import bpy
    cam = bpy.context.scene.camera
    cam.data.lens = 32
    mn, mx = C.bounds(objs)
    tgt = Vector(((mn.x + mx.x) / 2, (mn.y + mx.y) / 2, 0.5))
    cam.location = tgt + Vector((-14.0, -30.0, 16.0))
    C.look_at(cam, tgt)


PREVIEW = dict(extra=_preview_extra, spacing=1.15)


# ---------------------------------------------------------------------------
# 中心線と高さ
# ---------------------------------------------------------------------------
def frame(k, s):
    """曲率 k の中心線の、弧長 s の点 (cx, cy) と左向きの法線 (nx, ny)"""
    s = np.asarray(s, float)
    th = -math.pi / 2 + k * s
    if abs(k) < 1e-9:
        cx, cy = np.zeros_like(s), -s
    else:
        cx, cy = (np.sin(th) + 1.0) / k, -np.cos(th) / k
    return cx, cy, -np.sin(th), np.cos(th)


def to_world(k, s, t):
    cx, cy, nx, ny = frame(k, s)
    return cx + t * nx, cy + t * ny


def height_from_dist(d):
    """中心線からの距離 → 芯の高さ（天端の肩は丸める）"""
    k = 0.6
    x = d - CREST_HALF
    soft = np.where(x < -k, 0.0, np.where(x > k, x, (x + k) ** 2 / (4 * k)))
    return np.maximum(CREST - soft / SLOPE, SEABED - 0.2)


def slope_normal(d, nx, ny, e=0.05):
    """中心線からの距離 d の面の法線。(nx, ny) は中心線から離れる向き"""
    g = float(height_from_dist(d + e) - height_from_dist(max(d - e, 0.0))) / (2 * e)
    return Vector((-g * nx, -g * ny, 1.0)).normalized()


def inner_limit(k, reach, frac):
    """曲がりの内側（+t）で芯や石を置く範囲。半径の frac 倍で切って、内側で折り返さないようにする"""
    return reach if k <= 0 else min(reach, frac / k)


# ---------------------------------------------------------------------------
# 芯（高さの格子）
# ---------------------------------------------------------------------------
def _grid_object(name, X, Y, Z, floor, flip):
    nt, ns = Z.shape[1], Z.shape[0]
    verts = [(float(X[j, i]), float(Y[j, i]), float(Z[j, i])) for j in range(ns) for i in range(nt)]
    faces = []
    for j in range(ns - 1):
        for i in range(nt - 1):
            a = j * nt + i
            q = (a, a + nt, a + nt + 1, a + 1) if flip else (a, a + 1, a + nt + 1, a + nt)
            if all(Z.flat[v] <= floor + 1e-3 for v in q):
                continue
            faces.append(q)
    obj = C.mesh_object(name, verts, faces)
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bm.to_mesh(obj.data)
    bm.free()
    C.set_smooth(obj, True)
    T.set_attr(obj, "StoneId", lambda co, n: (0.5, 0.5, 1.0))
    return obj


def core_module(name, k, length=MODULE_LEN, step=0.25, inset=0.35):
    """曲がる部品の芯。弧長 s と横の距離 t の格子を中心線に沿って曲げる"""
    t_hi = inner_limit(k, REACH, 0.85)
    ts = np.linspace(-REACH, t_hi, int(round((t_hi + REACH) / step)) + 1)
    ss = np.linspace(0.0, length, int(round(length / step)) + 1)
    Tt, S = np.meshgrid(ts, ss)
    X, Y = to_world(k, S, Tt)
    H = height_from_dist(np.abs(Tt))
    floor = SEABED - 0.2
    Z = np.where(H > floor + 1e-3, H - inset, floor)
    return _grid_object(name, X, Y, Z, floor, flip=True)


def core_mound(name, step=0.3, inset=0.35):
    xs = np.linspace(-REACH, REACH, int(round(2 * REACH / step)) + 1)
    X, Y = np.meshgrid(xs, xs)
    H = height_from_dist(np.hypot(X, Y))
    floor = SEABED - 0.2
    Z = np.where(H > floor + 1e-3, H - inset, floor)
    return _grid_object(name, X, Y, Z, floor, flip=False)


# ---------------------------------------------------------------------------
# 石
# ---------------------------------------------------------------------------
def stone_library(rnd, count=10):
    """割れ面のある石の原形（長径 1 m）。平たい軸が Z"""
    lib = []
    for k in range(count):
        off = Vector((rnd.uniform(-50, 50), rnd.uniform(-50, 50), rnd.uniform(-50, 50)))
        sx, sy, sz = 0.5, rnd.uniform(0.36, 0.48), rnd.uniform(0.26, 0.36)
        # 割れ面（平らな面）をいくつか作る平面
        planes = []
        for _ in range(rnd.randint(6, 10)):
            n = Vector((rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1))).normalized()
            planes.append((n, rnd.uniform(0.55, 0.8)))
        bm = geo.icosphere_bm(3)
        for v in bm.verts:
            d = v.co.normalized()
            # 角の取れた箱と楕円体の中間（丸みのある塊）
            p = 3.2
            s = (abs(d.x) ** p + abs(d.y) ** p + abs(d.z) ** p) ** (-1.0 / p)
            q = d * (0.45 + 0.55 * s)
            for n, dist in planes:
                h = q.dot(n)
                if h > dist:
                    q = q - n * (h - dist) * 0.97
            nz = geo.fbm(d * 1.6 + off, 3) * 0.1 + geo.fbm(d * 4.5 + off, 3) * 0.045 + geo.fbm(d * 11.0 + off, 2) * 0.014
            v.co = Vector((q.x * sx, q.y * sy, q.z * sz)) * (1.0 + nz)
        obj = C.from_bmesh(f"_stone{k}", bm)
        geo.smooth_mod(obj, 0.3, 1)
        geo.decimate(obj, target_tris=520)
        C.set_smooth(obj, True, angle=55)
        lib.append(obj)
    return lib


def stone_look(rnd, size):
    """石 1 個の形と向き（原形の番号・Z まわりの角度・傾き・大きさ・色の乱数 2 つ）"""
    return (rnd.randrange(10), rnd.uniform(0, math.tau), rnd.uniform(-0.25, 0.25), size * rnd.uniform(0.95, 1.05),
            rnd.random(), rnd.random())


def seam_stones(rnd, tries=5000):
    """つなぎ目の前後の石 [(s, t, 大きさ, 見た目)]。s は -SEAM..SEAM で、(s, t) と (-s, -t) が対になる"""
    pts = []

    def free(s, t, size):
        return all((s - q[0]) ** 2 + (t - q[1]) ** 2 >= (SPACING * (size + q[2])) ** 2 for q in pts)

    for _ in range(tries):
        s = rnd.uniform(0.0, SEAM)
        t = rnd.uniform(-STONE_REACH, STONE_REACH)
        size = rnd.uniform(0.9, 1.6)
        if 4 * (s * s + t * t) < (SPACING * 2 * size) ** 2:
            continue
        if not free(s, t, size) or not free(-s, -t, size):
            continue
        pts.append((s, t, size, stone_look(rnd, size)))
        pts.append((-s, -t, size, stone_look(rnd, size)))
    return pts


def module_stones(rnd, k, seam, length=MODULE_LEN, tries=16000):
    """曲がる部品の石 [(x, y, z, 法線, 見た目)]。端の SEAM はつなぎ目の石、間は平面の間隔で詰める"""
    t_hi = inner_limit(k, STONE_REACH, 0.75)
    items = []
    for s, t, size, look in seam:
        if t > t_hi:
            continue
        s = s if s >= 0.0 else s + length
        x, y = to_world(k, s, t)
        items.append((float(x), float(y), s, t, size, look))
    for _ in range(tries):
        s = rnd.uniform(SEAM, length - SEAM)
        t = rnd.uniform(-STONE_REACH, t_hi)
        size = rnd.uniform(0.9, 1.6)
        x, y = (float(v) for v in to_world(k, s, t))
        if any((x - q[0]) ** 2 + (y - q[1]) ** 2 < (SPACING * (size + q[4])) ** 2 for q in items):
            continue
        items.append((x, y, s, t, size, stone_look(rnd, size)))
    out = []
    for x, y, s, t, size, look in items:
        _, _, nx, ny = frame(k, s)
        sign = 1.0 if t >= 0 else -1.0
        n = slope_normal(abs(t), sign * float(nx), sign * float(ny))
        out.append((x, y, float(height_from_dist(abs(t))), n, look))
    return out


def mound_stones(rnd, tries=12000):
    """丸い山の石。平面のダーツ投げ"""
    items = []
    for _ in range(tries):
        r = math.sqrt(rnd.random()) * STONE_REACH
        a = rnd.uniform(0, math.tau)
        x, y = r * math.cos(a), r * math.sin(a)
        size = rnd.uniform(0.9, 1.6)
        if any((x - q[0]) ** 2 + (y - q[1]) ** 2 < (SPACING * (size + q[2])) ** 2 for q in items):
            continue
        items.append((x, y, size, stone_look(rnd, size)))
    out = []
    for x, y, size, look in items:
        d = math.hypot(x, y)
        n = slope_normal(d, x / d, y / d) if d > 1e-6 else Vector((0, 0, 1))
        out.append((x, y, float(height_from_dist(d)), n, look))
    return out


def place_stones(prefix, lib, items):
    objs = []
    for i, (x, y, z, n, (proto, spin, tilt, s, r1, r2)) in enumerate(items):
        size = s
        up = (n * 0.7 + Vector((0, 0, 0.3))).normalized()
        src = lib[proto]
        o = src.copy()
        o.data = src.data.copy()
        C.link_object(o)
        rot = up.to_track_quat("Z", "Y").to_matrix().to_4x4() @ Matrix.Rotation(spin, 4, "Z") \
            @ Matrix.Rotation(tilt, 4, "X")
        # 芯にめり込ませ、上 6 割ほどが出る
        c = Vector((x, y, z)) - up * (0.06 * size)
        o.matrix_world = Matrix.Translation(c) @ rot @ Matrix.Diagonal((size, size, size, 1.0))
        T.set_attr(o, "StoneId", lambda co, nn, r1=r1, r2=r2: (r1, r2, 0.0))
        o.name = f"{prefix}_s{i}"
        objs.append(o)
    return objs


# ---------------------------------------------------------------------------
# 材質
# ---------------------------------------------------------------------------
def stone_material(name, res=2048):
    """灰色の大石。上は日に焼けて明るく、潮の当たる下は黒ずみ、水中は藻。石灰岩の小さな穴と潮間帯のフジツボ"""
    def fn(nb):
        co = nb.coord("Object")
        z = nb.sep(co)[2]
        r1, r2, _ = nb.sep(nb.attr("StoneId", "Vector"))
        big = nb.noise(co, 0.9, 4, 0.55)
        mid = nb.noise(co, 5.0, 5, 0.6)
        fine = nb.noise(co, 30.0, 4, 0.6)
        speck = nb.voronoi(co, 70.0)
        base = nb.ramp(r1, [(0.0, srgb("#8a8b88")), (0.5, srgb("#969893")), (1.0, srgb("#a19f98"))])
        col = nb.mix(base, nb.hsv(base, 0.52, 1.05, 0.95), nb.smooth(r2, 0.6, 0.9))
        col = nb.hsv(col, 0.5, 1.0, nb.maprange(mid, 0.3, 0.7, 0.88, 1.08))
        # 石英の白い粒と黒い粒
        col = nb.mix(col, srgb("#d6d4cc"), nb.mul(nb.smooth(speck, 0.12, 0.05), 0.35))
        col = nb.mix(col, srgb("#3c3c3a"), nb.mul(nb.smooth(nb.voronoi(nb.mapping(co, loc=(3, 1, 7)), 55.0), 0.1, 0.04), 0.3))
        # 地衣類（上面）
        nz = nb.sep(nb.node("ShaderNodeNewGeometry").outputs["Normal"])[2]
        lichen = nb.mul(nb.smooth(nb.noise(co, 6.0, 4, 0.6), 0.6, 0.7), nb.smooth(nz, 0.3, 0.8))
        col = nb.mix(col, srgb("#c9c3a6"), nb.mul(lichen, 0.4))
        # 潮間帯の黒い帯、水中の藻
        edge = nb.add(z, nb.mul(nb.sub(big, 0.5), 0.5))
        tide = nb.smooth(edge, 1.0, 0.4)
        col = nb.mix(col, nb.mix(srgb("#3a3a34"), srgb("#4d4b40"), fine), nb.mul(tide, 0.85))
        weed = nb.smooth(edge, -0.1, -0.6)
        col = nb.mix(col, nb.mix(srgb("#2e3622"), srgb("#4b5530"), nb.smooth(mid, 0.35, 0.7)), nb.mul(weed, 0.9))
        # 白い塩と鳥のふん
        salt = nb.mul(nb.smooth(nb.noise(co, 8.0, 4, 0.6), 0.66, 0.74), nb.smooth(z, 0.8, 1.4))
        col = nb.mix(col, srgb("#dedbd2"), nb.mul(salt, 0.45))
        # 石灰岩の溶けた小さな穴と、潮間帯のフジツボ
        pit_d = nb.voronoi(nb.mapping(co, loc=(5, 2, 9)), 18.0)
        pit_r = nb.sep(nb.voronoi(nb.mapping(co, loc=(5, 2, 9)), 18.0, out="Color"))[0]
        pits = nb.mul(nb.smooth(pit_d, 0.22, 0.08), nb.math("GREATER_THAN", pit_r, 0.55))
        col = nb.mix(col, srgb("#4a4945"), nb.mul(pits, 0.55))
        barn_d = nb.voronoi(nb.mapping(co, loc=(1, 7, 3)), 90.0)
        barn = nb.mul(nb.mul(nb.smooth(barn_d, 0.32, 0.18), nb.smooth(edge, 1.1, 0.7)), nb.smooth(edge, -0.2, 0.2))
        barn = nb.mul(barn, nb.smooth(nb.noise(co, 3.0, 3, 0.6), 0.4, 0.6))
        col = nb.mix(col, srgb("#cfc8b6"), nb.mul(barn, 0.8))
        wet = nb.smooth(edge, 0.9, 0.2)
        rough = nb.mixf(nb.maprange(fine, 0.3, 0.7, 0.66, 0.9), 0.25, wet)
        rough = nb.mixf(rough, 0.85, barn)
        height = nb.add(nb.mul(mid, 0.45), nb.add(nb.mul(fine, 0.3), nb.mul(nb.smooth(speck, 0.12, 0.05), 0.1)))
        height = nb.add(height, nb.add(nb.mul(pits, -0.5), nb.mul(barn, 0.35)))
        return dict(color=col, rough=rough, height=height, height_scale=0.025,
                    cavity=nb.maprange(pits, 0, 1, 1.0, 0.55))

    # UV の島を大きく分け、島どうしの余白を広げる
    return pbr_material(name, fn, res=res, ao_distance=1.2, ao_samples=48, uv_angle=70.0, uv_margin=0.012,
                        ao_full=True)


def core_material(name, res=512):
    """石の隙間の奥に見える暗い砕石"""
    def fn(nb):
        co = nb.coord("Object")
        z = nb.sep(co)[2]
        g = nb.voronoi(co, 9.0)
        col = nb.mix(srgb("#2c2b28"), srgb("#55534d"), nb.smooth(g, 0.0, 0.4))
        col = nb.mix(col, srgb("#26301c"), nb.mul(nb.smooth(z, -0.1, -0.6), 0.8))
        return dict(color=col, rough=0.95, height=g, height_scale=0.02)

    return pbr_material(name, fn, res=res, ao_distance=1.0, ao_samples=32)


# ---------------------------------------------------------------------------
# バリエーション
# ---------------------------------------------------------------------------
def build():
    import bpy
    lib = stone_library(random.Random(31))
    seam = seam_stones(random.Random(7))
    parts = {}
    for i, (vname, k) in enumerate(MODULES.items()):
        tag = vname.split("_")[1]
        items = module_stones(random.Random(101 + i), k, seam)
        parts[vname] = (tag, [core_module(f"Jt{tag}_core", k)] + place_stones(f"Jt{tag}", lib, items))
    parts["Jetty_Mound"] = ("Mound", [core_mound("JtMound_core")] +
                            place_stones("JtMound", lib, mound_stones(random.Random(211))))
    for o in lib:
        bpy.data.objects.remove(o, do_unlink=True)
    out = {}
    for vname, (tag, objs) in parts.items():
        mat = stone_material(f"JettyStone{tag}")
        cmat = core_material(f"JettyStone{tag}Core")
        for o in objs:
            C.assign(o, cmat if o.name.endswith("_core") else mat)
        out[vname] = objs
    return out
