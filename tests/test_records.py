import json
import pickle
import threading
import time
import zipfile
from pathlib import Path

import numpy as np

from mogi_tracker import controller, paths, records, session as places_session, settings

TABLE = [15, 12, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
ROOM = ["GK Pebble", "GK Tumble", "GK Rover", "GK Dinko", "GK plum", "GK Cobble",
        "V$ Thistle", "V$ Rook", "V$ mallow", "V$ Lorne", "V$ Kestrel", "V$ Brine"]


def board(races):
    totals = {n: sum(TABLE[(i + r) % 12] for r in range(races)) for i, n in enumerate(ROOM)}
    rows = [{"full_name": n, "white_score": t, "green_score": 0} for n, t in totals.items()]
    return sorted(rows, key=lambda b: -b["white_score"])


def played(races):
    s = places_session.Session(12, "6v6")
    for r in range(1, races + 1):
        s.apply_capture(board(r))
    return s


def frame(shade):
    return np.full((1080, 1920, 3), shade, np.uint8)


def make_controller(monkeypatch, session=None):
    c = controller.Controller.__new__(controller.Controller)
    c.settings = dict(settings.DEFAULTS)
    c.lock, c.watcher, c.watch_error, c._watch_source = threading.RLock(), None, "", None
    c.message = {"id": 0, "text": "", "tone": "info"}
    c.session = session or places_session.Session(12, "6v6")
    c.busy = c.cancelled = False
    c.records, c.mogi_saver = records.Records(), records.MogiSaver()
    monkeypatch.setattr(settings, "save", lambda s: s)
    monkeypatch.setattr(c, "changed", lambda: None, raising=False)
    return c


def test_resume_unfinished_mogi(monkeypatch):
    c = make_controller(monkeypatch, played(5))
    c._save_mogi()
    again = make_controller(monkeypatch)
    again.resume = again._unfinished_mogi()
    assert again._resume_info()["race"] == 5 and again._resume_info()["of"] == 12
    again.act("resume", {"apply": True})
    assert again.resume is None and again.session.race_info()["number"] == 5
    assert again.session.undo_label()                 # undo still works after continuing
    again.session.apply_capture(board(6))
    assert again.session.race_info() == played(6).race_info()


def test_skip_ineligible_saves(monkeypatch):
    for session in (played(12), places_session.Session(12, "6v6")):
        make_controller(monkeypatch, session)._save_mogi()
        assert make_controller(monkeypatch)._unfinished_mogi() is None
    make_controller(monkeypatch, played(5))._save_mogi()
    path = paths.data_dir() / "mogi.pickle"
    record = pickle.loads(path.read_bytes())
    path.write_bytes(pickle.dumps({**record, "saved": time.time() - (records.CONTINUE_HOURS * 3600 + 60)}))
    assert make_controller(monkeypatch)._unfinished_mogi() is None
    path.write_bytes(pickle.dumps({**record, "version": "0.0.1"}))
    assert make_controller(monkeypatch)._unfinished_mogi() is None
    path.write_bytes(b"not a mogi")
    assert make_controller(monkeypatch)._unfinished_mogi() is None


def test_keep_resume_until_capture(monkeypatch):
    make_controller(monkeypatch, played(5))._save_mogi()
    c = make_controller(monkeypatch)
    c.resume = c._unfinished_mogi()
    c.act("dismiss_updated", {})
    assert records.load_mogi(c.settings["scoring"])[0].race_info()["number"] == 5
    monkeypatch.setattr(c, "_copy_scores", lambda: "", raising=False)
    c._apply(board(1), 12, True)                       # a new mogi started instead
    c._save_mogi()
    assert c.resume is None and records.load_mogi(c.settings["scoring"])[0].race_info()["number"] == 1


def test_typing_only_blocks_hotkey(monkeypatch):
    c = make_controller(monkeypatch)
    calls = []
    c._save_mogi = lambda: calls.append("save")
    c.changed = lambda: calls.append("changed")
    assert c.act("typing", {"on": True}) == {"ok": True}
    assert c.typing and not c.capture()
    assert c.act("typing", {"on": False}) == {"ok": True}
    assert not c.typing and not calls


def test_discovery_leaves_scores_unlocked(monkeypatch):
    c = make_controller(monkeypatch)
    entered, finish = threading.Event(), threading.Event()
    calls = []
    c._save_mogi = lambda: calls.append("save")
    c.changed = lambda: calls.append("changed")

    def cameras():
        entered.set()
        finish.wait(5)
        return ["Camera"]

    monkeypatch.setattr(controller.capture, "cameras", cameras)
    worker = threading.Thread(target=lambda: calls.append(c.act("cameras", {})))
    worker.start()
    try:
        assert entered.wait(2)
        assert c.lock.acquire(blocking=False)
        c.lock.release()
    finally:
        finish.set()
        worker.join(2)
    assert calls == ["changed", {"ok": True, "cameras": ["Camera"]}]


def test_decline_resume(monkeypatch):
    make_controller(monkeypatch, played(5))._save_mogi()
    c = make_controller(monkeypatch)
    c.resume = c._unfinished_mogi()
    c.act("resume", {"apply": False})
    assert c.resume is None and not c.session.race_info()["grand"]


# captures and journal
def test_capture_retention_limit(monkeypatch):
    c = make_controller(monkeypatch)
    for i in range(records.KEEP + 4):
        c._keep_capture([frame(i), frame(i), frame(i)], {"lobby": 12, "players": board(1)})
    folder = records.captures_dir()
    kept = sorted(f.name for f in folder.glob("*.json") if f.stem.isdigit())
    assert len(kept) == records.KEEP and kept[0] == "0005.json"
    assert len(list(folder.glob("*.jpg"))) == 2 * records.KEEP
    with Image_open(folder / "0005_1.jpg") as img:
        assert img.size == (1920 - records.KEEP_FROM_X, 1080)
    assert min(e["capture"] for e in json.loads((folder / "journal.json").read_text("utf-8"))) == 4


def test_24p_keep_deepest_frame(monkeypatch):
    c = make_controller(monkeypatch)
    rows = lambda *ranks: [{"rank": r} for r in ranks]
    bottom = records_ocr_deepest([rows(1, 2, 12), rows(11, 12, 24), rows(1, 2, 12), []])
    assert bottom == 1
    c._keep_capture([frame(10), frame(200), frame(10), frame(10)], {"lobby": 24, "players": board(1)}, bottom)
    with Image_open(records.captures_dir() / "0001_2.jpg") as img:
        assert abs(img.getpixel((5, 5))[0] - 200) < 8


def records_ocr_deepest(frame_rows):
    from mogi_tracker import ocr
    return ocr.deepest(frame_rows)


def Image_open(path):
    from PIL import Image
    return Image.open(path)


def test_journal_score_changes(monkeypatch):
    c = make_controller(monkeypatch)
    c._keep_capture([frame(0)], {"lobby": 12, "players": board(1)})
    c.session.apply_capture(board(1))
    c.act("adjust", {"tag": "GK", "points": "-10"})
    c.act("settings", {"format": "2v2", "overlay_layout": "list"})
    c.act("undo", {})
    c.act("copy", {})
    what = [(e["what"], e.get("label"), e.get("format")) for e in c.records.journal]
    assert what == [("capture", None, None), ("adjust", None, None), ("settings", None, "2v2"), ("undo", "format", None)]
    assert "overlay_layout" not in c.records.journal[2]


# reports
def test_report_contents_and_privacy(monkeypatch, tmp_path):
    monkeypatch.setattr(records, "_downloads", lambda: tmp_path)
    monkeypatch.setattr(records, "reveal", lambda path: None)
    c = make_controller(monkeypatch, played(3))
    c._keep_capture([frame(0)], {"lobby": 12, "players": board(3)})
    home = str(Path.home())
    escaped = home.replace("\\", "\\\\")
    (paths.data_dir() / "tracker.log").write_text(f"loaded {home}\\model.onnx and {home.replace(chr(92), '/')}/x\n"
                                                  f"module from '{escaped}\\\\gen'\n", encoding="utf-8")
    assert c.act("report", {})["ok"]
    (report,) = tmp_path.glob("mogi-report-*.zip")
    with zipfile.ZipFile(report) as z:
        names = set(z.namelist())
        assert {"captures/0001.json", "captures/0001_1.jpg", "captures/journal.json", "standings.json",
                "settings.json", "info.json", "tracker.log"} <= names
        assert not any(n.endswith(".pickle") for n in names)
        log_text = z.read("tracker.log").decode("utf-8")
        assert Path.home().name.lower() not in log_text.lower()
        assert "~\\model.onnx" in log_text and "~/x" in log_text and "'~\\\\gen'" in log_text
        assert json.loads(z.read("standings.json"))["race"]["number"] == 3
        used = json.loads(z.read("settings.json"))
        assert "port" not in used and "hotkey" not in used and used["format"] == c.settings["format"]


def test_save_player_move(monkeypatch):
    c = make_controller(monkeypatch, played(5))
    row, other = c.session.standings()[:2]
    who = row["members"][0]
    assert not c.act("move_player", {"place": who["id"], "team": other["key"], "name": "Somebody Else"})["ok"]
    assert c.act("move_player", {"place": who["id"], "team": other["key"], "name": who["name"]})["ok"]
    saved = records.load_mogi(c.settings["scoring"])[0]
    assert [m["name"] for r in saved.standings() for m in r["members"] if m["moved"]] == [who["name"]]
    assert c.act("undo", {})["ok"] and not any(m["moved"] for r in c.session.standings() for m in r["members"])
