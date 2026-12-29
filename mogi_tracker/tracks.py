"""TRACK PICK DETECTION (this required some galaxy brain activity)

Works for both normal tracks and intermissions! A lap screen
centres the camera on the track, an intermission screen on the middle of the route, so if you mirror the destination through the
centre of the screen you can find out the starting point. Then use the route table to find out which intermission it is!
"""
import collections
import difflib
import logging
import math
import os
import re
import threading
import time
import unicodedata

import cv2
import numpy as np

from . import capture, ocr, paths, track_names

log = logging.getLogger(__name__)

# Rough coordinated of each track on the full world map (1080p)
POS = {
    "Acorn Heights": (955, 93), "Boo Cinema": (1139, 165), "Bowser's Castle": (650, 180),
    "Dry Bones Burnout": (805, 180), "Mario Circuit": (965, 290), "Starview Peak": (1270, 250),
    "Airship Fortress": (490, 335), "Toad's Factory": (810, 370), "Sky-High Sundae": (1423, 369),
    "Dandelion Depths": (1119, 393), "Moo Moo Meadows": (959, 452), "Wario Stadium": (640, 465),
    "DK Pass": (1270, 470), "Shy Guy Bazaar": (464, 549), "Choco Mountain": (800, 570),
    "Cheep Cheep Falls": (1131, 570), "Wario Shipyard": (1440, 595), "Peach Stadium": (960, 627),
    "Desert Hills": (455, 785), "Salty Salty Speedway": (1278, 672), "Mario Bros. Circuit": (600, 665),
    "Crown City": (800, 800), "Rainbow Road": (959, 778), "Faraway Oasis": (1125, 770), "Peach Beach": (1430, 775),
    "Whistlestop Summit": (610, 893), "DK Spaceport": (815, 945), "Koopa Troopa Beach": (956, 908),
    "Great ? Block Ruins": (1316, 903), "Dino Dino Jungle": (1150, 975),
}
SUB = {
    "SNES Mario Circuit 1": "Mario Circuit", "SNES Mario Circuit 2": "Mario Circuit",
    "SNES Mario Circuit 3": "Mario Circuit", "SNES Ghost Valley 1": "Boo Cinema", "SNES Ghost Valley 2": "Boo Cinema",
    "SNES Ghost Valley 3": "Boo Cinema", "SNES Choco Island 1": "Choco Mountain", "SNES Choco Island 2": "Choco Mountain",
    "SNES Koopa Beach 1": "Koopa Troopa Beach", "SNES Vanilla Lake 1": "Sky-High Sundae",
    "Mario Bros. Circuit 2": "Mario Bros. Circuit", "Desert Hills 2": "Desert Hills", "Shy Guy Bazaar 2": "Shy Guy Bazaar",
    "Wario Stadium 2": "Wario Stadium", "Airship Fortress 2": "Airship Fortress", "DK Pass 2": "DK Pass",
    "Koopa Troopa Beach 2": "Koopa Troopa Beach", "Salty Salty Speedway 2": "Salty Salty Speedway",
}
# destination (all 202 routes)
SOURCES = {
    "Mario Bros. Circuit": ["Shy Guy Bazaar", "DK Spaceport", "Desert Hills", "Crown City", "Whistlestop Summit",
                            "Choco Mountain", "Wario Stadium", "Toad's Factory"],
    "Crown City": ["Mario Bros. Circuit", "Desert Hills", "Whistlestop Summit", "Wario Stadium", "Faraway Oasis",
                   "Koopa Troopa Beach", "DK Spaceport", "Peach Stadium", "Choco Mountain", "Moo Moo Meadows"],
    "Whistlestop Summit": ["Crown City", "DK Spaceport", "Desert Hills", "Choco Mountain", "Mario Bros. Circuit"],
    "DK Spaceport": ["Whistlestop Summit", "Koopa Troopa Beach", "Crown City"],
    "Desert Hills": ["Shy Guy Bazaar", "DK Spaceport", "Whistlestop Summit", "Mario Bros. Circuit", "Crown City"],
    "Shy Guy Bazaar": ["Desert Hills", "Mario Bros. Circuit", "Choco Mountain", "Airship Fortress", "Wario Stadium"],
    "Wario Stadium": ["Shy Guy Bazaar", "Crown City", "Choco Mountain", "Mario Bros. Circuit", "Toad's Factory",
                      "Airship Fortress", "Bowser's Castle", "Dry Bones Burnout"],
    "Airship Fortress": ["Wario Stadium", "Bowser's Castle", "Toad's Factory", "Dry Bones Burnout", "Shy Guy Bazaar"],
    "DK Pass": ["Starview Peak", "Cheep Cheep Falls", "Sky-High Sundae", "Dandelion Depths", "Moo Moo Meadows",
                "Wario Shipyard", "Salty Salty Speedway"],
    "Starview Peak": ["DK Pass", "Sky-High Sundae", "Boo Cinema", "Dandelion Depths", "Mario Circuit",
                      "Cheep Cheep Falls", "Wario Shipyard"],
    "Sky-High Sundae": ["Starview Peak", "Wario Shipyard", "Dandelion Depths", "DK Pass"],
    "Wario Shipyard": ["Sky-High Sundae", "DK Pass", "Starview Peak", "Cheep Cheep Falls", "Salty Salty Speedway",
                       "Peach Beach"],
    "Koopa Troopa Beach": ["Great ? Block Ruins", "Dino Dino Jungle", "Faraway Oasis", "Peach Stadium", "Desert Hills",
                           "Whistlestop Summit", "Crown City", "DK Spaceport"],
    "Faraway Oasis": ["Koopa Troopa Beach", "Crown City", "Cheep Cheep Falls", "Dino Dino Jungle", "Peach Stadium",
                      "Great ? Block Ruins", "Salty Salty Speedway", "Peach Beach"],
    "Peach Stadium": ["Mario Circuit", "Moo Moo Meadows", "Toad's Factory", "DK Spaceport", "Koopa Troopa Beach",
                      "Crown City", "Choco Mountain", "Cheep Cheep Falls", "Faraway Oasis"],
    "Peach Beach": ["Salty Salty Speedway", "Great ? Block Ruins", "Dino Dino Jungle", "Faraway Oasis",
                    "Wario Shipyard"],
    "Salty Salty Speedway": ["Peach Beach", "Dino Dino Jungle", "Great ? Block Ruins", "Sky-High Sundae", "DK Pass",
                             "Wario Shipyard", "Cheep Cheep Falls", "Faraway Oasis"],
    "Dino Dino Jungle": ["Salty Salty Speedway", "Peach Beach", "Great ? Block Ruins", "Faraway Oasis",
                         "Koopa Troopa Beach"],
    "Great ? Block Ruins": ["Dino Dino Jungle", "Faraway Oasis", "Peach Beach", "Salty Salty Speedway"],
    "Cheep Cheep Falls": ["Sky-High Sundae", "Peach Stadium", "Salty Salty Speedway", "Faraway Oasis", "DK Pass",
                          "Choco Mountain", "Starview Peak", "Moo Moo Meadows", "Wario Shipyard", "Dandelion Depths"],
    "Dandelion Depths": ["Cheep Cheep Falls", "Moo Moo Meadows", "Starview Peak", "Sky-High Sundae", "DK Pass",
                         "Mario Circuit", "Toad's Factory", "Boo Cinema", "Acorn Heights"],
    "Boo Cinema": ["Dandelion Depths", "Dry Bones Burnout", "Starview Peak", "Acorn Heights", "Mario Circuit"],
    "Dry Bones Burnout": ["Boo Cinema", "Acorn Heights", "Toad's Factory", "Bowser's Castle", "Wario Stadium",
                          "Moo Moo Meadows", "Mario Circuit", "Airship Fortress"],
    "Moo Moo Meadows": ["Choco Mountain", "Toad's Factory", "Crown City", "Mario Circuit", "Dandelion Depths",
                        "Dry Bones Burnout", "DK Pass", "Peach Stadium", "Cheep Cheep Falls"],
    "Choco Mountain": ["Moo Moo Meadows", "Peach Stadium", "Crown City", "Cheep Cheep Falls", "Toad's Factory",
                       "Wario Stadium", "Mario Bros. Circuit", "Whistlestop Summit", "Shy Guy Bazaar", "Bowser's Castle"],
    "Toad's Factory": ["Choco Mountain", "Moo Moo Meadows", "Mario Bros. Circuit", "Peach Stadium", "Mario Circuit",
                       "Dandelion Depths", "Bowser's Castle", "Wario Stadium", "Airship Fortress", "Dry Bones Burnout",
                       "Acorn Heights"],
    "Bowser's Castle": ["Toad's Factory", "Dry Bones Burnout", "Airship Fortress", "Wario Stadium", "Choco Mountain",
                        "Mario Circuit"],
    "Acorn Heights": ["Mario Circuit", "Boo Cinema", "Dandelion Depths", "Dry Bones Burnout", "Toad's Factory"],
    "Mario Circuit": ["Acorn Heights", "Boo Cinema", "Dry Bones Burnout", "Toad's Factory", "Bowser's Castle",
                      "Moo Moo Meadows", "Dandelion Depths", "Starview Peak"],
    "Rainbow Road": ["Peach Stadium"],
}
ABBR = {
    "Mario Bros. Circuit": "MBC", "Crown City": "CC", "Whistlestop Summit": "WS", "DK Spaceport": "DKS",
    "Desert Hills": "rDH", "Shy Guy Bazaar": "rSGB", "Wario Stadium": "rWS", "Airship Fortress": "rAF",
    "DK Pass": "rDKP", "Starview Peak": "SP", "Sky-High Sundae": "rSHS", "Wario Shipyard": "rWSh",
    "Koopa Troopa Beach": "rKTB", "Faraway Oasis": "FO", "Peach Stadium": "PS", "Peach Beach": "rPB",
    "Salty Salty Speedway": "SSS", "Dino Dino Jungle": "rDDJ", "Great ? Block Ruins": "GBR", "Cheep Cheep Falls": "CCF",
    "Dandelion Depths": "DD", "Boo Cinema": "BCi", "Dry Bones Burnout": "DBB", "Moo Moo Meadows": "rMMM",
    "Choco Mountain": "rCM", "Toad's Factory": "rTF", "Bowser's Castle": "BC", "Acorn Heights": "AH",
    "Mario Circuit": "rMC", "Rainbow Road": "RR",
    "SNES Vanilla Lake 1": "rVL1", "SNES Koopa Beach 1": "rKB1", "SNES Ghost Valley 1": "rGV1",
    "SNES Ghost Valley 2": "rGV2", "SNES Ghost Valley 3": "rGV3", "SNES Choco Island 1": "rCI1",
    "SNES Choco Island 2": "rCI2", "SNES Mario Circuit 1": "rMC1", "SNES Mario Circuit 2": "rMC2",
    "SNES Mario Circuit 3": "rMC3", "Mario Bros. Circuit 2": "MBC2", "Desert Hills 2": "rDH2", "Shy Guy Bazaar 2": "rSGB2",
    "Wario Stadium 2": "rWS2", "Airship Fortress 2": "rAF2", "DK Pass 2": "rDKP2", "Koopa Troopa Beach 2": "rKTB2",
    "Salty Salty Speedway 2": "SSS2",
}
# pointer location (x, y, which end) on some weird intermissions
SEEN_TIPS = {
    ("Acorn Heights", "Boo Cinema"): (1651, 687, -1),
    ("Peach Stadium", "Crown City"): (1378, 770, -1),
    ("Moo Moo Meadows", "Peach Stadium"): (1509, 770, -1),
    ("Mario Circuit", "Peach Stadium"): (1506, 788, -1),        # same direction as Moo Moo Meadows
    ("Crown City", "Peach Stadium"): (1640, 306, 1),
    ("DK Spaceport", "Peach Stadium"): (1588, 306, 1),          # same direction as Crown City
    ("Salty Salty Speedway", "DK Pass"): (1503, 305, 1),
    ("Great ? Block Ruins", "Salty Salty Speedway"): (1484, 304, 1),
    ("Crown City", "Koopa Troopa Beach"): (1641, 740, -1),
    ("Desert Hills", "Koopa Troopa Beach"): (1705, 652, -1),
    ("DK Pass", "Cheep Cheep Falls"): (1385, 734, -1),
    ("Sky-High Sundae", "Cheep Cheep Falls"): (1341, 733, -1),  # same direction as DK Pass
    ("Desert Hills", "Mario Bros. Circuit"): (1637, 330, 1),
    ("Choco Mountain", "Mario Bros. Circuit"): (1363, 700, -1),
    ("Dry Bones Burnout", "Mario Circuit"): (1645, 722, -1),
    ("Bowser's Castle", "Mario Circuit"): (1683, 668, -1),
    ("Great ? Block Ruins", "Peach Beach"): (1612, 306, 1),
    ("Dino Dino Jungle", "Peach Beach"): (1675, 346, 1),
}
TIP_MATCH = 10
NAMES = list(POS) + list(SUB)

