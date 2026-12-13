import json
import logging
import os
import pickle
import platform
import re
import subprocess
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

import cv2
from PIL import Image

from . import __version__, ocr, paths
from .autocapture import KEEP_FROM_X

log = logging.getLogger(__name__)

KEEP = 16
FRAMES_PER_CAPTURE = 2
FRAME_QUALITY = 80
JOURNAL_MAX = 400
CONTINUE_HOURS = 2


# mogi in progress
def _mogi_file() -> Path:
    return paths.data_dir() / "mogi.pickle"


class MogiSaver:
    """Saves the session after every race"""

    def __init__(self):
        self._last = None

    def save(self, session, engine, tracks=None):
        try:
            data = pickle.dumps(session)
        except Exception as e:
            log.warning("could not save the mogi: %s", e)
            return
        if (data, repr(tracks)) == self._last:
            return
        self._last = (data, repr(tracks))
        record = pickle.dumps({"version": __version__, "engine": engine, "saved": time.time(), "session": data,
                               "tracks": tracks or {}})
        path = _mogi_file()
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_bytes(record)
            os.replace(tmp, path)
        except OSError as e:
            log.warning("could not save the mogi: %s", e)


def load_mogi(engine):
    try:
        record = pickle.loads(_mogi_file().read_bytes())
        if record["version"] != __version__ or record["engine"] != engine:
            return None
        if time.time() - record["saved"] > CONTINUE_HOURS * 3600:
            return None
        return pickle.loads(record["session"]), record["saved"], record.get("tracks") or {}
    except FileNotFoundError:
        return None
    except Exception as e:
        log.warning("could not load the saved mogi: %s", e)
        return None


# cap
def captures_dir() -> Path:
    folder = paths.data_dir() / "captures"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _seqs(folder):
    return sorted(int(f.stem) for f in folder.glob("*.json") if f.stem.isdigit())


def _board(img):
    bgr = ocr.to_bgr(img)[:, KEEP_FROM_X:]
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


class Records:
    def __init__(self):
        self.folder = captures_dir()
        self.journal = self._load_journal()

    def _load_journal(self):
        try:
            entries = json.loads((self.folder / "journal.json").read_text(encoding="utf-8"))
            return entries if isinstance(entries, list) else []
        except (OSError, ValueError):
            return []

    def _write_journal(self):
        seqs = _seqs(self.folder)
        oldest = seqs[0] if seqs else 0
        self.journal = [e for e in self.journal if e.get("capture", 0) >= oldest - 1][-JOURNAL_MAX:]
        try:
            (self.folder / "journal.json").write_text(json.dumps(self.journal, ensure_ascii=False, indent=1),
                                                      encoding="utf-8")
        except OSError as e:
            log.warning("could not write the journal: %s", e)

    def note(self, what, race, **details):
        seqs = _seqs(self.folder)
        self.journal.append({"time": datetime.now().isoformat(timespec="seconds"), "capture": seqs[-1] if seqs else 0,
                             "race": race, "what": what, **details})
        self._write_journal()

    def keep_capture(self, frames, record, race, bottom=None):
        seqs = _seqs(self.folder)
        seq = (seqs[-1] if seqs else 0) + 1
        second = frames[bottom] if bottom is not None and 0 <= bottom < len(frames) else None
        frames = [f for f in frames if f is not None]
        if second is None and frames:
            second = frames[-1]
        picks = [frames[0]] + ([second] if second is not frames[0] else []) if frames else []
        names = []
        for i, img in enumerate(picks[:FRAMES_PER_CAPTURE], 1):
            name = f"{seq:04d}_{i}.jpg"
            try:
                _board(img).save(self.folder / name, "JPEG", quality=FRAME_QUALITY)
                names.append(name)
            except Exception as e:
                log.warning("could not keep a capture frame: %s", e)
        record = {"capture": seq, "time": datetime.now().isoformat(timespec="seconds"), "race_before": race,
                  "frames": names, "frames_taken": len(frames), **record}
        try:
            (self.folder / f"{seq:04d}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1),
                                                         encoding="utf-8")
        except OSError as e:
            log.warning("could not keep the capture: %s", e)
        for old in _seqs(self.folder)[:-KEEP]:
            for f in self.folder.glob(f"{old:04d}*"):
                f.unlink(missing_ok=True)
        self.journal.append({"time": record["time"], "capture": seq, "race": race, "what": "capture",
                             "auto": bool(record.get("auto")), "read": len(record.get("players", []))})
        self._write_journal()


# report
def _downloads() -> Path:
    try:
        import ctypes
        from ctypes import wintypes
        from uuid import UUID

        class GUID(ctypes.Structure):
            _fields_ = [("data", ctypes.c_byte * 16)]

        guid = GUID()
        guid.data[:] = list(UUID("374DE290-123F-4565-9164-39C4925E467B").bytes_le)   # FOLDERID_Downloads
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) == 0:
            path = Path(out.value)
            ctypes.windll.ole32.CoTaskMemFree(out)
            if path.is_dir():
                return path
    except Exception:
        pass
    home = Path.home() / "Downloads"
    return home if home.is_dir() else paths.data_dir()


def _private(text):
    home = str(Path.home())
    for variant in sorted({home, home.replace("\\", "/"), home.replace("\\", "\\\\")}, key=len, reverse=True):   # \\ in reprs
        text = re.sub(re.escape(variant), "~", text, flags=re.IGNORECASE)
    return text


def save_report(standings, settings_used) -> Path:
    """zip of the captures, the journal, current app state, the settings that affect results and the log"""
    path = _downloads() / f"mogi-report-{datetime.now():%Y-%m-%d-%H%M%S}.zip"
    folder = captures_dir()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.iterdir()):
            if f.suffix in (".json", ".jpg"):
                z.write(f, f"captures/{f.name}", zipfile.ZIP_STORED if f.suffix == ".jpg" else zipfile.ZIP_DEFLATED)
        z.writestr("standings.json", json.dumps(standings, ensure_ascii=False, indent=1))
        z.writestr("settings.json", json.dumps(settings_used, ensure_ascii=False, indent=1))
        z.writestr("info.json", json.dumps({"version": __version__, "windows": platform.platform(),
                                            "from_source": not getattr(sys, "frozen", False),
                                            "saved": datetime.now().isoformat(timespec="seconds")}, indent=1))
        for log_file in sorted(paths.data_dir().glob("tracker.log*")):
            try:
                z.writestr(log_file.name, _private(log_file.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                pass
    return path


def reveal(path):
    subprocess.Popen(f'explorer /select,"{path}"')   # noqa S602
