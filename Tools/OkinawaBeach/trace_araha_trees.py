"""国土地理院の航空写真から安良波公園の木の位置と冠の大きさを読み取り、シーンの座標の JSON にする

使い方: python Tools/OkinawaBeach/trace_araha_trees.py
出力: Tools/OkinawaBeach/data/araha_trees.json（シーンの書き出し export_araha_scene.py が読む）

  1. 電子国土基本図（オルソ画像）の暗い緑の塊を冠とみなし、縁からの距離の山を木の中心にする
  2. 今の冠の大きさは全国最新写真（シームレス）の暗い葉の塊で測る（隣の木との間の 0.65 倍まで）
  3. 大きな冠に入らない、周りより暗い緑の小さな点を小さな木として足す
  4. 護岸から ROW_BAND の帯にある小さな点はヤシ並木（palm）にする
写真のタイルは %LOCALAPPDATA%/OkinawaBeach/gsi_tiles に取っておき、2 回目からは読み直さない。
"""
import json
import math
import os
import sys
import tempfile
import urllib.error
import urllib.request

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from PIL import Image

TOOL_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOL_DIR)
from okinawa import araha_map as AM  # noqa: E402

OUT = os.path.join(TOOL_DIR, "data", "araha_trees.json")
TILE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "OkinawaBeach", "gsi_tiles")
ATTRIBUTION = "出典：国土地理院（電子国土基本図（オルソ画像）・全国最新写真（シームレス））を加工して作成"
LAT0, LON0 = 26.3115, 127.7575
KX = 111320.0 * math.cos(math.radians(LAT0))
KY = 110540.0
OX, OY = 80.0, -780.0
AREA = (-60.0, 180.0, -390.0, 280.0)   # x0, x1, y0, y1
ZOOM = 18
# 大きな冠（オルソ画像）
BIG_RES = 0.25
BIG_V_MAX = 98.0          # 冠の明るさの上限
BIG_EXG_MIN = 18.0        # 冠の緑の強さ（2G-R-B）の下限
BIG_SEP = 2.6             # 木の中心どうしの最小の間隔 [m]
BIG_R_MIN = 1.0
NOW_V_MAX = 104.0         # 最新の写真の冠の明るさの上限
NOW_R_MAX = 6.5
# 小さな点（オルソ画像）
SMALL_RES = 0.2
SMALL_DOG_MIN = 13.0      # 周り（2.6 m）より暗い度合いの下限
SMALL_EXG_MIN = 3.0
SMALL_V_MAX = 88.0
SMALL_GB_MIN = 2.0        # 緑が青より強い（車と影を外す）
SMALL_SEP = 2.4
BIG_GAP = 1.8             # 大きな冠の縁からこれより近い点は影とみなして捨てる
ROW_BAND = (3.5, 12.5)    # ヤシ並木の帯（護岸からの距離 [m]）


# ---------------------------------------------------------------------------
# 写真
# ---------------------------------------------------------------------------
def to_latlon(x, y):
    return (np.asarray(y, float) + OY) / KY + LAT0, (np.asarray(x, float) + OX) / KX + LON0


def to_gpix(lat, lon, z):
    n = 256 * 2 ** z
    gx = (np.asarray(lon) + 180.0) / 360.0 * n
    lr = np.radians(lat)
    gy = (1.0 - np.log(np.tan(lr) + 1.0 / np.cos(lr)) / math.pi) / 2.0 * n
    return gx, gy


def photo_tile(kind, tx, ty, z):
    path = os.path.join(TILE_DIR, kind, str(z), f"{tx}_{ty}.jpg")
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        url = f"https://cyberjapandata.gsi.go.jp/xyz/{kind}/{z}/{tx}/{ty}.jpg"
        req = urllib.request.Request(url, headers={"User-Agent": "CoreEngine-OkinawaBeach"})
        try:
            data = urllib.request.urlopen(req, timeout=60).read()
        except urllib.error.HTTPError:
            data = b""
        with open(path, "wb") as f:
            f.write(data)
    if os.path.getsize(path) == 0:
        return np.zeros((256, 256, 3), np.float32)
    return np.asarray(Image.open(path).convert("RGB"), np.float32)