# Loading screen geometry
CENTER = np.array([1509.0, 518.0])
LAP_TIP = (1509, 407)
WIDE_SHIFT, WIDE_X = 549, 1235
LAP_SLACK = (30, 50)
TIP_TO_TRACK = {1: (70, 145), -1: (60, 115)}
SCREEN_REACH, SCREEN_GROW = 420, 150
LENGTH_SLACK = 1.35
LABEL_H = (44, 58)
MATCH = 0.8                            # name similarity
TRUST = 3.0


# Unicode confusables.txt
_TWINS = str.maketrans("АВЕКМНОРСТХаеорсух" "๐一丫丶丿二亻八力匕卜厶口囗夕工彐礻",
                       "ABEKMHOPCTXaeopcyx" "o—Y\\/ニイハカヒトムロロタエヨネ")


def _norm(s):
    s = unicodedata.normalize("NFKC", s).translate(_TWINS).lower()
    return "".join(ch for ch in s if unicodedata.category(ch)[0] in "LNM")


_SPELLINGS = list({_norm(n): name for name in NAMES for n in (name,) + track_names.LOCAL.get(name, ())}.items())
_EXACT = dict(_SPELLINGS)
# one matcher per spelling
_MATCHERS = [(difflib.SequenceMatcher(None, "", n), n, name) for n, name in _SPELLINGS]
_match_lock = threading.Lock()


