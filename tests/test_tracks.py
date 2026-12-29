import os
import time
from contextlib import nullcontext
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from mogi_tracker import controller, records, settings, track_names, tracks
from mogi_tracker.session import Session


# names
@pytest.mark.parametrize("read, name", [("sNEs VanilIa Lake1", "SNES Vanilla Lake 1"), ("Cheep Cheep FaIIs", "Cheep Cheep Falls"),
                                        ("Great? Block Ruins", "Great ? Block Ruins"), ("sNE Ghost aIley1", "SNES Ghost Valley 1"),
                                        ("Boo Cinema", "Boo Cinema")])
def test_match_misread_names(read, name):
    got, similarity = tracks.match(read)
    assert got == name and similarity >= tracks.MATCH


def test_reject_unknown_name():
    assert tracks.match("Lakitu Lagoon")[1] < tracks.MATCH


def test_unique_abbreviations():
    assert set(tracks.ABBR) == set(tracks.NAMES) and len(set(tracks.ABBR.values())) == len(tracks.ABBR)


def test_main_course_routes():
    assert sum(map(len, tracks.SOURCES.values())) == 202
    assert set(tracks.SOURCES) == set(tracks.POS)
    assert all(src in tracks.POS for srcs in tracks.SOURCES.values() for src in srcs)
    assert not set(tracks.SUB) & set(tracks.POS) and set(tracks.SUB.values()) <= set(tracks.POS)


# routes
def tip_for(dest, src, side=-1, k=90, stretch=1.0):
    m = np.subtract(tracks.POS[src], tracks.POS[dest]).astype(float)
    w = float(np.hypot(*m))
    v = m / w * tracks.SCREEN_REACH * (1 - np.exp(-w / tracks.SCREEN_GROW)) * stretch
    return tracks.CENTER - v / 2 - np.array([0.0, side * k])


@pytest.mark.parametrize("stretch", [0.85, 1.0, 1.2])     # camera zoom variation
def test_route_start_from_map(monkeypatch, stretch):
    monkeypatch.setattr(tracks, "SEEN_TIPS", {})
    for dest, srcs in tracks.SOURCES.items():
        for src in srcs:
            for side, k in ((-1, 70), (-1, 105), (1, 80), (1, 135)):
                assert tracks.route_start(dest, tip_for(dest, src, side, k, stretch), side)[0] == src, (src, dest)


def test_recorded_route_positions():
    for (src, dest), (x, y, side) in tracks.SEEN_TIPS.items():
        assert tracks.route_start(dest, (x + 3, y - 4), side)[0] == src


def test_reject_unknown_direction(monkeypatch):
    monkeypatch.setattr(tracks, "SEEN_TIPS", {})
    assert tracks.route_start("Boo Cinema", tracks.CENTER - (300, 0) + (0, 90), -1)[0] is None


def test_prefer_recorded_route(monkeypatch):
    tip = tip_for("Peach Stadium", "Moo Moo Meadows")
    assert tracks.route_start("Peach Stadium", tip, -1)[0] == "Moo Moo Meadows"
    monkeypatch.setitem(tracks.SEEN_TIPS, ("Mario Circuit", "Peach Stadium"), (*tip, -1))
    assert tracks.route_start("Peach Stadium", tip, -1)[0] == "Mario Circuit"


def label_frame(x, y, w, pointer):
    img = np.full((1080, 1920, 3), (60, 120, 40), np.uint8)
    body_y = y if pointer > 0 else y + 12
    cv2.rectangle(img, (x, body_y), (x + w, body_y + 38), (0, 0, 0), -1)
    cx = x + w // 2
    tri = [(cx - 9, body_y + 38), (cx + 9, body_y + 38), (cx, body_y + 50)] if pointer > 0 else \
        [(cx - 9, body_y), (cx + 9, body_y), (cx, body_y - 12)]
    cv2.fillPoly(img, [np.array(tri)], (0, 0, 0))
    cv2.putText(img, "Boo Cinema", (x + 12, body_y + 30), cv2.FONT_HERSHEY_DUPLEX, 1.0, (255, 255, 255), 2)
    return img


