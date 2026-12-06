"""Regenerate all original cartography, terrain and inspection plates with Pillow."""

import json
import math
import random
import sys
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/simulator-edge"))
from geo import to_geo, terrain_height  # noqa: E402 — standalone generator uses the runtime frame

OUT = ROOT / "apps/operator-ui/public/site"
OUT.mkdir(exist_ok=True, parents=True)
ORIGIN = [-122.42, 45.55]


def points(coords):
    return [to_geo(e, n, ORIGIN) for e, n in coords]


def center(n):
    return 32 + 0.41 * n + 62 * math.sin(n / 210)


def bank(n):
    return 48 + 11 * math.sin(n / 83) + 6 * math.cos(n / 36)


def bridge_height(e):
    return 3.9 + e * 0.005


def model(e, n):
    d = abs(e - center(n)) - bank(n)
    base = -4 + min(max(d / 42, 0), 1) * 7
    hill = 24 * math.exp(-((e + 370) ** 2 + (n - 260) ** 2) / 22000) + 15 * math.exp(
        -((e - 270) ** 2 + (n + 340) ** 2) / 26000
    )
    relief = (
        2.8 * math.sin((e + n / 3) / 64) + 1.8 * math.cos((n - e / 2) / 49)
    ) * min(max(d / 58, 0), 1)
    h = base + hill + relief
    # Bridge deck is part of the shared surface sampled by the ground vehicle.
    if -78 <= e <= 128 and abs(n - (11 + 0.12 * e)) < 11:
        h = max(h, bridge_height(e))
    return h


def height(e, n):
    return round(model(e, n) - model(0, 0), 3)


main_road = [
    (-620, -143),
    (-478, -116),
    (-388, -95),
    (-302, -59),
    (-209, -35),
    (-130, -11),
    (-78, 2),
    (128, 26),
    (194, 48),
    (272, 100),
    (340, 129),
    (459, 145),
    (618, 174),
]
access = [
    (193, 48),
    (221, -6),
    (238, -55),
    (267, -91),
    (301, -103),
    (341, -116),
    (469, -125),
    (614, -109),
]
trail = [
    (-521, 371),
    (-418, 315),
    (-361, 228),
    (-331, 157),
    (-348, 103),
    (-402, 45),
    (-387, -21),
    (-388, -95),
]
north_access = [(346, 130), (351, 180), (327, 236), (336, 295), (384, 383), (390, 435)]
route = [
    (-283, -54),
    (-209, -35),
    (-130, -11),
    (-78, 2),
    (44, 16),
    (128, 26),
    (194, 48),
    (221, -6),
    (238, -55),
    (267, -91),
]
fence = [
    (-375, -221),
    (308, -222),
    (389, -121),
    (390, 184),
    (209, 240),
    (-257, 193),
    (-375, 44),
    (-375, -221),
]
zone = [
    (140, -93),
    (195, -143),
    (338, -131),
    (335, -22),
    (281, 18),
    (190, -8),
    (140, -93),
]
findings = [
    (
        "crack",
        "Bridge deck surface crack",
        "Synthetic hairline fracture crossing the north deck joint.",
        (4, 11),
        "uav-01",
    ),
    (
        "debris",
        "Debris on west approach",
        "Synthetic storm debris at the edge of the west access lane.",
        (-264, -49),
        "ugv-01",
    ),
    (
        "sensor",
        "Damaged solar inspection sensor",
        "Synthetic displaced solar panel at the east approach monitoring station.",
        (240, -56),
        "uav-01",
    ),
]
site = {
    "id": "riverside-bridge",
    "version": "riverside-v1",
    "name": "Riverside Bridge",
    "origin": ORIGIN,
    "bounds": points([(-600, -420), (600, 420)]),
    "geofence": points(fence),
    "route": points(route),
    "zones": [{"name": "East bank · low link", "polygon": points(zone)}],
    "bridge": points([(-78, 2), (128, 26)]),
    "roads": [points(path) for path in [main_road, access, trail, north_access]],
    "assets": [
        {"id": "uav-01", "kind": "UAV", "name": "Kestrel 01"},
        {"id": "ugv-01", "kind": "UGV", "name": "Rover 01"},
    ],
    "findings": [
        {
            "key": k,
            "title": t,
            "description": d,
            "position": points([p])[0],
            "asset_id": a,
            "image": k + ".jpg",
        }
        for k, t, d, p, a in findings
    ],
    "grid": {
        "east_min": -600,
        "north_min": -420,
        "step_m": 10,
        "rows": 85,
        "cols": 121,
    },
}