def match(text):
    t = _norm(text)
    if not t:
        return None, 0.0
    if t in _EXACT:
        return _EXACT[t], 1.0
    with _match_lock:
        for m, _, _ in _MATCHERS:
            m.set_seq1(t)
        # most likely first by an upper bound of the similarity
        seqs = sorted(((m.real_quick_ratio(), i) for i, (m, _, _) in enumerate(_MATCHERS)), key=lambda x: (-x[0], x[1]))
        best_of, top = {}, 0.0
        for bound, i in seqs:
            if bound < top - 0.03:
                break
            m, n, name = _MATCHERS[i]
            if m.quick_ratio() < top - 0.03:
                continue
            s = m.ratio()
            top = max(top, s)
            if s > best_of.get(name, (-1.0,))[0]:
                best_of[name] = (s, n)
    scored = sorted(((s, name, n) for name, (s, n) in best_of.items() if s >= top - 0.03), reverse=True)
    best, name, _ = scored[0]
    if best < 1:
        tied = [(name, n) for s, name, n in scored if best - s < 0.03]
        if len(tied) > 1:
            # numbered versions of a track
            bases = {n.rstrip("0123456789") for _, n in tied}
            digit = t[-1] if t[-1].isdigit() else ""
            pick = [name for name, n in tied if n[-1:] == digit] if digit else \
                [name for name, n in tied if not n[-1:].isdigit()]
            if len(bases) > 1 or len(pick) != 1:
                return None, best
            name = pick[0]
    return name, best


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "track"