def test_label_pointer_direction():
    down = label_frame(1400, 357, 220, 1)
    box = tracks.find_label(down)
    assert box and abs(box[0] - 1400) <= 2 and abs(box[1] - 357) <= 2
    side, tip_x = tracks.pointer(down, box)
    assert side == 1 and abs(tip_x - 1510) <= 2
    up = label_frame(1560, 687, 180, -1)
    assert tracks.pointer(up, tracks.find_label(up))[0] == -1


def test_short_dense_label():
    img = label_frame(1500, 357, 84, 1)                 # three Chinese characters: narrower than any English name
    img[357:395, 1500:1585] = 0
    for k in range(3):                                 # bold, boxy glyphs leave big holes in the dark label
        gx = 1510 + 22 * k
        cv2.rectangle(img, (gx, 366), (gx + 17, 386), (255, 255, 255), 3)
        cv2.line(img, (gx, 376), (gx + 17, 376), (255, 255, 255), 3)
        cv2.line(img, (gx + 8, 362), (gx + 8, 390), (255, 255, 255), 3)
    box = tracks.find_label(img)
    assert box and abs(box[0] - 1500) <= 2 and tracks.pointer(img, box)[0] == 1


def test_thin_grey_label():
    img = label_frame(1400, 357, 220, 1)
    img[357:395, 1400:1621] = 0
    for k in range(9):                                 # thin, slightly dim strokes (Thai at this size)
        gx = 1414 + 21 * k
        cv2.ellipse(img, (gx + 6, 378), (6, 8), 0, 0, 300, (175, 175, 175), 2)
    box = tracks.find_label(img)
    assert box and abs(box[0] - 1400) <= 2 and tracks.pointer(img, box)[0] == 1


def test_label_on_dark_map():
    img = label_frame(1400, 357, 220, 1)
    rng = np.random.default_rng(0)
    ground = rng.integers(8, 26, (685, 760, 1), dtype=np.uint8)      # darkened footage
    near = np.linspace(0.35, 0.03, 8)[:, None, None]                  # black speckles
    ground[rng.random(ground.shape) < np.vstack([near, np.full((677, 1, 1), 0.03)])] = 2
    img[395:, 1160:] = np.repeat(ground, 3, axis=2)
    img[430:, 1200:] = 2
    for x in (1420, 1460, 1580):
        cv2.line(img, (x, 395), (x + 15, 430), (2, 2, 2), 1)
    cv2.fillPoly(img, [np.array([(1501, 395), (1519, 395), (1510, 407)])], (0, 0, 0))
    box = tracks.find_label(img)
    assert box and abs(box[0] - 1400) <= 2 and box[3] <= tracks.LABEL_H[1]
    side, tip_x = tracks.pointer(img, box)
    assert side == 1 and abs(tip_x - 1510) <= 2


def test_no_label_on_plain_frame():
    assert tracks.find_label(np.full((1080, 1920, 3), 90, np.uint8)) is None


@pytest.fixture
def reads_as(monkeypatch):
    def set_text(text):
        monkeypatch.setattr(tracks, "read_label", lambda img, box: (text, 0.99))
    return set_text


def test_lap_has_no_start(reads_as):
    reads_as("Boo Cinema")
    seen = tracks.read_loading(label_frame(1419, 357, 180, 1))
    assert {k: seen[k] for k in ("track", "text", "route", "from")} == \
        {"track": "Boo Cinema", "text": "Boo Cinema", "route": False, "from": None}


def test_detect_route_start(reads_as):
    reads_as("Boo Cinema")
    seen = tracks.read_loading(label_frame(1556, 687, 182, -1))
    assert seen["route"] and seen["from"] == "Acorn Heights"


