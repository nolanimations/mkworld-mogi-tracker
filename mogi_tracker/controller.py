# time to glue
import itertools
import logging
import os
import re
import shutil
import threading
import time
import webbrowser

from . import __version__, autocapture, capture, hotkey, ocr, paths, records, settings, tracks, updates
from . import session as places_session, session_classic

log = logging.getLogger(__name__)

MIN_SHARE = 2   # a capture counts only if at least 1/MIN_SHARE of the room was read
DONATE = "https://ko-fi.com/nolanimations"
LOW_RES = 1080  # a camera picture under this many lines: 24p tends to fail (720p recordings did)


class Controller:
    _device_list_lock = threading.Lock()
    lobby_pending = False
    resume = None
    records = None
    mogi_saver = None
    track_watcher = None
    track_error = ""
    race_tracks = {}
    track_next = None
    def __init__(self):
        first_run = not settings.exists()
        self.settings = settings.load()
        engine = session_classic if self.settings["scoring"] == "classic" else places_session
        self.session = engine.Session(self.settings["lobby"], self.settings["format"], self.settings["races"])
        log.info("scoring: %s", self.settings["scoring"])
        self.lock = threading.RLock()
        self.changed_cond = threading.Condition()
        self.version = 0
        self.busy = False
        self.cancelled = False 
        self.typing = False
        self.message = {"id": 0, "text": "", "tone": "info"}
        self.port = self.settings["port"]
        self.hotkey = hotkey.Hotkey(self.capture)
        if self.settings["hotkey"] and not self.hotkey.set(self.settings["hotkey"]):
            self.settings["hotkey"] = ""
        self.watcher = None
        self._watch_source = None
        self.watch_error = ""
        self._track_source = None
        self.race_tracks, self.track_next = {}, None
        self.update = None          # newer release
        self.updating = False
        self.quit = None
        self.overlay_file = ""
        self.updated = self._just_updated(first_run)   # this version
        self.records, self.mogi_saver = records.Records(), records.MogiSaver()
        self.resume = self._unfinished_mogi()
        shutil.rmtree(paths.data_dir() / "last_capture", ignore_errors=True)
        threading.Thread(target=self._warm_up, daemon=True).start()
        threading.Thread(target=self._check_update, daemon=True).start()
        self._sync_watcher()
        self._sync_tracks()

    # state
    def state(self) -> dict:
        with self.lock:
            st = self.session.snapshot(self.settings["my_tag"])
            st.update({
                "busy": self.busy,
                "cancelling": self.busy and self.cancelled,
                "message": self.message,
                "settings": {k: self.settings[k] for k in
                             ("source", "monitor", "camera", "my_tag", "mark_my_tag", "auto_copy", "auto_capture",
                              "auto_accept", "overlay_layout", "background", "player_points", "auto_lobby",
                              "auto_format", "auto_tracks", "overlay_tracks", "overlay_hide_racing",
                              "overlay_only_tracks")},
                "tracks": self._tracks_view(),
                "hotkey": {"combo": self.hotkey.combo, "recording": self.hotkey.recording},
                "watching": {"on": self.watcher is not None, "error": self.watch_error},
                "camera_size": capture.camera_size(),
                "lobby_decided": not self._detect_lobby(),
                "overlay_url": f"http://127.0.0.1:{self.port}/overlay",
                "overlay_file": self.overlay_file,
                "version": __version__,
                "updated": self.updated,
                "resume": self.resume and self._resume_info(),
                "update": self.update and {"version": self.update["version"], "updating": self.updating,
                                           "auto": updates.can_install(self.update) and self.quit is not None},
            })
            return st

    # mogi in progress
    def _unfinished_mogi(self):
        saved = records.load_mogi(self.settings["scoring"])
        if not saved:
            return None
        info = saved[0].race_info()
        return saved if info["grand"] and info["left"] > 0 else None

    def _resume_info(self):
        session, saved = self.resume[:2]
        info = session.race_info()
        return {"race": info["number"], "of": info["of"], "minutes": int((time.time() - saved) // 60)}

    def _save_mogi(self):
        with self.lock:
            if not self.mogi_saver or (self.resume and not self.session.race_info()["grand"]):
                return
            self.mogi_saver.save(self.session, self.settings["scoring"],
                                 {str(r): e for r, e in self.race_tracks.items()})

    def _do_resume(self, data):
        if not self.resume:
            return {"ok": False}
        if data.get("apply"):
            self.session = self.resume[0]
            saved_tracks = self.resume[2] if len(self.resume) > 2 else {}
            self.race_tracks = {int(r): e for r, e in saved_tracks.items() if str(r).isdigit()}
            self.lobby_pending = False
            self._save_settings()
            info = self.session.race_info()
            self.say(f"Resuming last mogi (race {info['number']} of {info['of']})", "good")
        self._note("continue" if data.get("apply") else "no continue")
        self.resume = None
        return None

    def _note(self, what, **details):
        if self.records:
            self.records.note(what, self.session.race_info()["number"], **details)

    _NOTED_SETTINGS = ("lobby", "format", "auto_lobby", "auto_format", "races", "player_points", "my_tag", "auto_accept",
                       "auto_tracks", "overlay_tracks", "overlay_hide_racing", "overlay_only_tracks")

    def _note_action(self, action, data, out):
        if action in ("adjust", "custom_tag"):
            self._note(action, **{k: data.get(k) for k in ("tag", "points", "create", "key") if k in data}, ok=out.get("ok"))
        elif action == "undo":
            self._note(action, label=out.get("label"))
        elif action in ("bank_all", "reset"):
            self._note(action)
        elif action == "move_player":
            self._note(action, player=data.get("name"), team=data.get("team"), ok=out.get("ok"))
        elif action == "remove_track":
            self._note(action, for_race=data.get("race"), ok=out.get("ok"))
        elif action == "settings":
            picked = {k: data[k] for k in self._NOTED_SETTINGS if k in data}
            if picked:
                self._note("settings", **picked)

    def _do_report(self, _):
        st = self.session.snapshot(self.settings["my_tag"])
        used = {k: self.settings.get(k) for k in ("scoring", "lobby", "format", "races", "auto_lobby", "auto_format",
                                                  "auto_capture", "auto_accept", "player_points", "my_tag", "source",
                                                  "camera", "auto_tracks", "overlay_tracks", "overlay_hide_racing",
                                                  "overlay_only_tracks")}
        st["tracks"] = {str(r): {k: v for k, v in e.items() if k not in ("time", "pushed")}
                        for r, e in self.race_tracks.items()}
        used["camera_size"] = capture.camera_size()
        try:
            path = records.save_report(st, used)
        except OSError as e:
            log.warning("could not save a report: %s", e)
            self.say(f"Could not save the report: {e}", "bad")
            return {"ok": False}
        log.info("report saved: %s", path.name)
        records.reveal(path)
        self.say(f"Saved {path.name} to {path.parent.name}", "good")
        return None

    def changed(self):
        with self.changed_cond:
            self.version += 1
            self.changed_cond.notify_all()

    def say(self, text, tone="info"):
        self.message = {"id": self.message["id"] + 1, "text": text, "tone": tone}

    def _save_settings(self):
        self.settings["lobby"], self.settings["format"] = self.session.lobby, self.session.format
        self.settings = settings.save(self.settings)

    def _check_update(self):
        update = updates.latest()
        if update:
            log.info("version %s is available", update["version"])
            with self.lock:
                self.update = update
            self.changed()

    def _just_updated(self, first_run):
        """True on the first start of a newer version. Settings from before this check have no version in them,
        those count as an update too (a fresh install has no settings at all)"""
        last = self.settings["last_version"]
        if last == __version__:
            return False
        self.settings["last_version"] = __version__
        self.settings = settings.save(self.settings)
        if first_run:
            return False
        before = updates.parse_version(last) if last else (0,)
        return before is None or updates.parse_version(__version__) > before

    def _do_changelog(self, _):
        webbrowser.open(f"{updates.RELEASES}/tag/v{__version__}")
        self.updated = False

    def _do_dismiss_updated(self, _):
        self.updated = False

    def _do_update(self, data):
        up = self.update
        if not up or self.updating:
            return {"ok": False}
        if data.get("page") or not (updates.can_install(up) and self.quit):
            webbrowser.open(up["page"])
            return None
        self.updating = True
        self.say(f"Downloading version {up['version']}...")
        threading.Thread(target=self._install_update, args=(up,), daemon=True).start()
        return None

    def _install_update(self, up):
        try:
            exe = updates.install(up)
        except Exception as e:
            log.exception("update failed")
            with self.lock:
                self.updating = False
                self.say(f"Could not update by itself ({e}), opening the download page instead", "bad")
            self.changed()
            webbrowser.open(up["page"])
            return
        try:
            updates.start(exe)
        except Exception:
            log.exception("could not start the new version")
            with self.lock:
                self.say(f"Updated to {up['version']}, restart the app to use it")
            self.changed()
            return
        log.info("updated to %s, restarting", up["version"])
        self.quit()

    def _warm_up(self):
        try:
            ocr.warm_up()
        except Exception as e:
            log.exception("the recognizer failed to load")
            self.say(f"The score reader could not be loaded: {e}", "bad")
            self.changed()

    # capture
    def capture(self):
        with self.lock:
            if self.busy or self.typing or self.hotkey.recording:
                return False
            self.busy, self.cancelled = True, False
        self.changed()
        threading.Thread(target=self._capture_job, daemon=True).start()
        return True

    def _detect_lobby(self):
        """Auto player count is decided at the first capture of a mogi, or the first one after Auto was switched on"""
        return self.settings["auto_lobby"] and (self.lobby_pending or not self.session.last_players)

    def _capture_job(self):
        shots = None
        try:
            lobby = self.session.lobby
            detect = self._detect_lobby()
            start = time.perf_counter()
            frames = []
            shots = capture.stream(self.settings["source"], 1 if lobby == 12 and not detect else capture.BURST_COUNT,
                                   self.settings["monitor"], self.settings["camera"])

            def taken():
                for frame in shots:
                    if self.cancelled:
                        return
                    frames.append(frame)
                    yield frame

            images = taken()
            if detect:
                first = next(images, None)
                img = ocr.to_bgr(first) if first is not None else None
                ranks = ocr.board_ranks(img) if img is not None else {}
                if ocr.ranks_in_order(ranks=ranks):
                    lobby = ocr.lobby_of(ranks)
                images = itertools.chain([first] if first is not None else [], images if lobby == 24 else [])
            result = ocr.analyze(images, lobby)
            shots.close()
            if self.cancelled:
                self.say("Capture cancelled")
                return
            seconds = time.perf_counter() - start
            self._keep_capture(frames, {"lobby": lobby, "seconds": round(seconds, 2), "players": result["players"],
                                        "merged": result["merged"], "warnings": result["warnings"],
                                        "frames_read": result["frames_read"]},
                               ocr.deepest([f["rows"] for f in result["frames"]]))
            players = result["players"]
            if len(players) * MIN_SHARE < lobby:
                found = f"only {len(players)} players detected" if players else "no results found"
                self.say(f"Nothing changed: {found}. Capture while the results are on screen.", "bad")
                return
            rows = result["frames"][-1]["rows"]
            tidy = lobby != 12 or [r["ti"] for r in rows] == list(range(len(rows)))
            self._apply(players, lobby, tidy)
        except capture.CaptureError as e:
            self.say(str(e), "bad")
        except Exception as e:
            log.exception("capture failed")
            self.say(f"Capture failed: {e}", "bad")
        finally:
            if shots is not None:
                shots.close()
            self.busy = False
            self._save_mogi()
            self.changed()

    def _apply(self, players, lobby, tidy, auto=False):
        with self.lock:
            if auto and self.session.same_board(players):
                return     # already captured
            self.resume = None      # this is a new mogi
            before = (self.session.lobby, self.session.format)
            detect = self._detect_lobby()
            self.session.apply_capture(players, tidy_board=tidy, lobby=lobby if detect else None,
                                       auto_format=self.settings["auto_format"])
            if detect:
                self.lobby_pending = False
            if self.settings["auto_accept"]:
                for s in self.session.accept_corrections():
                    log.info("auto-accepted: %s", s["done"])
            race = self.session.race_info()["number"]
            picked = [f"{self.session.lobby} players" if self.session.lobby != before[0] else "",
                      self.session.format if before[1] != self.session.format == self.session.format_auto else ""]
        picked = "Auto picked " + " and ".join(p for p in picked if p) + ". " if any(picked) else ""
        if picked:
            log.info(picked)
        copied = self.settings["auto_copy"] and self._copy_scores()
        # in a room known to be 11 (eg. 11p start) 11 rows is everyone
        missing = self.session.seats_missing() if hasattr(self.session, "seats_missing") else 0
        if len(players) + missing < lobby:
            self.say(f"{picked}Only {len(players)} of {lobby} players were read.", "bad")
        elif auto:
            self.say(f"{picked}Race {race} captured" + (", scores copied" if copied else ""), "good")
        else:
            self.say((picked + ("Scores copied." if copied else "")).strip(), "good")

    def _keep_capture(self, frames, record, bottom=None):
        """Helps diagnosing malformed captures, and bug reports"""
        try:
            self.records.keep_capture(frames, record, self.session.race_info()["number"], bottom)
        except Exception as e:
            log.warning("could not keep the capture: %s", e)

    # auto-capture
    def _sync_watcher(self):
        want = self.settings["auto_capture"]
        source = (self.settings["source"], self.settings["monitor"], self.settings["camera"])
        if self.watcher and (not want or source != self._watch_source):
            self.watcher.stop()
            self.watcher, self.watch_error = None, ""
        if want and not self.watcher:
            self._watch_source = source
            self.watcher = autocapture.Watcher(*source[:2], lambda: None if self._detect_lobby() else self.session.lobby,
                                               self._auto_begin, self._auto_result, self._auto_error,
                                               camera=source[2]).start()

    def _auto_begin(self):
        with self.lock:
            if self.busy or self.hotkey.recording:
                return False
            self.busy, self.cancelled = True, False
        self.changed()
        return True

    def _auto_result(self, outcome):
        try:
            lobby = outcome["lobby"]
            if self.cancelled:
                self.say("Capture cancelled, auto-capture waits for the next race")
                return
            if outcome.get("missed") and outcome.get("seen", 0) * 4 < lobby:
                log.info("auto-capture: no scoreboard after all (%s players read)", outcome.get("seen", 0))
                return
            self._keep_capture(outcome.get("frames", []), {
                "lobby": lobby, "auto": True, "missed": bool(outcome.get("missed")),
                "players": outcome.get("players", []), "warnings": outcome.get("warnings", [])}, outcome.get("bottom"))
            if outcome.get("failed"):
                self.say("Auto-capture could not read the scoreboard, see tracker.log", "bad")
            elif outcome.get("missed"):
                final = self.session.race_info()["number"] == self.session.races - 1
                self.say("Missed the final scoreboard. Add last race's points by hand" if final else
                         "Missed this race's scoreboard. It should catch up after the next race", "bad")
            else:
                self._apply(outcome["players"], lobby, outcome["tidy"], auto=True)
        except Exception as e:
            log.exception("auto-capture result failed")
            self.say(f"Capture failed: {e}", "bad")
        finally:
            self.busy = False
            self._save_mogi()
            self.changed()

    # tracks
    def _sync_tracks(self):
        want = self.settings["auto_tracks"]
        source = (self.settings["source"], self.settings["monitor"], self.settings["camera"])
        if self.track_watcher and (not want or source != self._track_source):
            self.track_watcher.stop()
            self.track_watcher, self.track_error = None, ""
        if want and not self.track_watcher:
            self._track_source = source
            self.track_watcher = tracks.Watcher(*source, self._track_found, self._track_failed).start()

    def _track_found(self, seen):
        name = seen["track"] or seen["text"]
        if seen.get("icon") is not None:
            tracks.save_icon(name, seen["icon"])
        entry = {"track": seen["track"], "text": seen["text"], "route": seen["route"], "from": seen["from"],
                 "time": time.time()}
        with self.lock:
            race = self.session.race_info()["number"] + 1
            while race in self.race_tracks:     # the scores haven't caught up
                race += 1
            entry["pushed"] = race != self.session.race_info()["number"] + 1
            if race > self.session.races:
                self.track_next = entry
            else:
                self.race_tracks[race] = entry
            self._note("track", for_race=race, track=name, start=seen["from"], route=seen["route"])
        log.info("track: race %d is %s%s (%s)", race, f"{seen['from']} -> " if seen["from"] else "", name,
                 "w/ icon" if seen.get("icon") is not None else "no icon")
        self._save_mogi()
        self.changed()

    def _do_remove_track(self, data):
        race = int(data.get("race") or 0)
        gone = self.race_tracks.pop(race, None)
        if gone is None:
            return {"ok": False}
        while self.race_tracks.get(race + 1, {}).get("pushed"):
            self.race_tracks[race] = dict(self.race_tracks.pop(race + 1), pushed=False)
            race += 1
        log.info("track: removed %s from race %s", gone["track"] or gone["text"], data.get("race"))
        return {"ok": True}

    def _track_failed(self, text):
        self.track_error = text
        if text:
            self.say(f"Track detection: {text}", "bad")
        self.changed()

    NEXT_MOGI_SECONDS = 300

    def _new_mogi_tracks(self, races_done):
        nxt = self.track_next
        fresh = nxt is not None and time.time() - nxt["time"] < self.NEXT_MOGI_SECONDS
        self.race_tracks, self.track_next = ({1: nxt} if fresh else {}), None

    def _tracks_view(self):
        out = {"on": self.settings.get("auto_tracks", False), "error": self.track_error, "races": {}}
        if not self.race_tracks:
            return out
        names = {e["track"] or e["text"] for e in self.race_tracks.values()}
        names.update(e["from"] for e in self.race_tracks.values() if e["from"])
        icons = tracks.icon_urls(names)

        def view(e):
            name = e["track"] or e["text"]
            return {"name": name, "known": bool(e["track"]), "route": e["route"], "from": e["from"],
                    "abbr": tracks.ABBR.get(e["track"]), "from_abbr": tracks.ABBR.get(e["from"]),
                    "icon": icons.get(name), "from_icon": icons.get(e["from"]) if e["from"] else None}
        out["races"] = {str(r): view(e) for r, e in sorted(self.race_tracks.items())}
        return out

    def _auto_error(self, text):
        self.watch_error = text
        if text:
            self.say(f"Auto-capture: {text}", "bad")
        self.changed()

    # actions
    def act(self, action, data):
        handler = getattr(self, f"_do_{action}", None)
        if handler is None:
            return {"ok": False, "error": f"unknown action {action}"}
        if self.busy and action in self._BLOCKED_WHILE_BUSY:   # scores are about to change manually
            return {"ok": False, "error": "busy"}
        if action in ("cameras", "monitors"):
            # Device discovery may block. Scores and hotkeys must stay available.
            with self._device_list_lock:
                out = handler(data)
            self.changed()  # refresh camera size in the settings drawer
            return out
        with self.lock:
            if action == "typing":
                handler(data)
                return {"ok": True}  # only the hotkey needs this flag
            if action == "suggestion":
                shown = next((s for s in self.session.suggestions if s["id"] == data.get("id")), None)
            out = handler(data) or {"ok": True}
            if action == "suggestion" and shown:
                self._note("suggestion", kind=shown["kind"], text=shown["text"], apply=bool(data.get("apply")))
            else:
                self._note_action(action, data, out)
        self._save_mogi()
        self.changed()
        return out

    _BLOCKED_WHILE_BUSY = {"bank_all", "undo", "reset", "adjust", "suggestion", "settings"}

    def _do_capture(self, _):
        return {"ok": self.capture()}

    def _do_cancel(self, _):
        if not self.busy or self.cancelled:
            return {"ok": False}
        self.cancelled = True
        log.info("capture cancelled")
        if self.watcher:
            self.watcher.cancel()
        return None

    def _do_custom_tag(self, data):
        return {"ok": self.session.set_custom_tag(str(data.get("key", "")), data.get("tag", ""))}

    def _do_move_player(self, data):
        move = getattr(self.session, "move_player", None)      # not in classic
        team, name = data.get("team"), data.get("name")
        return {"ok": bool(move) and move(data.get("place"), team and str(team), name and str(name))}

    def _do_typing(self, data):
        self.typing = bool(data.get("on"))

    def _copy_scores(self) -> str:
        import pyperclip

        text = self.session.clipboard_text(self.settings["my_tag"], self.settings["mark_my_tag"])
        if text:
            try:
                pyperclip.copy(text)
            except Exception as e:
                log.warning("could not copy to the clipboard: %s", e)
                return ""
        return text

    def _do_copy(self, data):
        if data.get("what") == "indivs":
            return self._copy_text(self.session.indivs_text(), "Indivs copied")
        if data.get("what") == "tracks":
            return self._copy_text(self._tracks_text(), "Track picks copied")
        text = self._copy_scores()
        if not text:
            self.say("Nothing to copy")
            return {"ok": False}
        self.say(f"Copied: {text}", "good")
        return {"ok": True, "text": text}

    def _copy_text(self, text, done):
        import pyperclip

        if not text:
            self.say("Nothing to copy")
            return {"ok": False}
        try:
            pyperclip.copy(text)
        except Exception as e:
            log.warning("could not copy to the clipboard: %s", e)
            self.say(f"Could not copy: {e}", "bad")
            return {"ok": False}
        self.say(done, "good")
        return {"ok": True, "text": text}

    def _tracks_text(self):
        if not self.race_tracks:
            return ""
        def short(name):
            return tracks.ABBR.get(name) or "".join(w[0] for w in re.sub(r"[^\w ]|_", "", name).split())[:3]

        picks = [e for _, e in sorted(self.race_tracks.items())]
        return "\n".join(f"{short(e['from'])}>{short(e['track'] or e['text'])}" if e["from"]
                         else short(e["track"] or e["text"]) for e in picks)

    def _do_bank_all(self, _):
        if self.session.bank_all():
            self.say("Scores saved, ready for reopen", "good")
        else:
            self.say("No scores to save")

    def _do_undo(self, _):
        label = self.session.undo()
        if label:
            self._save_settings()
            self.say(f"Undone: {label}")
        return {"ok": bool(label), "label": label}

    def _do_reset(self, _):
        self.resume = None
        self._new_mogi_tracks(self.session.race_info()["number"])
        self.session.reset()
        self.say("New mogi, scores cleared")

    def _do_adjust(self, data):
        try:
            points = int(str(data.get("points", "")).strip())
        except ValueError:
            self.say("Points must be a whole number, like 12 or -3", "bad")
            return {"ok": False, "reason": "points"}
        if not points:
            return {"ok": False, "reason": "points"}
        out = self.session.adjust(data.get("tag", ""), points, create=bool(data.get("create")))
        if out["ok"]:
            self.say(f"{points:+} for {out['tag']}", "good")
        elif out["reason"] == "ambiguous":
            self.say(f"More than one tag starts like that ({', '.join(out['matches'])}). Type the full tag", "bad")
        elif out["tag"]:
            self.say(f"No team with the tag “{out['tag']}” yet", "bad")
        else:
            self.say("Type a tag first", "bad")
        return out

    def _do_suggestion(self, data):
        sid = data.get("id", "")
        if data.get("apply"):
            done = self.session.apply_suggestion(sid)
            if done:
                self.say(f"Done: {done['button'][0].lower()}{done['button'][1:]}", "good")
        else:
            self.session.dismiss_suggestion(sid)

    def _do_settings(self, data):
        if data.get("lobby") in settings.OPTIONS["lobby"]:
            self.settings["auto_lobby"] = False     # picked by hand
            self.session.set_lobby(data["lobby"])
            if self.session.lobby == 12:
                self.say("capture once the scoreboard finishes adding points")
        if "format" in data:
            self.settings["auto_format"] = False
            self.session.set_format(str(data["format"]))
        if data.get("auto_lobby") is True and not self.settings["auto_lobby"]:
            self.lobby_pending = True
        for key in ("auto_lobby", "auto_format"):
            if isinstance(data.get(key), bool):
                self.settings[key] = data[key]
        if data.get("auto_format") is True:
            self.session.detect_format_now()
        races = data.get("races")
        if isinstance(races, int) and not isinstance(races, bool) and settings.RACES[0] <= races <= settings.RACES[1]:
            self.session.races = self.settings["races"] = races
        before = (self.settings["source"], self.settings["camera"])
        for key in ("source", "monitor", "camera", "my_tag", "mark_my_tag", "auto_copy", "auto_capture", "auto_accept",
                    "overlay_layout", "background", "player_points", "auto_tracks", "overlay_tracks", "overlay_hide_racing",
                    "overlay_only_tracks"):
            if key in data and (key not in settings.OPTIONS or data[key] in settings.OPTIONS[key]):
                self.settings[key] = data[key]
        self._save_settings()
        self._sync_watcher()
        self._sync_tracks()
        if (self.settings["source"], self.settings["camera"]) != before:
            capture.release()
            if self.settings["source"] == "camera":
                threading.Thread(target=self._check_camera, args=(self.settings["camera"],), daemon=True).start()

    def _check_camera(self, camera):
        """Open a camera right away in case of errors, this way they won't pop up after a capture"""
        try:
            w, h = capture.check_camera("camera", camera)
        except capture.CaptureError as e:
            text, tone = str(e), "bad"
        except Exception as e:
            log.exception("checking %s failed", camera)
            text, tone = f"Could not use {camera}: {e}", "bad"
        else:
            text, tone = f"{camera} works ({w}×{h})", "good"
            if h < LOW_RES:
                text, tone = (f"{camera} sends {w}×{h}. Fine for 12p, but 24p will probably fail. "
                              "Set your card (or console) to 1080p"), "bad"
        log.info("camera check: %s", text)
        with self.lock:
            if (self.settings["source"], self.settings["camera"]) == ("camera", camera):
                self.say(text, tone)
        self.changed()

    def _do_hotkey(self, data):
        if data.get("clear"):
            self.hotkey.set("")
            self.settings["hotkey"] = ""
            self._save_settings()
            return
        self.hotkey.record(self._hotkey_recorded)

    def _hotkey_recorded(self):
        with self.lock:
            self.settings["hotkey"] = self.hotkey.combo
            self._save_settings()
        self.changed()

    def _do_open_folder(self, data):
        os.startfile(records.captures_dir())   # noqa S606

    def _do_open_overlay_folder(self, _):
        if self.overlay_file and os.path.isfile(self.overlay_file):
            records.reveal(self.overlay_file)
        else:
            os.startfile(paths.data_dir())   # noqa S606

    def _do_open_licences(self, _):
        root = paths.bundle_root()
        for name in ("THIRD_PARTY_NOTICES.txt", "LICENSE"):
            if (root / name).is_file():
                os.startfile(root / name)   # noqa S606

    def _do_donate(self, _):
        webbrowser.open(DONATE)

    def _do_cameras(self, _):
        try:
            return {"ok": True, "cameras": capture.cameras()}
        except capture.CaptureError as e:
            return {"ok": False, "error": str(e), "cameras": []}

    def _do_monitors(self, _):
        try:
            return {"ok": True, "monitors": capture.monitors()}
        except Exception as e:
            return {"ok": False, "error": str(e), "monitors": []}

    def close(self):
        self.hotkey.close()
        if self.watcher:
            self.watcher.stop()
        capture.release()