# label
BLACK = (18, 30, 45)
# LAST TRY
STRICT_BLACK = 6
LABEL_W = (60, 700)                    # a short Chinese name is apparently still narrower than any English one
SOLID = 0.6
BRIGHT = (0.05, 0.5)


def _solid(m):
    pad = cv2.copyMakeBorder((~m).astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=1)
    cv2.floodFill(pad, None, (0, 0), 0)
    return m | (pad[1:-1, 1:-1] > 0)


def find_label(img):
    """(x, y, w, h, black) of the track name label or None"""
    x0 = img.shape[1] * 40 // 100
    area = img[60:, x0:]
    blue, green, red = cv2.split(area)
    darkest = cv2.max(cv2.max(blue, green), red)
    for black in BLACK + (STRICT_BLACK,):
        dark = (darkest < black).astype(np.uint8)
        if black != STRICT_BLACK:
            dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((9, 15), np.uint8))
        else:
            dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        _, lab, st, _ = cv2.connectedComponentsWithStats(dark)
        widths, heights = st[1:, 2], st[1:, 3]
        fits = ((heights >= LABEL_H[0]) & (heights <= LABEL_H[1]) &
                (widths >= LABEL_W[0]) & (widths <= LABEL_W[1]))
        best = None
        for k in np.flatnonzero(fits) + 1:
            x, y, w, h, _ = st[k]
            solid = _solid(lab[y:y + h, x:x + w] == k)
            if solid.mean() < SOLID:
                continue
            bright = cv2.inRange(area[y:y + h, x:x + w], (151,) * 3, (255,) * 3)
            text = ((bright != 0) & solid).sum() / solid.sum()
            if BRIGHT[0] < text < BRIGHT[1] and (best is None or w * h > best[2] * best[3]):
                best = (x + x0, y + 60, w, h, black)
        if best:
            return best
    return None