def test_center_map_without_scoreboard(reads_as):
    reads_as("Boo Cinema")
    lap = tracks.read_loading(label_frame(1419 - tracks.WIDE_SHIFT, 357, 180, 1))
    assert not lap["route"]
    route = tracks.read_loading(label_frame(1556 - tracks.WIDE_SHIFT, 687, 182, -1))
    assert route["route"] and route["from"] == "Acorn Heights"


def test_preserve_unknown_track_text(reads_as):
    reads_as("Lakitu Lagoon")
    seen = tracks.read_loading(label_frame(1419, 357, 180, 1))
    assert seen["track"] is None and seen["text"] == "Lakitu Lagoon" and not seen["from"]


def vote_frame(art_shade, framed_at=None, gleam=False):
    img = np.full((1080, 1920, 3), (120, 90, 60), np.uint8)
    card = np.array(tracks.card_outline())
    for x in range(16, 1900, 236):
        at = np.array([x + 13, 26 + 12])
        cv2.fillPoly(img, [np.round(card + at).astype(np.int32)], (245, 245, 245))
        cv2.fillPoly(img, [np.round(np.array(tracks.card_outline(6)) + at).astype(np.int32)], (art_shade, 60, 200))
    if gleam:
        cv2.line(img, (1438, 26), (1668, 174), (255, 255, 255), 40)
    if framed_at is not None:
        cv2.rectangle(img, (framed_at, 26), (framed_at + 230, 26 + 148), (30, 210, 250), 8)
    return img