def grid(res):
    """画素の中心の座標（行 = 北から南、列 = 西から東）"""
    x0, x1, y0, y1 = AREA
    xs = x0 + (np.arange(int(round((x1 - x0) / res))) + 0.5) * res
    ys = y1 - (np.arange(int(round((y1 - y0) / res))) + 0.5) * res
    return np.meshgrid(xs, ys)


def aerial(res, kind):
    """航空写真 [h, w, 3]（0..255）を双線形で取り直す。kind は ort（電子国土基本図）か seamlessphoto（最新）"""
    gx, gy = grid(res)
    px, py = to_gpix(*to_latlon(gx, gy), ZOOM)
    tx0, tx1 = int(px.min() // 256), int(px.max() // 256)
    ty0, ty1 = int(py.min() // 256), int(py.max() // 256)
    mosaic = np.zeros(((ty1 - ty0 + 1) * 256, (tx1 - tx0 + 1) * 256, 3), np.float32)
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            mosaic[(ty - ty0) * 256:(ty - ty0 + 1) * 256, (tx - tx0) * 256:(tx - tx0 + 1) * 256] = \
                photo_tile(kind, tx, ty, ZOOM)
    fx = px - tx0 * 256 - 0.5
    fy = py - ty0 * 256 - 0.5
    ix = np.clip(np.floor(fx).astype(int), 0, mosaic.shape[1] - 2)
    iy = np.clip(np.floor(fy).astype(int), 0, mosaic.shape[0] - 2)
    ax = np.clip(fx - ix, 0, 1)[..., None]
    ay = np.clip(fy - iy, 0, 1)[..., None]
    return (mosaic[iy, ix] * (1 - ax) * (1 - ay) + mosaic[iy, ix + 1] * ax * (1 - ay)
            + mosaic[iy + 1, ix] * (1 - ax) * ay + mosaic[iy + 1, ix + 1] * ax * ay)


# ---------------------------------------------------------------------------
# 画像の処理
# ---------------------------------------------------------------------------
def blur(a, s):
    r = int(math.ceil(s * 3))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / s) ** 2)
    k /= k.sum()
    a = np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, mode="edge"), k, "valid"), 0, a)
    return np.apply_along_axis(lambda v: np.convolve(np.pad(v, r, mode="edge"), k, "valid"), 1, a)


def erode(m):
    e = m.copy()
    e[1:] &= m[:-1]
    e[:-1] &= m[1:]
    e[:, 1:] &= m[:, :-1]
    e[:, :-1] &= m[:, 1:]
    return e


def dilate(m):
    e = m.copy()
    e[1:] |= m[:-1]
    e[:-1] |= m[1:]
    e[:, 1:] |= m[:, :-1]
    e[:, :-1] |= m[:, 1:]
    return e


def dist_map(m, n=80):
    """塊の縁からの距離（画素）"""
    d = np.zeros(m.shape, np.float32)
    cur = m.copy()
    for _ in range(n):
        if not cur.any():
            break
        d += cur
        cur = erode(cur)
    return d


def local_max(a, sep_px):
    pad = np.pad(a, sep_px, mode="constant", constant_values=-1e9)
    return a >= sliding_window_view(pad, (2 * sep_px + 1, 2 * sep_px + 1)).max(axis=(2, 3)) - 1e-6


def park_mask(m, res):
    gx, gy = grid(res)
    inside = AM.inside(gx.ravel(), gy.ravel(), m.park) & AM.inside(gx.ravel(), gy.ravel(), m.land)
    return gx, gy, inside.reshape(gx.shape)