def pointer(img, box):
    x, y, w, h = box[:4]
    dark = img[y:y + h, x:x + w].max(axis=2) < (box[4] if len(box) > 4 else BLACK[-1])
    thin = dark.mean(axis=1) < 0.15
    if thin.all():
        return 0, None
    top = int(np.argmin(thin))
    bottom = int(np.argmin(thin[::-1]))
    if max(top, bottom) < 5:
        return 0, None
    near = dark[top - 4:top] if top > bottom else dark[h - bottom:h - bottom + 4]
    c = w // 2
    cols = np.nonzero(near[:, c - 25:c + 26].mean(axis=0) > 0.5)[0]
    if not len(cols) or not 5 <= cols[-1] - cols[0] <= 30:
        return 0, None
    mid = c - 25 + (cols[0] + cols[-1]) // 2
    beside = np.hstack([near[:, max(0, mid - 40):max(0, mid - 22)], near[:, mid + 22:mid + 40]]).mean()
    if beside > 0.3:
        return 0, None
    return (1 if bottom > top else -1), x + mid


def read_label(img, box):
    x, y, w, h = box[:4]
    crop = cv2.resize(img[y:y + h, x:x + w], None, fx=ocr.CROP_H / h, fy=ocr.CROP_H / h, interpolation=cv2.INTER_AREA)
    return ocr.get_reader().recognise([crop])[0]


# route
def _fit(v, m):
    """Check how well v fits m (direction, and the length give or take how far the camera zoomed out)"""
    turn = abs((math.degrees(math.atan2(v[1], v[0]) - math.atan2(m[1], m[0])) + 180) % 360 - 180)
    expected = SCREEN_REACH * (1 - math.exp(-float(np.hypot(*m)) / SCREEN_GROW))
    off = max(0.0, abs(math.log(max(float(np.hypot(*v)), 1.0) / expected)) - math.log(LENGTH_SLACK))
    return turn / 15 + off / 0.15


def route_start(dest, tip, side):
    tip = np.asarray(tip, float)
    lo, hi = TIP_TO_TRACK[side]
    vs = [2 * (CENTER - (tip + np.array([0.0, side * k]))) for k in range(lo, hi + 1, 5)]
    scored = sorted((round(min(_fit(v, np.subtract(POS[src], POS[dest]).astype(float)) for v in vs), 2), src)
                    for src in SOURCES.get(dest, []))
    seen = sorted((float(np.hypot(*(tip - (x, y)))), src) for (src, d), (x, y, s) in SEEN_TIPS.items()
                  if d == dest and s == side)
    if seen and seen[0][0] <= TIP_MATCH:
        src = seen[0][1]
        return src, [(0.0, src)] + [c for c in scored if c[1] != src]
    if not scored or scored[0][0] > TRUST:
        return None, scored
    return scored[0][1], scored


def read_loading(img):
    box = find_label(img)
    if not box:
        return None
    side, tip_x = pointer(img, box)
    if not side:
        return None
    text, conf = read_label(img, box)
    if conf < 0.5:
        return None
    name, sim = match(text)
    if len(_norm(text)) < 3 and sim < MATCH:
        return None
    if name is None and sim >= MATCH:
        return None
    track = name if sim >= MATCH else None
    x, y, w, h = box[:4]
    tip = np.array([tip_x, y + h if side > 0 else y], float)
    if tip[0] < WIDE_X:
        tip[0] += WIDE_SHIFT
    lap = (side > 0 and abs(tip[0] - LAP_TIP[0]) <= LAP_SLACK[0] and abs(tip[1] - LAP_TIP[1]) <= LAP_SLACK[1]) \
        or track in SUB                    # no intermissions to sub-courses (at least for now)
    out = {"track": track, "text": text.strip(), "route": not lap, "from": None, "tip": tuple(tip), "side": side}
    if not lap and track in SOURCES:
        out["from"] = route_start(track, tip, side)[0]
    return out