def dump(name, obj):
    (OUT / name).write_text(json.dumps(obj, separators=(",", ":")) + "\n")


dump("site.json", site)
heights = [[height(e, n) for e in range(-600, 601, 10)] for n in range(-420, 421, 10)]
dump("heightmap.json", heights)


def surface(e, n):
    return terrain_height(e, n, site["grid"], heights)


rng = random.Random(631)
S = 1.5


def px(e, n):
    return ((e + 600) * S, (420 - n) * S)


def raster():
    w, h = 1800, 1260
    img = Image.new("RGB", (w, h))
    # Render a relief plate at half resolution and overlay vector linework at full resolution.
    base = Image.new("RGB", (900, 630))
    pixels = []
    for j in range(630):
        n = 420 - j / 0.75
        mid, half = center(n), bank(n)
        for i in range(900):
            e = i / 0.75 - 600
            d = abs(e - mid) - half
            hm = surface(e, n)
            shade = (surface(e - 1.6, n + 1.6) - surface(e + 1.6, n - 1.6)) * 4.2
            grain = rng.uniform(-2.2, 2.2) + math.sin(e / 49 + n / 21) * 1.3
            if d < 0:
                depth = min(-d / 28, 1)
                col = [74 - 38 * depth, 100 - 24 * depth, 96 - 16 * depth]
                grain += math.cos((n + e * 0.16) * 1.2) * 0.75
            elif d < 3:
                col = [128, 133, 109]
            else:
                col = [83 + hm * 0.45, 98 + hm * 0.43, 78 + hm * 0.31]
                grain += shade
                # 2.5 m elevation contour lines emphasise terraces and valley sides.
                if (hm + 0.4) % 2.5 < 0.075:
                    grain -= 10
            pixels.append(tuple(max(0, min(255, round(c + grain))) for c in col))
    base.putdata(pixels)
    img = base.resize((w, h), Image.Resampling.BICUBIC)
    dr = ImageDraw.Draw(img)

    def line(path, fill, width):
        dr.line([px(*p) for p in path], fill, width, joint="curve")

    def poly(path, fill):
        dr.polygon([px(*p) for p in path], fill)

    # River currents, braided margins and a gravel bar.
    for _ in range(1320):
        n = rng.uniform(-420, 420)
        e = center(n) + rng.uniform(-1, 1) * (bank(n) - 5)
        length = rng.uniform(1, 9)
        line(
            [(e, n), (e + 0.6 * length, n + length)],
            rng.choice(["#37605d", "#345852", "#476760", "#355854"]),
            1,
        )
    poly(
        [
            (center(-200) - bank(-200) + 3, -200),
            (center(-180) - bank(-180) + 9, -179),
            (center(-150) - bank(-150) + 3, -150),
        ],
        "#888f73",
    )
    # Agricultural terraces and hedges.
    for side in (-1, 1):
        for row in range(4):
            for col in range(3):
                e = side * (192 + col * 154) + rng.uniform(-16, 16)
                n = -392 + row * 189 + rng.uniform(-18, 18)
                if abs(e - center(n)) < bank(n) + 106:
                    continue
                a = rng.uniform(50, 66)
                b = rng.uniform(48, 77)
                poly(
                    [
                        (e - a, n - b),
                        (e + a - 9, n - b + 11),
                        (e + a, n + b),
                        (e - a + 6, n + b - 6),
                    ],
                    rng.choice(["#67765b", "#647159", "#717d5f", "#727a60", "#5e725a"]),
                )
                for o in range(3, int(2 * a) - 13, 8):
                    line(
                        [(e - a + o, n - b + 3), (e - a + o + 7, n + b - 9)],
                        "#69765c",
                        1,
                    )
                line(
                    [(e - a - 2, n - b), (e - a + 5, n + b - 6), (e + a - 2, n + b)],
                    "#485e4a",
                    2,
                )
    # Woodland stands, with crowns, shadows and edge clearings.
    for _ in range(13000):
        e = rng.uniform(-605, 605)
        n = rng.uniform(-425, 425)
        bank_dist = abs(e - center(n)) - bank(n)
        density = (
            math.sin(e / 61 + n / 108)
            + math.sin(n / 63 - e / 92)
            + 0.45 * math.cos((e + n) / 33)
        )
        if bank_dist < 7 or (density < 0.15 and bank_dist > 25):
            continue
        x, y = px(e, n)
        r = rng.uniform(2.2, 6)
        dr.ellipse((x - r + 1, y - r + 2, x + r + 1, y + r + 2), "#465747")
        dr.ellipse(
            (x - r, y - r, x + r, y + r),
            rng.choice(["#536950", "#566d53", "#586a52", "#5b7155", "#50644d"]),
        )
        dr.arc((x - r, y - r, x + r, y + r), 205, 290, "#6c7d60", 1)
    for path in (trail, north_access, access):
        for color, width in [("#424c43", 11), ("#969981", 8), ("#777e6b", 5)]:
            line(path, color, width)
    for color, width in [
        ("#404b46", 27),
        ("#939888", 23),
        ("#777f75", 17),
        ("#8b9183", 14),
    ]:
        line(main_road, color, width)
    for a, b in zip(main_road, main_road[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        dist = math.hypot(dx, dy)
        for off in range(0, int(dist) - 4, 13):
            line(
                [
                    (a[0] + dx * off / dist, a[1] + dy * off / dist),
                    (a[0] + dx * (off + 5) / dist, a[1] + dy * (off + 5) / dist),
                ],
                "#b2b39c",
                1,
            )
    # Deck, railings, expansion joints and maintenance facilities.
    for delta in [-7, 7]:
        line([(-78, 2 + delta), (128, 26 + delta)], "#d4ccb0", 4)
        line([(-78, 2 + delta + 1), (128, 26 + delta + 1)], "#5d675d", 1)
    for e in (-77, -39, 0, 39, 78, 126):
        line([(e, 11 + e * 0.116 - 6), (e - 1, 11 + e * 0.116 + 6)], "#676e66", 2)
    for e, n in [
        (-319, -3),
        (-298, 4),
        (256, -48),
        (267, -62),
        (380, 102),
        (396, 99),
        (349, 193),
    ]:
        poly(
            [(e - 7, n - 6), (e + 8, n - 6), (e + 8, n + 6), (e - 7, n + 6)], "#404c46"
        )
        poly(
            [(e - 9, n - 3), (e + 6, n - 3), (e + 6, n + 8), (e - 9, n + 8)], "#a0a391"
        )
        line([(e - 9, n + 2), (e + 6, n + 2)], "#777f70", 2)
    img.save(OUT / "terrain.jpg", quality=90, optimize=True)


raster()


def inspection_plates():
    """Illustrated RGB fixtures. Source is a seeded procedural drawing."""
    for kind in ("crack", "debris", "sensor"):
        rr = random.Random(274 + len(kind))
        size = (640, 420)
        layer = Image.new("RGB", size)
        colors = []
        for y in range(size[1]):
            for x in range(size[0]):
                grain = (
                    rr.gauss(0, 7)
                    + 4 * math.cos(x / 53 + y / 39)
                    + 5 * math.sin(y / 119)
                )
                if kind == "crack":
                    base = (134, 134, 119)
                elif kind == "debris":
                    base = (95, 99, 81) if x * 0.4 + y > 250 else (107, 109, 99)
                else:
                    base = (107, 129, 130) if y < 133 + x * 0.025 else (79, 94, 69)
                colors.append(tuple(max(0, min(255, round(c + grain))) for c in base))
        layer.putdata(colors)
        dr = ImageDraw.Draw(layer)
        if kind == "crack":
            for j in range(6000):
                x, y = rr.randrange(640), rr.randrange(420)
                s = rr.randint(1, 3)
                dr.ellipse(
                    (x, y, x + s, y + s),
                    rr.choice(["#949383", "#868475", "#76786d", "#aaa79a"]),
                )
            dr.line([(0, 298), (640, 205)], "#686b60", 5)
            branches = []
            x, y = -5, 44
            while x < 644:
                x1 = x + rr.randint(7, 22)
                y1 = y + rr.randint(-10, 22)
                dr.line([(x, y), (x1, y1)], "#504f45", rr.randint(2, 5))
                if rr.random() < 0.25:
                    branches.append((x, y))
                x, y = x1, y1
            for x, y in branches:
                for _ in range(rr.randint(3, 10)):
                    xn = x + rr.randint(-3, 12)
                    yn = y - rr.randint(2, 11)
                    dr.line((x, y, xn, yn), "#66665a", 1)
                    x, y = xn, yn
        elif kind == "debris":
            for _ in range(1200):
                x, y = rr.randrange(640), rr.randrange(420)
                if y + x * 0.4 < 250:
                    continue
                dr.line(
                    [(x, y), (x + rr.randrange(-5, 5), y - rr.randrange(1, 12))],
                    rr.choice(["#9a956c", "#828967", "#677259"]),
                )
            for _ in range(68):
                x = rr.gauss(325, 99)
                y = rr.gauss(238, 34)
                length = rr.uniform(17, 89)
                slope = rr.uniform(-0.35, 0.32)
                pts = [
                    (x - length, y - slope * length),
                    (x, y + rr.uniform(-7, 7)),
                    (x + length, y + length * slope),
                ]
                dr.line(pts, "#4e4d3e", rr.randint(3, 11))
                dr.line(
                    [(px, py - 2) for px, py in pts],
                    rr.choice(["#97886a", "#7f6d50", "#b1a181"]),
                    2,
                )
        else:
            for _ in range(2000):
                x = rr.randrange(640)
                y = rr.randrange(126, 420)
                if y < 127 + 8 * math.sin(x / 90):
                    continue
                r = rr.randrange(1, 8)
                dr.ellipse(
                    (x - r, y - r, x + r, y + r),
                    rr.choice(["#5f735a", "#51644e", "#69785b", "#687959"]),
                )
            dr.polygon([(297, 199), (319, 196), (328, 401), (301, 410)], "#8b918c")
            dr.rectangle((276, 254, 338, 320), "#b2b4a9", "#656f6a", 3)
            corners = [(175, 129), (394, 49), (457, 145), (244, 236)]
            dr.polygon(corners, "#364c57", "#c5c6b6", 4)
            for i in range(1, 10):
                t = i / 10
                dr.line(
                    [(175 + 219 * t, 129 - 80 * t), (244 + 213 * t, 236 - 91 * t)],
                    "#8c9ca1",
                    1,
                )
            for j in range(1, 5):
                t = j / 5
                dr.line(
                    [(175 + 69 * t, 129 + 107 * t), (394 + 63 * t, 49 + 96 * t)],
                    "#8c9ca1",
                    1,
                )
            dr.line(
                [(240, 106), (288, 145), (301, 128), (325, 162), (374, 181)],
                "#b9c9c8",
                2,
            )
            dr.line([(373, 181), (365, 197), (341, 204), (329, 253)], "#423f37", 3)
        layer.save(OUT / (kind + ".jpg"), quality=85, optimize=True)


inspection_plates()