def test_icon_before_highlight(monkeypatch):
    monkeypatch.setattr(tracks, "read_loading", lambda img: None)
    got = []
    r = tracks.Reader(got.append)
    t = 0.0
    for k in range(6):
        r.step(t, vote_frame(100, gleam=k == 5))
        t += 1 / 3
    for x in (16, 724, 1438, 1438, 1438, 1438, 1438, 1438, 1438):
        r.step(t, vote_frame(100, framed_at=x))
        t += 1 / 3
    assert r._icon is not None
    icon = r._icon[1]
    h, w = icon.shape[:2]
    assert not tracks._yellow(icon).any()
    art = icon[35:h - 35, 35:w - 35]
    assert art.min(axis=2).max() < 230 and abs(int(np.median(art[..., 0])) - 100) <= 3
    assert (w, h) == tracks.CARD_ART
    assert (icon[h // 2, :5].min(axis=1) > 200).all() and (icon[h // 2, -5:].min(axis=1) > 200).all()
    assert (icon[:5, w // 2].min(axis=1) > 200).all() and (icon[-5:, w // 2].min(axis=1) > 200).all()
    assert icon[1, 1].min() < 200


def test_icon_from_clearest_frames(monkeypatch):
    monkeypatch.setattr(tracks, "read_loading", lambda img: None)
    r = tracks.Reader(lambda seen: None)
    white = np.full((1080, 1920, 3), 255, np.uint8)
    t = 0.0
    for k in range(11):
        frame = vote_frame(100)
        r.step(t, frame if k < 6 else cv2.addWeighted(frame, 0.5, white, 0.5, 0))
        t += 1 / 3
    for _ in range(7):
        r.step(t, vote_frame(100, framed_at=1438))
        t += 1 / 3
    icon = r._icon[1]
    h, w = icon.shape[:2]
    assert abs(int(np.median(icon[35:h - 35, 35:w - 35, 0])) - 100) <= 3


def test_one_pick_per_loading_screen(monkeypatch):
    seen = {"track": "Boo Cinema", "text": "Boo Cinema", "route": True, "from": "Acorn Heights"}
    frames = [None, seen, seen, seen, seen, None]
    calls = iter(frames + [None] * 40 + [seen, seen])
    monkeypatch.setattr(tracks, "read_loading", lambda img: next(calls))
    monkeypatch.setattr(tracks, "highlighted_cards", lambda img: [])
    got = []
    r = tracks.Reader(got.append)
    r._icon = (0.0, np.zeros((100, 180, 3), np.uint8))
    img = np.zeros((1080, 1920, 3), np.uint8)
    for k in range(len(frames) + 42):
        r.step(k / 3, img)
    assert len(got) == 2
    assert got[0]["from"] == "Acorn Heights" and got[0]["icon"] is not None and got[1]["icon"] is None


def test_back_to_back_loading_screens(monkeypatch):
    first = {"track": "Mario Circuit", "text": "Mario Circuit", "route": True, "from": "Dry Bones Burnout",
             "tip": (1645, 722), "side": -1}
    floating = dict(first, tip=(1645, 726))
    second = dict(first, tip=(1683, 668), **{"from": "Bowser's Castle"})
    reads = [first, floating, first, floating] + [second] * 5
    calls = iter(reads)
    monkeypatch.setattr(tracks, "read_loading", lambda img: next(calls))
    monkeypatch.setattr(tracks, "highlighted_cards", lambda img: [])
    got = []
    r = tracks.Reader(got.append)
    for k in range(len(reads)):
        r.step(k / 3, np.zeros((1080, 1920, 3), np.uint8))
    assert [g["from"] for g in got] == ["Dry Bones Burnout", "Bowser's Castle"]


def test_ignore_misread_track_number(monkeypatch):
    two = {"track": "SNES Ghost Valley 2", "text": "sNEs Ghost Valley 2", "route": False, "from": None,
           "tip": (1509, 407), "side": 1}
    one = dict(two, track="SNES Ghost Valley 1", text="sNEs Ghost Valley 1")
    reads = [two, two, one, one, two, one, one, one, two, two]
    calls = iter(reads)
    monkeypatch.setattr(tracks, "read_loading", lambda img: next(calls))
    monkeypatch.setattr(tracks, "highlighted_cards", lambda img: [])
    got = []
    r = tracks.Reader(got.append)
    for k in range(len(reads)):
        r.step(k / 3, np.zeros((1080, 1920, 3), np.uint8))
    assert [g["track"] for g in got] == ["SNES Ghost Valley 2"]


def test_reject_missing_track_number():
    assert tracks.match("sNEs Ghost Valley")[0] is None
    assert tracks.match("Salty Salty Speedway")[0] == "Salty Salty Speedway"
    assert tracks.match("Wario's Galleon")[0] == "Wario Shipyard"
    assert tracks.match("SaIty Salty Speedway")[0] == "Salty Salty Speedway"
    assert tracks.match("SaIty Salty Speedway2")[0] == "Salty Salty Speedway 2"
    assert tracks.match("sNEs Ghost VaIley3")[0] == "SNES Ghost Valley 3"


# other languages
def test_missing_letter_avoids_false_match():
    for name in tracks.NAMES:
        for local in (name,) + track_names.LOCAL[name]:
            assert tracks.match(local) == (name, 1.0), local


def test_avoid_false_matches_on_deletion():
    exact = {tracks._norm(n): name for name in tracks.NAMES for n in (name,) + track_names.LOCAL[name]}
    for name in tracks.NAMES:
        for local in (name,) + track_names.LOCAL[name]:
            for i in range(len(local)):
                read = local[:i] + local[i + 1:]
                if exact.get(tracks._norm(read), name) != name:     # "... 2" without its 2 is the main track's own name
                    continue
                got, similarity = tracks.match(read)
                assert got in (name, None) or similarity < tracks.MATCH, (read, got)


@pytest.mark.parametrize("read, name", [("Kocмoпopт ДK", "DK Spaceport"), ("Pusteblumen-Grote", "Dandelion Depths"),
                                        ("Wydmowa Wyzyna #2", "Desert Hills 2"), ("Galeon de Wario", "Wario Shipyard"),
                                        ("SNES Marios Piste 2", "SNES Mario Circuit 2"),
                                        ("SFC 巧克カ岛 2", "SNES Choco Island 2"), ("奇諾比奧エ廠", "Toad's Factory")])
def test_match_localized_typos(read, name):
    got, similarity = tracks.match(read)
    assert got == name and similarity >= tracks.MATCH


def test_two_letter_track_name(reads_as):
    reads_as("？神殿")
    assert tracks.read_loading(label_frame(1419, 357, 180, 1))["track"] == "Great ? Block Ruins"
    reads_as("ab")
    assert tracks.read_loading(label_frame(1419, 357, 180, 1)) is None


# app
def make_controller(monkeypatch, races_done=0):
    c = controller.Controller.__new__(controller.Controller)
    c.settings = dict(settings.DEFAULTS, auto_tracks=True)
    c.session = Session(12, "6v6")
    c.lock = __import__("threading").RLock()
    c.records, c.mogi_saver = records.Records(), records.MogiSaver()
    c.race_tracks, c.track_next = {}, None
    c.changed = lambda: None
    c.say = lambda *a, **k: None
    monkeypatch.setattr(c.session, "race_info", lambda: {"number": c.done, "of": 12, "left": 12 - c.done,
                                                         "grand": 82 * c.done, "delta": 0})
    c.done = races_done
    return c


def found(track, start=None):
    return {"track": track, "text": track, "route": bool(start), "from": start, "icon": None}


def test_assign_pick_to_next_race(monkeypatch):
    c = make_controller(monkeypatch, races_done=4)
    c._track_found(found("Boo Cinema", "Acorn Heights"))
    assert c.race_tracks[5]["track"] == "Boo Cinema" and c.race_tracks[5]["from"] == "Acorn Heights"
    view = c._tracks_view()
    assert view["on"] and view["races"]["5"]["name"] == "Boo Cinema" and view["races"]["5"]["from"] == "Acorn Heights"
    assert (view["races"]["5"]["from_abbr"], view["races"]["5"]["abbr"]) == ("AH", "BCi")


def test_refresh_icons_in_one_scan(monkeypatch):
    c = make_controller(monkeypatch)
    icon = tracks.icon_path("Boo Cinema")
    icon.write_bytes(b"first")
    tracks.icon_path("Unknown track").write_bytes(b"other")
    scans = []
    scandir = os.scandir

    def scan(path):
        scans.append(path)
        return scandir(path)

    monkeypatch.setattr(os, "scandir", scan)
    assert not c._tracks_view()["races"] and not scans
    c.race_tracks = {i: found("Boo Cinema", "Acorn Heights") for i in range(1, 13)}
    c.race_tracks[2].update(track=None, text="Unknown track", **{"from": "Boo Cinema"})
    view = c._tracks_view()["races"]
    assert scans == [icon.parent]
    assert view["1"]["icon"] == view["12"]["icon"] == view["2"]["from_icon"] == tracks.icon_url("Boo Cinema")
    assert view["1"]["from_icon"] is None
    assert view["2"]["icon"] == tracks.icon_url("Unknown track")
    stamp = icon.stat().st_mtime + 5
    icon.write_bytes(b"second")
    os.utime(icon, (stamp, stamp))
    assert c._tracks_view()["races"]["1"]["icon"] != view["1"]["icon"]


def test_handle_disappearing_icon(monkeypatch):
    def gone():
        raise FileNotFoundError

    entries = [SimpleNamespace(name="boo-cinema.jpg", stat=gone),
               SimpleNamespace(name="dk-pass.jpg", stat=lambda: SimpleNamespace(st_mtime=99.5)),
               SimpleNamespace(name="other.jpg", stat=lambda: pytest.fail("unrelated icon"))]
    monkeypatch.setattr(os, "scandir", lambda path: nullcontext(entries))
    assert tracks.icon_urls(["Boo Cinema", "DK Pass"]) == {"Boo Cinema": None, "DK Pass": "/track-icon/dk-pass.jpg?99"}


@pytest.mark.skipif(os.name != "nt", reason="case-insensitive Windows icon filenames")
def test_lowercase_icon_urls():
    (tracks.icons_dir() / "Boo-Cinema.JPG").write_bytes(b"icon")
    assert tracks.icon_urls(["Boo Cinema"])["Boo Cinema"] == tracks.icon_url("Boo Cinema")


def test_track_for_missed_race(monkeypatch):
    c = make_controller(monkeypatch, races_done=2)
    c._track_found(found("Crown City"))
    c._track_found(found("Peach Stadium"))       # race 3's scoreboard was missed
    assert c.race_tracks[3]["track"] == "Crown City" and c.race_tracks[4]["track"] == "Peach Stadium"
    c.done = 4
    c._track_found(found("DK Pass"))
    assert c.race_tracks[5]["track"] == "DK Pass"


def test_carry_over_next_mogi_pick(monkeypatch):
    c = make_controller(monkeypatch, races_done=12)
    c.race_tracks = {12: dict(found("Rainbow Road"), time=time.time() - 400)}
    c._track_found(found("Acorn Heights"))
    assert c.track_next["track"] == "Acorn Heights"
    c._new_mogi_tracks(12)
    assert list(c.race_tracks) == [1] and c.race_tracks[1]["track"] == "Acorn Heights"


def test_reset_clears_current_pick(monkeypatch):
    c = make_controller(monkeypatch, races_done=0)
    c._track_found(found("Peach Beach", "Great ? Block Ruins"))
    c._new_mogi_tracks(0)
    assert c.race_tracks == {}


def test_reset_discards_stale_picks(monkeypatch):
    c = make_controller(monkeypatch, races_done=6)
    c.race_tracks = {r: dict(found("Boo Cinema"), time=time.time() - 900) for r in range(1, 7)}
    c._new_mogi_tracks(6)
    assert c.race_tracks == {}


def test_resume_track_history(monkeypatch):
    c = make_controller(monkeypatch, races_done=3)
    c._track_found(found("Boo Cinema", "Acorn Heights"))
    records.MogiSaver().save(Session(12, "6v6"), "places", {str(r): e for r, e in c.race_tracks.items()})
    session, _, saved = records.load_mogi("places")
    assert saved["4"]["from"] == "Acorn Heights"


def card(inside, around=(120, 90, 60), size=(222, 140), at=(9, 7)):
    img = np.full((size[1], size[0], 3), around, np.uint8)
    at = np.array(at)
    cv2.fillPoly(img, [np.round(np.array(tracks.card_outline()) + at).astype(np.int32)], (245, 245, 245))
    cv2.fillPoly(img, [np.round(np.array(tracks.card_outline(6)) + at).astype(np.int32)], inside)
    return img


def test_replace_existing_icon(tmp_path):
    assert tracks.save_icon("Boo Cinema", tracks.to_border(card((100, 60, 200))))
    first = tracks.icon_path("Boo Cinema").read_bytes()
    assert tracks.save_icon("Boo Cinema", tracks.to_border(card((30, 160, 30))))
    newest = tracks.icon_path("Boo Cinema").read_bytes()
    assert newest != first
    assert not tracks.save_icon("Boo Cinema", np.full((124, 204, 3), (150, 110, 40), np.uint8))
    assert tracks.icon_path("Boo Cinema").read_bytes() == newest
    assert tracks.icon_url("Boo Cinema").startswith("/track-icon/boo-cinema.jpg?")


def test_discard_invalid_icon(tmp_path, monkeypatch):
    monkeypatch.setattr(tracks.paths, "data_dir", lambda: tmp_path)
    sea = np.full((124, 204, 3), (150, 110, 40), np.uint8)
    assert not tracks.save_icon("Mario Circuit", sea) and tracks.icon_url("Mario Circuit") is None
    cv2.imwrite(str(tracks.icon_path("Mario Circuit")), sea)
    cv2.imwrite(str(tracks.icon_path("Boo Cinema")), tracks.to_border(card((100, 60, 200))))
    tracks.tidy_icons()
    assert not tracks.icon_path("Mario Circuit").exists() and tracks.icon_path("Boo Cinema").exists()
    assert tracks.save_icon("Mario Circuit", tracks.to_border(card((30, 160, 30))))


def test_independent_overlay_toggle(monkeypatch):
    c = make_controller(monkeypatch)
    c.settings["auto_tracks"] = False
    c._save_settings = c._sync_watcher = c._sync_tracks = lambda: None
    c._do_settings({"auto_tracks": True})
    assert c.settings["auto_tracks"] and not c.settings["overlay_tracks"]
    c._do_settings({"overlay_tracks": True})
    c._do_settings({"auto_tracks": False})
    assert c.settings["overlay_tracks"]
    assert settings._clean({"overlay_tracks": True})["overlay_tracks"]


def test_save_overlay_options(monkeypatch):
    c = make_controller(monkeypatch)
    c._save_settings = c._sync_watcher = c._sync_tracks = lambda: None
    assert not c.settings["overlay_hide_racing"] and not c.settings["overlay_only_tracks"]
    c._do_settings({"overlay_hide_racing": True, "overlay_only_tracks": True})
    assert c.settings["overlay_hide_racing"] and c.settings["overlay_only_tracks"]
    kept = settings._clean({"overlay_hide_racing": True, "overlay_only_tracks": "yes"})
    assert kept["overlay_hide_racing"] and not kept["overlay_only_tracks"]


def test_remove_misread_track(monkeypatch):
    c = make_controller(monkeypatch, races_done=4)
    c._track_found(found("Boo Cinema"))
    c.done = 5
    c._track_found(found("DK Pass"))
    assert c._do_remove_track({"race": 5})["ok"]
    assert 5 not in c.race_tracks and c.race_tracks[6]["track"] == "DK Pass"
    c._note_action("remove_track", {"race": 5}, {"ok": True})


def test_shift_tracks_after_removal(monkeypatch):
    c = make_controller(monkeypatch, races_done=4)
    c._track_found(found("Boo Cinema"))
    c._track_found(found("DK Pass"))
    assert [c.race_tracks[r]["track"] for r in (5, 6)] == ["Boo Cinema", "DK Pass"]
    assert c._do_remove_track({"race": 5})["ok"]
    assert {r: e["track"] for r, e in c.race_tracks.items()} == {5: "DK Pass"}
    c.done = 5
    c._track_found(found("Crown City"))
    assert c.race_tracks[6]["track"] == "Crown City" and not c.race_tracks[6]["pushed"]
    assert not c._do_remove_track({"race": 9})["ok"]


def test_copy_track_picks(monkeypatch):
    c = make_controller(monkeypatch)
    copied = []
    monkeypatch.setitem(__import__("sys").modules, "pyperclip", type("clip", (), {"copy": staticmethod(copied.append)}))
    assert not c._do_copy({"what": "tracks"})["ok"]
    for start, track in ((None, "Mario Bros. Circuit"), ("Acorn Heights", "Boo Cinema"), (None, "SNES Ghost Valley 2")):
        c._track_found(found(track, start))
        c.done += 1
    c._track_found({"track": None, "text": "Some New Track", "route": False, "from": None, "icon": None})
    assert c._do_copy({"what": "tracks"})["ok"]
    assert copied == ["MBC\nAH>BCi\nrGV2\nSNT"]


def test_restore_old_icon_border(tmp_path, monkeypatch):
    monkeypatch.setattr(tracks.paths, "data_dir", lambda: tmp_path)
    img = np.full((140, 222, 3), (120, 90, 60), np.uint8)
    at = np.array([9, 7])
    cv2.fillPoly(img, [np.round(np.array(tracks.card_outline()) + at).astype(np.int32)], (245, 245, 245))
    cv2.fillPoly(img, [np.round(np.array(tracks.card_outline(6)) + at).astype(np.int32)], (100, 60, 200))
    cv2.imwrite(str(tracks.icons_dir() / "boo-cinema.jpg"), img)
    tracks.tidy_icons()
    icon = cv2.imread(str(tracks.icon_path("Boo Cinema")))
    assert icon.shape[1::-1] == tracks.CARD_ART
    assert icon[62, 2].min() > 200 and icon[62, 10].min() < 200 and icon[1, 1].min() < 200
    assert "polygon" in tracks.mask_svg()