# vote card
def _yellow(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (20, 101, 171), (34, 255, 255)) != 0   # paler in clips


CARD = (230, 148)
GRID = ((16, 236.6, 8), (26, 176, 6))
GRID_SLACK, SIZE_SLACK = 10, 14


def _on_grid(box):
    x, y, w, h = box
    if abs(w - CARD[0]) > SIZE_SLACK or abs(h - CARD[1]) > SIZE_SLACK:
        return False
    for v, (first, pitch, last) in zip((x, y), GRID):
        k = round((v - first) / pitch)
        if not 0 <= k <= last or abs(v - (first + k * pitch)) > GRID_SLACK:
            return False
    return True


def highlighted_cards(img):
    small = cv2.resize(img, (960, 540), interpolation=cv2.INTER_AREA)
    # the cc badge breaks the frame at a corner (in a blurry picture all the way through): close small gaps
    yellow = cv2.morphologyEx(_yellow(small).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    _, _, st, _ = cv2.connectedComponentsWithStats(yellow)
    components = st[1:]
    hollow = components[:, 4] < 0.45 * components[:, 2] * components[:, 3]
    boxes = [(2 * x, 2 * y, 2 * w, 2 * h) for x, y, w, h, _ in components[hollow]]
    return [b for b in boxes if _on_grid(b)]


CARD_INSET = 4


def framed(img, box):
    x, y, w, h = box
    m = _yellow(img[y:y + h, x:x + w])
    ring = np.ones(m.shape, bool)
    ring[8:-8, 8:-8] = False
    return m[ring].mean() > 0.1


def card_art(img, box):
    x, y, w, h = box
    i = CARD_INSET
    return img[y + i:y + h - i, x + i:x + w - i].copy()


CARD_ART = (204, 124)
_HALF = ((0.0, 49.5), (0.7, 36.5), (1.4, 27.5), (2.4, 19.5), (3.2, 16.5), (4.4, 13.5), (5.6, 11.5), (7.1, 9.5))
CARD_CORNER = _HALF + tuple((y, x) for x, y in reversed(_HALF))
BORDER_BAND = 3
CARD_EDGE = 8
_ring = None


def card_outline(inset=0.0):
    w, h = CARD_ART
    sx, sy = (w - 2 * inset) / w, (h - 2 * inset) / h
    pts = (list(CARD_CORNER) + [(w - x, y) for x, y in reversed(CARD_CORNER)]
           + [(w - x, h - y) for x, y in CARD_CORNER] + [(x, h - y) for x, y in reversed(CARD_CORNER)])
    return [(inset + x * sx, inset + y * sy) for x, y in pts]


def mask_svg():
    w, h = CARD_ART
    path = " ".join(f"{x:.2f},{y:.2f}" for x, y in card_outline(0.5))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" preserveAspectRatio="none">'
            f'<polygon points="{path}"/></svg>')


def _border_ring():
    global _ring
    if _ring is None:
        w, h = CARD_ART
        pad, s = BORDER_BAND + 1, 4
        shape = np.zeros(((h + 2 * pad) * s, (w + 2 * pad) * s), np.uint8)
        cv2.fillPoly(shape, [np.round((np.array(card_outline()) + pad) * s).astype(np.int32)], 255)
        grow = np.ones((2 * BORDER_BAND * s + 1,) * 2, np.uint8)
        area = lambda m: cv2.resize(m.astype(np.float32), (w + 2 * pad, h + 2 * pad), interpolation=cv2.INTER_AREA)
        inner, outer = area(shape - cv2.erode(shape, grow)), area(cv2.dilate(shape, grow) - shape)
        _ring = (inner / inner.sum() - outer / outer.sum()).astype(np.float32), pad
    return _ring


def to_border(art):
    # TIL what a squircle is
    w, h = CARD_ART
    ring, pad = _border_ring()
    more = max(2, w + 2 - art.shape[1], h + 2 - art.shape[0])
    art = cv2.copyMakeBorder(art, more, more, more, more, cv2.BORDER_REPLICATE)
    grey = cv2.copyMakeBorder(art.min(axis=2).astype(np.float32), pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    _, _, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(grey, ring, cv2.TM_CCORR))
    return art[y:y + h, x:x + w].copy()