# ---------------------------------------------------------------------------
# 木
# ---------------------------------------------------------------------------
def big_trees(m):
    """大きな冠 [(x, y, 今の半径)]"""
    res = BIG_RES
    gx, gy, inside = park_mask(m, res)
    old = aerial(res, "ort")
    v = blur(old.mean(-1), 0.5 / res)
    exg = blur(2 * old[..., 1] - old[..., 0] - old[..., 2], 0.5 / res)
    tree = (v < BIG_V_MAX) & (exg > BIG_EXG_MIN) & inside
    tree = dilate(erode(erode(dilate(tree))))
    d = blur(dist_map(tree), 0.5 / res)
    peak = local_max(d, int(round(BIG_SEP / res))) & (d * res >= BIG_R_MIN - 0.3)
    ys, xs = np.nonzero(peak)
    found = []
    for i in np.argsort(-d[ys, xs]):
        cx, cy = float(gx[ys[i], xs[i]]), float(gy[ys[i], xs[i]])
        rad = float(d[ys[i], xs[i]] * res) + 0.4
        if any(math.hypot(cx - tx, cy - ty) < max(BIG_SEP, 0.8 * min(rad, tr)) for tx, ty, tr in found):
            continue
        found.append((cx, cy, rad))
    now = aerial(res, "seamlessphoto")
    canopy = dilate(erode((blur(now.mean(-1), 0.6 / res) < NOW_V_MAX) & inside))
    dn = dist_map(canopy) * res
    pts = np.array([(x, y) for x, y, _ in found])
    x0, _, _, y1 = AREA
    out = []
    for k, (x, y, r_old) in enumerate(found):
        ix, iy = int((x - x0) / res), int((y1 - y) / res)
        win = dn[max(0, iy - 4):iy + 5, max(0, ix - 4):ix + 5]
        r_now = max(r_old, float(win.max()) if win.size else 0.0)
        dd = np.hypot(pts[:, 0] - x, pts[:, 1] - y)
        dd[k] = 1e9
        out.append((x, y, min(r_now, NOW_R_MAX, max(r_old, 0.65 * float(dd.min())))))
    return out


def small_trees(m, big):
    """大きな冠に入らない、周りより暗い緑の小さな点 [(x, y, 半径)]"""
    res = SMALL_RES
    gx, gy, inside = park_mask(m, res)
    img = aerial(res, "ort")
    v = img.mean(-1)
    vs = blur(v, 0.5 / res)
    es = blur(2 * img[..., 1] - img[..., 0] - img[..., 2], 0.5 / res)
    gb = blur(img[..., 1] - img[..., 2], 0.5 / res)
    bg = blur(v, 2.6 / res)
    dog = bg - vs
    peak = local_max(dog, max(1, int(round(SMALL_SEP / res))))
    peak &= (dog > SMALL_DOG_MIN) & (es > SMALL_EXG_MIN) & (vs < SMALL_V_MAX) & (gb > SMALL_GB_MIN) & inside
    ys, xs = np.nonzero(peak)
    vfine = blur(v, 0.3 / res)
    out = []
    for i in np.argsort(-dog[ys, xs]):
        iy, ix = ys[i], xs[i]
        cx, cy = float(gx[iy, ix]), float(gy[iy, ix])
        if any(math.hypot(cx - tx, cy - ty) < tr + BIG_GAP for tx, ty, tr in big):
            continue
        if any(math.hypot(cx - tx, cy - ty) < SMALL_SEP for tx, ty, _ in out):
            continue
        # 半径: 中心と周りの明るさの中間を超えるまでの距離（8 方向の中央値）
        lim = 0.5 * (vs[iy, ix] + bg[iy, ix])
        rs = []
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
            k = 1
            while k < int(3.5 / res):
                yy, xx = iy + dy * k, ix + dx * k
                if not (0 <= yy < v.shape[0] and 0 <= xx < v.shape[1]) or vfine[yy, xx] > lim:
                    break
                k += 1
            rs.append(k * math.hypot(dx, dy) * res)
        out.append((cx, cy, float(np.clip(np.median(rs), 0.9, 3.0))))
    return out


def main():
    m = AM.Map()
    big = big_trees(m)
    small = small_trees(m, big)
    trees = [[round(x, 2), round(y, 2), round(r, 2), "tree"] for x, y, r in big]
    if small:
        pts = np.array([(x, y) for x, y, _ in small])
        dw = AM.dist(pts[:, 0], pts[:, 1], m.wall)
        for (x, y, r), d in zip(small, dw):
            kind = "palm" if ROW_BAND[0] <= d <= ROW_BAND[1] else "tree"
            trees.append([round(x, 2), round(y, 2), round(r, 2), kind])
    data = {"attribution": ATTRIBUTION, "axes": "x = east [m], y = north [m]",
            "fields": "[x, y, crown radius [m], tree | palm]", "trees": trees}
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({k: v for k, v in data.items() if k != "trees"}, ensure_ascii=False, indent=2)[:-2])
        f.write(',\n  "trees": [\n' + ",\n".join("    " + json.dumps(t) for t in trees) + "\n  ]\n}\n")
    print(f"{OUT}: tree {sum(t[3] == 'tree' for t in trees)}  palm {sum(t[3] == 'palm' for t in trees)}")


if __name__ == "__main__":
    main()