# watcher
RATE = 3
PICKED_SECONDS = 1.5
DROPOUT = 0.7
KEEP_SECONDS = 12.0      # frames kept to find the track vote card before it was highlighted
CLEAN_FRAMES = 7
SCREEN_GAP = 8.0
AGREE = 2
AGREE_UNKNOWN = 4
MOVED = 25
ICON_SECONDS = 120


def _near(a, b, slack=20):
    return a is not None and b is not None and abs(a[0] - b[0]) <= slack and abs(a[1] - b[1]) <= slack


class Reader:

    def __init__(self, found):
        self._found = found
        self._frames = collections.deque()
        self._card, self._card_since, self._card_seen, self._picked = None, None, None, False
        self._icon = None                    # (time, card art) ((last pick))
        self._reads, self._last_label, self._sent = [], None, False
        self._shown, self._after = None, []

    def step(self, t, img):
        self._remember(t, img)
        self._vote(t, img)
        self._loading(t, img)

    def _remember(self, t, img):
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if ok:
            self._frames.append((t, jpg))
        while self._frames and t - self._frames[0][0] > KEEP_SECONDS:
            self._frames.popleft()

    def _vote(self, t, img):
        cards = highlighted_cards(img)
        card = cards[0] if len(cards) == 1 else None
        if card is None:
            if self._card is not None and t - self._card_seen > DROPOUT:
                self._card, self._picked = None, False
            return
        if not _near(card, self._card):
            self._card, self._card_since, self._picked = card, t, False
        self._card_seen = t
        if self._picked or t - self._card_since < PICKED_SECONDS:
            return
        self._picked = True
        arts = []
        for _, jpg in reversed(self._frames):
            old = cv2.imdecode(jpg, cv2.IMREAD_COLOR)
            if old is not None and old.shape == img.shape and not framed(old, card):
                art = card_art(old, card)
                if card_edge(art) >= CARD_EDGE:
                    arts.append(art)
        arts = sorted(arts, key=_haze)[:CLEAN_FRAMES]
        self._icon = (t, to_border(np.median(np.stack(arts), axis=0).astype(np.uint8))) if arts else None
        log.info("track vote: picked card at %s, icon from %d of %d frames", card[:2], len(arts), len(self._frames))

    @staticmethod
    def _key(r):
        return r["track"] or _norm(r["text"]), r["route"]

    def _other(self, r):
        tip = self._shown[1]
        return tip is not None and r.get("tip") is not None and float(np.hypot(*np.subtract(r["tip"], tip))) > MOVED

    def _loading(self, t, img):
        seen = read_loading(img)
        if seen is None:
            if self._last_label is not None and t - self._last_label > SCREEN_GAP:
                self._reads, self._last_label, self._sent, self._after = [], None, False, []
            return
        self._last_label = t
        if self._sent: 
            self._after = (self._after + [seen])[-AGREE_UNKNOWN:] if self._other(seen) else []
            if len(self._after) < AGREE_UNKNOWN or not all(self._key(r) == self._key(self._after[-1]) for r in self._after):
                return
            self._reads, self._sent, self._after = self._after[:-1], False, []
        self._reads.append(seen)
        key = self._key
        common, count = collections.Counter(map(key, self._reads)).most_common(1)[0]
        agreeing = [r for r in self._reads if key(r) == common]
        if count < (AGREE if agreeing[0]["track"] else AGREE_UNKNOWN):
            return
        starts = collections.Counter(r["from"] for r in agreeing).most_common(1)[0][0]
        sides = [r for r in agreeing if r.get("tip") is not None and r["side"] == agreeing[0].get("side")]
        if agreeing[0]["route"] and agreeing[0]["track"] in SOURCES and sides:
            tip = np.median([r["tip"] for r in sides], axis=0)
            starts = route_start(agreeing[0]["track"], tip, sides[0]["side"])[0]
        texts = collections.Counter(r["text"] for r in agreeing).most_common(1)[0][0]
        icon = self._icon[1] if self._icon and t - self._icon[0] <= ICON_SECONDS else None
        self._icon, self._sent = None, True
        tips = [r["tip"] for r in agreeing if r.get("tip") is not None]
        self._shown = (common, tuple(np.median(tips, axis=0)) if tips else None)
        if icon is None:
            self._no_pick()
        self._found({"track": agreeing[0]["track"], "text": texts, "route": agreeing[0]["route"], "from": starts,
                     "icon": icon})

    def _no_pick(self):
        frames = [cv2.imdecode(jpg, cv2.IMREAD_COLOR) for _, jpg in self._frames]
        cards = [highlighted_cards(f) for f in frames if f is not None]
        log.info("track: no vote pick seen, highlighted cards in %d of %d recent frames", sum(map(bool, cards)),
                 len(cards))


class Watcher:

    def __init__(self, source, monitor, camera, found, error):
        self.source, self.monitor, self.camera = source, monitor, camera
        self._reader = Reader(found)
        self._error = error
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="tracks", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()

    def _run(self):
        try:
            tidy_icons()
        except Exception:
            log.exception("could not recut the track icons")
        feed = capture.Feed(self.source, self.monitor, self.camera, stopped=self._stop.is_set)
        failing = False
        try:
            while not self._stop.is_set():
                t0 = time.monotonic()
                try:
                    frame = feed.grab(0)
                    if frame is None:
                        break
                except capture.CaptureError as e:
                    if not failing:
                        self._error(str(e))
                    failing = True
                    self._stop.wait(5)
                    continue
                if failing:
                    failing = False
                    self._error("")
                img = ocr.to_bgr(np.ascontiguousarray(frame))
                if img is not None:
                    self._reader.step(t0, img)
                self._stop.wait(max(0.0, 1 / RATE - (time.monotonic() - t0)))
        except Exception:
            log.exception("track detection stopped")
            self._error("Track detection stopped working, see tracker.log")
        finally:
            feed.close()


# icons
def icons_dir():
    folder = paths.data_dir() / "track_icons"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def icon_path(name):
    return icons_dir() / f"{slug(name)}.jpg"


def _haze(art):
    return float(np.percentile(art[20:-20, 25:-25].min(axis=2), 10))


def card_edge(art):
    w, h = CARD_ART
    ring, pad = _border_ring()
    more = pad + max(0, w - art.shape[1], h - art.shape[0])
    grey = cv2.copyMakeBorder(art.min(axis=2).astype(np.float32), more, more, more, more, cv2.BORDER_REPLICATE)
    return float(cv2.matchTemplate(grey, ring, cv2.TM_CCORR).max())


def save_icon(name, art):
    """Keep the newest capture of a track pick in case of bad captures"""
    path = icon_path(name)
    if art is None or not art.size:
        return False
    if card_edge(art) < CARD_EDGE:
        log.info("track icon for %s not saved: no card", name)
        return False
    ok, jpg = cv2.imencode(".jpg", art, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        return False
    try:
        path.write_bytes(jpg.tobytes())
        return True
    except OSError as e:
        log.warning("could not save track icon: %s", e)
        return False


def tidy_icons():
    for path in icons_dir().glob("*.jpg"):
        img = cv2.imread(str(path))
        if img is None:
            continue
        try:
            if card_edge(img) < CARD_EDGE:
                path.unlink()
                log.info("removed track icon %s: no card", path.name)
                continue
            if img.shape[1::-1] == CARD_ART:
                continue
            ok, jpg = cv2.imencode(".jpg", to_border(img), [cv2.IMWRITE_JPEG_QUALITY, 88])
            if ok:
                path.write_bytes(jpg.tobytes())
        except OSError as e:
            log.warning("could not tidy %s: %s", path.name, e)


def _icon_url(filename, mtime):
    return f"/track-icon/{filename}?{int(mtime)}"


def icon_url(name):
    path = icon_path(name)
    return _icon_url(path.name, path.stat().st_mtime) if path.exists() else None


def icon_urls(names):
    filenames = {name: f"{slug(name)}.jpg" for name in names}
    if not filenames:
        return {}
    wanted = set(filenames.values())
    urls = {}
    try:
        with os.scandir(icons_dir()) as entries:
            for entry in entries:
                filename = os.path.normcase(entry.name)
                if filename in wanted:
                    try:
                        urls[filename] = _icon_url(filename, entry.stat().st_mtime)
                    except OSError:
                        continue  # removed while scanning
    except FileNotFoundError:
        return {}
    except OSError:
        log.warning("could not list track icons", exc_info=True)
    return {name: urls.get(filename) for name, filename in filenames.items()}
