"""What the window can do. Every public method of Studio is one request from the page.

It works on the same files you can edit by hand: macros/*.json and templates/*/*.png.
"""
import base64
import binascii
import collections
import contextlib
import re
import shutil
import sys
import tempfile
import threading
import time
from fnmatch import fnmatchcase
from pathlib import Path

import cv2
import numpy as np

from . import VERSION, connection, capture, config, finder, macros, pointer, share, sizer, update, vision
from .collect import Collector
from .config import ConfigError
from .device import Device
from .engine import Engine, Session
from .features.base import DETECTORS
from .live import Live, twin
from .log import Detail
from .record import Recorder, Shots
from .rehearse import boxes, preview, rehearse
from .trial import Trial

TRASH = config.ROOT / ".trash"
GUIDES = config.ROOT / "guides"


def picture_path(name):
    if not isinstance(name, str) or not capture.valid_name(name):
        raise ConfigError("Use only letters, numbers, _ and - in picture names")
    return vision.TEMPLATES / f"{name}.png"


def macro_path(name):
    if not isinstance(name, str) or not re.fullmatch(r"[\w-]+", name) or name == "never":
        raise ConfigError("Use only letters, numbers, _ and - in the name")
    return macros.FOLDER / f"{name}.json"


def read_mask(text):
    """A shape as the page sends it: a png in a data address, see-through where nothing is."""
    if text is None:
        return None
    try:
        data = base64.b64decode(str(text).split(",")[-1], validate=True)
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    except (binascii.Error, cv2.error):
        img = None
    if img is None or img.ndim != 3 or img.shape[2] != 4:
        raise ConfigError("That shape cannot be read. Cut it out again")
    return np.where(img[:, :, 3] > 127, 255, 0).astype(np.uint8)


def write_mask(shape):
    """A shape for the page, the other way around from read_mask."""
    h, w = shape.shape
    png = cv2.imencode(".png", np.dstack([np.full((h, w, 3), 255, np.uint8), shape]))[1]
    return "data:image/png;base64," + base64.b64encode(png).decode()


def read_file(data):
    """A file as the page sends it, in a data address."""
    try:
        return base64.b64decode(str(data).split(",")[-1], validate=True)
    except binascii.Error:
        return b""


def walk(value, change):
    """A copy of some JSON, with change() done to every text in it."""
    if isinstance(value, dict):
        return {k: v if k == "note" else walk(v, change) for k, v in value.items()}
    if isinstance(value, list):
        return [walk(v, change) for v in value]
    return change(value) if isinstance(value, str) else value


class Studio:
    def __init__(self):
        # Details come much faster, so they get their own room and never push out the others.
        self.lines, self.details = collections.deque(maxlen=500), collections.deque(maxlen=500)
        self.line_count = 0
        self.lock = threading.RLock()
        self.getting = threading.Lock()  # while adb is downloading
        self.engine = Engine(self.log)
        self.shots, self.times, self.shots_id = Shots(), [], 0
        self.recorder = None
        self.live = None      # what is being clicked together
        self.pressing = threading.Lock()  # while it presses something for that
        self.trial = None     # the last thing that was tried once
        self.newer = None     # a newer release, once one was found
        self.closing = False  # it was replaced by a newer one, so it must close
        self.revision = 0     # goes up when files changed, so the page reads them again
        self.stale = False    # changed since the bot was started
        self.deleted = {}     # what Undo can bring back

    def log(self, text):
        with self.lock:
            self.line_count += 1
            detail = isinstance(text, Detail)
            (self.details if detail else self.lines).append({
                "id": self.line_count, "time": time.strftime("%H:%M:%S"), "text": str(text), "detail": detail})

    def _lines_after(self, seen):
        """All lines with a higher id, in order."""
        with self.lock:
            return sorted((line for line in (*self.lines, *self.details) if line["id"] > seen),
                          key=lambda line: line["id"])

    def changed(self):
        self.revision += 1
        self.stale = self.engine.running

    # What there is

    def pulse(self):
        """The small things that change all the time."""
        session, recorder = self.engine.session, self.recorder
        running = self.engine.running
        trying = self.trial and self.trial.running
        return {"now": self.trial.device.now if trying else session.device.now if running else None,
                "running": running, "stale": running and self.stale, "revision": self.revision,
                "off": [f.name for f in session.features if not f.enabled] if running else [],
                "device": Device.link,
                "recording": bool(recorder and recorder.running),
                "recorded": len(recorder.shots) if recorder else 0,
                "trial": self.trial and {"name": self.trial.name, "state": self.trial.state,
                                         "version": self.trial.version},
                "shots": {"id": self.shots_id, "count": len(self.shots)}}

    def state(self):
        """Everything, fresh from the files."""
        session = Session(lambda _text: None)
        items = []
        settings = session.data["features"]
        for feature in session.features:
            path = macros.FOLDER / f"{feature.name}.json"
            is_macro = isinstance(feature, macros.Macro)
            data = config.read_json(path) if is_macro else None
            items.append({"name": feature.name, "data": data, "parent": feature.parent,
                          "kind": "code" if not is_macro else
                          "collect" if "collect" in data else "steps",
                          "about": None if is_macro else (type(feature).__doc__ or ""),
                          "enabled": settings.get(feature.name, {}).get(
                              "enabled", (data or {}).get("enabled", False))})
        for name, error in session.broken.items():
            items.append({"name": name, "kind": "broken", "error": error, "enabled": False,
                          "data": None, "parent": None})
        return {"version": VERSION, "newer": self.newer and {"version": self.newer["version"], "page": self.newer["page"],
                                                         "size": self.newer["size"]}, "updates": self._updates(),
                "items": items, "pictures": self._pictures(), "closed": self._order()["closed"],
                "closed_labels": self._order()["labels"], "guides": self._guides(),
                "checks": {name: (f.__doc__ or "").strip() for name, f in DETECTORS.items()}}

    def _guides(self):
        """The questions that lead to a macro, from guides/*.json."""
        found = []
        for path in sorted(GUIDES.glob("*.json")):
            try:
                found.append({"id": path.stem, **config.read_json(path)})
            except (ConfigError, TypeError) as error:
                self.log(f"guide left out: {error}")
        return found

    @staticmethod
    def _order():
        """How the user arranged the pictures, from templates/order.json. It is only for show.

        sections: names in order. closed: the folded ones. pictures: {section: names in order}.
        labels: the folded labels of the macros, "" for those without one.
        """
        path = vision.TEMPLATES / "order.json"
        try:
            data = config.read_json(path) if path.exists() else {}
            return {"sections": list(data.get("sections", [])), "closed": list(data.get("closed", [])),
                    "labels": list(data.get("labels", [])),
                    "pictures": {k: list(v) for k, v in data.get("pictures", {}).items()}}
        except (ConfigError, AttributeError, TypeError, ValueError):  # no reason to stop for this
            return {"sections": [], "closed": [], "labels": [], "pictures": {}}

    def _save_order(self, order):
        config.write_json(vision.TEMPLATES / "order.json", order)
        self.revision += 1

    def _arranged(self):
        """The files of all pictures. Never-tap ones first, and what is new comes last."""
        order = self._order()

        def place(path):
            group, name = path.parent.name, path.stem
            return (group != "never", *self._rank(order["sections"], group),
                    *self._rank(order["pictures"].get(group, []), name))
        return sorted(vision.TEMPLATES.glob("*/*.png"), key=place)

    @staticmethod
    def _rank(names, name):
        return (names.index(name) if name in names else len(names)), name

    def _pictures(self):
        found = []
        for path in self._arranged():
            picture = {"name": f"{path.parent.name}/{path.stem}", "info": {}, "error": None,
                       "version": path.stat().st_mtime_ns // 1000000}
            try:
                template = vision.Template(path)
                picture["info"] = template.info
                picture["size"] = [template.img.shape[1], template.img.shape[0]]
            except ConfigError as error:
                picture["error"] = str(error)
            found.append(picture)
        return found

    # The phone or emulator

    def connect(self, serial=None):
        """Finds the device, checks that it works, and remembers it. serial: the one to use.

        Gives {"device"}, or {"choices"} when the user has to choose, or {"problem", "help"}.
        """
        if self.engine.running or self.recorder and self.recorder.running:
            raise ConfigError("Stop the bot first")
        if serial is not None and not re.fullmatch(r"[\w.:-]+", str(serial)):
            raise ConfigError("That is not an address. It looks like 127.0.0.1:16384")
        data, found, states, problem = config.load(), [], {}, None
        programs = connection.all_adb(data["adb"])
        if not programs:
            _, size = connection.DOWNLOADS.get(sys.platform, (None, None))
            return {"problem": "There is no adb on this computer, the program that talks to emulators and phones.",
                    "help": ["Emulator: install one, such as MuMu or BlueStacks. It brings adb along."],
                    "get_adb": size, "phone": True}
        for adb in programs:
            try:
                if serial and ":" in serial:
                    connection.call(adb, "connect", serial, timeout=5)
                found, states = connection.look_everywhere(adb, data["game"])
            except (RuntimeError, OSError) as error:
                problem = str(error)
                continue
            if found:
                break
        wanted = serial or data["device"]
        chosen = [d for d in found if d["serial"] == wanted]
        if serial and not chosen:
            return self._no_device(states, problem, f"{serial} did not answer.")
        with_game = [d for d in found if d["game"]]
        chosen = chosen or (with_game if len(with_game) == 1 else [])
        if not found:
            return self._no_device(states, problem)
        if not chosen:
            return {"choices": with_game or found}
        chosen = chosen[0]
        device = Device({**data, "adb": adb, "device": chosen["serial"]}, self.log)
        try:
            device.connect()
            device.screen()
            in_game = device.game_in_front()
        except (ConfigError, RuntimeError) as error:
            Device.link = None
            others = [d for d in found if d != chosen]
            return {"problem": f"Found {chosen['name']}, but it does not work: {error}", "help": [],
                    "choices": others}
        # "auto" keeps working when an address changes, so only remember a real choice.
        only = with_game == [chosen] or found == [chosen]
        auto = connection.all_adb()
        config.save_local({"device": "auto" if only else chosen["serial"],
                           "adb": "auto" if auto and adb == auto[0] else adb})
        return {"device": Device.link, "game": chosen["game"], "in_front": in_game}

    def get_adb(self):
        """Downloads adb, if there is none."""
        if not self.getting.acquire(blocking=False):
            raise ConfigError("It is downloading already")
        try:
            if not connection.all_adb(config.load()["adb"]):
                connection.get_adb()
                self.log("adb is ready")
        finally:
            self.getting.release()

    @staticmethod
    def _no_device(states, problem, first=None):
        if "unauthorized" in states.values():
            return {"problem": "The phone is waiting for your OK.", "phone": True, "help": [
                "Unlock it, and press Allow on the question about USB debugging.",
                "No question? Pull out the cable and put it back."]}
        if states:
            return {"problem": f"Found {', '.join(states)}, but it does not answer.",
                    "help": ["Restart the emulator, or pull out the cable and put it back."]}
        return {"problem": first or "No phone or emulator found.", "phone": True, "help": [
            "Emulator: start it, and wait until you see Android. Then look in its settings for "
            "ADB or Android Debug Bridge, and switch it on.",
            "Phone: see below what to switch on, and use a cable that can send files.", *([f"adb said: {problem}"] if problem else [])]}

    # Running

    def start(self):
        self._not_while_trying()
        self.engine.start()
        self.stale = False
        self.revision += 1

    def stop(self):
        self.engine.stop()

    def switch(self, name, on):
        on = bool(on)
        if self.engine.running:
            for feature in self.engine.session.features:
                if feature.name == name:
                    if on:
                        feature.start()
                    feature.enabled = on
        config.save_local({"features": {name: {"enabled": on}}})
        self.revision += 1

    def switch_all_off(self):
        """Gives the names of what was on, so the page can offer to undo it."""
        with self.lock:
            on = [item["name"] for item in self.state()["items"] if item["enabled"]]
            for name in on:
                self.switch(name, False)
        return {"names": on}

    # Try it: one round, step by step

    def _not_while_trying(self):
        if self.trial and self.trial.running:
            raise ConfigError(f"It is trying {self.trial.name} now. Stop that first")
        if self.pressing.locked():
            raise ConfigError("It is pressing something now. Wait a moment")

    def try_once(self, name, careful=False):
        """Runs a saved macro one time, for real. careful: asks before every tap."""
        macro_path(name)
        self._not_while_trying()
        if self.engine.running or self.recorder and self.recorder.running:
            raise ConfigError("Stop the bot first")
        self.trial = Trial(name, bool(careful), self.log)
        self._use(self.trial.shots, self.trial.times)  # so they can be shown, and picked from

    def trial_look(self):
        return self.trial.look() if self.trial else {}

    def trial_go(self):
        """Yes to the tap it asks about."""
        if self.trial:
            self.trial.answered.set()

    def trial_stop(self):
        if self.trial:
            self.trial.stop()

    # Click it once: every click on the screenshot is pressed in the game, and becomes a step

    @contextlib.contextmanager
    def _live(self, new=False):
        """For one thing at a time, and never while something else uses the game."""
        if self.engine.running or self.recorder and self.recorder.running or self.trial and self.trial.running:
            raise ConfigError("Stop the bot first")
        if not self.pressing.acquire(blocking=False):
            raise ConfigError("Wait until it is done with the last one")
        try:
            if not new and not (self.live and self.shots is self.live.shots):
                raise ConfigError("Something else used the screenshots. Start again")
            yield self.live
        finally:
            self.pressing.release()

    def live_start(self):
        with self._live(new=True):
            live = Live(config.load(), self.log)
            self.live = live
            self._use(live.shots, live.times)
            return {"id": self.shots_id, "game": live.device.game_in_front()}

    def live_look(self):
        with self._live() as live:
            return {"shot": live.look()}

    def live_press(self, shot, box, mask=None, anywhere=False):
        with self._live() as live:
            return live.press(shot, box, read_mask(mask), bool(anywhere))

    def live_stays(self, shot, box, mask=None):
        with self._live() as live:
            return live.stays(shot, box, read_mask(mask))

    def live_scroll(self, up, piece=None, name=None):
        if name is not None:
            picture_path(name)
        with self._live() as live:
            return live.scroll(bool(up), piece, name)

    def live_save(self, names):
        with self._live() as live, self.lock:
            live.save(names)
            self.changed()

    # Newer versions

    def _look_for_update(self):
        """Asks GitHub once, when the window opens. No answer is fine, there is always a next time."""
        try:
            if config.load().get("update_tried") == VERSION:
                self.log(f"Updated to version {VERSION}")
                config.save_local({"update_tried": None})
            if config.load().get("updates", True):
                self.newer = update.newest()
        except (OSError, ConfigError, ValueError, KeyError, TypeError) as error:
            self.log(Detail(f"Could not look for a newer version: {error}"))
        if self.newer:
            self.changed()

    def _idle(self):
        if (self.engine.running or self.recorder and self.recorder.running or self.trial and self.trial.running
                or self.pressing.locked()):
            raise ConfigError("Stop the bot first")

    def always_update(self, on):
        """Whether the .exe gets a newer version by itself when it opens."""
        config.save_local({"updates": "install" if on else True})
        self.revision += 1

    def _updates(self):
        """For the page. here: this program can replace itself. now: it should do that without asking."""
        data = config.load()
        always = data.get("updates") == "install"
        return {"here": update.possible(), "always": always, "now": bool(
            always and self.newer and update.possible() and data.get("update_tried") != self.newer["version"])}

    def update(self):
        """Gets the newer version and lets it take over. Only the .exe can do this."""
        if not self.newer or not update.possible():
            raise ConfigError("Get the newer version from its page")
        self._idle()
        if not self.getting.acquire(blocking=False):
            raise ConfigError("It is downloading already")
        try:
            program = update.fetch(self.newer)
            self._idle()  # that took a while
            # If it cannot be put in place, the old one opens again. That must not go on in circles.
            config.save_local({"update_tried": self.newer["version"]})
            update.start(program, "update")
            self.closing = True
        finally:
            self.getting.release()

    # Screenshots

    def record(self):
        if self.recorder and self.recorder.running:
            raise ConfigError("Already recording")
        self._not_while_trying()
        self.recorder = Recorder(self.log)

    def stop_recording(self):
        recorder = self.recorder
        if not recorder:
            return
        recorder.stop()
        recorder.thread.join(20)
        self.recorder = None
        if len(recorder.shots):
            self._use(recorder.shots, recorder.times)
        elif recorder.error:
            raise ConfigError(str(recorder.error))

    def _use(self, shots, times):
        with self.lock:
            self.shots, self.times = shots, times
            self.shots_id += 1

    def snap(self):
        """One screenshot, right now."""
        self._not_while_trying()
        device = Device(config.load(), self.log)
        device.connect()
        img = device.screen()
        self._use(Shots([img]), [time.monotonic()])
        return {"game": device.game_in_front()}

    def look(self):
        """One screenshot, and which pictures are on it."""
        result = self.snap()
        found = [{"name": template.name, "boxes": boxes(hits), "score": best}
                 for template, hits, best in capture.look(self.shots[0], self.log)]
        return {**result, "found": found}

    def _shot(self, index):
        if not 0 <= index < len(self.shots):
            raise ConfigError("Take a screenshot or record first")
        return self.shots[index]

    # Pictures

    def find_icons(self):
        """The icons in the recording, new ones and ones there is a picture of already."""
        with self.lock:
            shots, times, number = self.shots, self.times, self.shots_id
        if not len(shots):
            raise ConfigError("Take a screenshot or record first")
        height, width = shots[0].shape[:2]
        found = finder.find(shots, times, [t for t in vision.load_all(self.log) if not t.box])
        return {"id": number, "size": [width, height], "icons": [
            {"kind": i.kind, "shot": i.shot, "box": [int(v) for v in i.box],
             "count": i.count, "known": i.known} for i in found]}

    def save_icons(self, recording, icons):
        """Saves several pieces of the recording as pictures, or none if one is wrong."""
        with self.lock:
            if recording != self.shots_id:
                raise ConfigError("There is a new recording by now. Look for icons again")
            names = [icon["name"] for icon in icons]
            for name in names:
                if picture_path(name).exists() or names.count(name) > 1:
                    raise ConfigError(f"There already is a picture called {name}")
            for icon in icons:
                capture.cut(self._shot(icon["shot"]), icon["box"],  # complains if it is no good
                            mask=read_mask(icon.get("mask")))
            for icon in icons:
                name = icon["name"]
                capture.save(self._shot(icon["shot"]), icon["box"], name,
                             icon.get("anywhere", False) or name.startswith("never/"),
                             read_mask(icon.get("mask")))
            self.changed()
        return {"names": names}

    def point(self, shot, x, y):
        """The boxes that a click at x, y may mean, from small to big."""
        img = self._shot(shot)
        x, y = int(x), int(y)
        if not (0 <= x < img.shape[1] and 0 <= y < img.shape[0]):
            raise ConfigError("That is not on the screenshot")
        found, best = pointer.boxes(img, x, y)
        return {"boxes": found, "best": best}

    def outline(self, shot, box):
        """The shape of the thing in this box, for the page to show and change."""
        img = self._shot(shot)
        x, y, w, h = (int(n) for n in box)
        if x < 0 or y < 0 or w < 8 or h < 8 or x + w > img.shape[1] or y + h > img.shape[0]:
            raise ConfigError("That box is too small, or not on the screenshot")
        return {"mask": write_mask(pointer.outline(img, (x, y, w, h)))}

    def inspect(self, shot, box, anywhere=False, quick=False, mask=None, kind=None):
        """Would this piece work well as a picture? quick: only look at its own screenshot."""
        img, box = self._shot(shot), [int(n) for n in box]
        piece, info = capture.cut(img, box, anywhere, read_mask(mask), kind)
        template = vision.Template(Path("new/picture.png"), piece, info)
        same = None if kind else twin(vision.load_all(lambda _text: None), img, box, anywhere)
        others = [] if quick else range(0, len(self.shots), max(1, len(self.shots) // 12))
        return {"places": boxes(vision.find(img, template)), "same": same and same.name,
                "seen": sum(bool(vision.find(self.shots[i], template)) for i in others),
                "looked": len(others)}

    def save_picture(self, name, shot, box, anywhere=False, replace=False, mask=None, kind=None):
        path = picture_path(name)
        if kind not in (None, "box"):
            raise ConfigError("Unknown kind of picture")
        with self.lock:
            if path.exists() and not replace:
                raise ConfigError(f"There already is a picture called {name}")
            capture.save(self._shot(shot), [int(n) for n in box], name,
                         anywhere or name.startswith("never/"), read_mask(mask), kind)
            self.changed()

    def add_file(self, name, data):
        """Save an image file as a picture. data: a data address. Its size is found out later."""
        path = picture_path(name)
        if name.startswith("never/"):  # it would not protect anything until its size is known
            raise ConfigError("Never-tap pictures have to come from your own screen")
        with self.lock:
            if path.exists():
                raise ConfigError(f"There already is a picture called {name}")
            capture.save_file(read_file(data), name)
            self.changed()

    def find_sizes(self):
        """Look for the pictures from files on the screen. Saves nothing, the user says what is right."""
        result = self.snap()
        with self.lock:
            img, number = self.shots[0], self.shots_id
            waiting = [t for t in vision.load_all(self.log) if not t.ready]
        looked = sizer.find_all(img, waiting)
        found = [{"name": name, "box": [int(n) for n in f.box], "score": round(f.score, 2), "sure": f.sure,
                  "mask": None if f.mask is None else write_mask(f.mask)}
                 for name, f in sorted(looked.items(), key=lambda one: -(one[1].score if one[1] else 0)) if f]
        return {**result, "id": number, "found": found, "left": len(waiting) - len(looked),
                "looked": len(looked)}

    def guess_size(self, name, like):
        """How much bigger than its file the game draws a picture, if it is as big there as another one."""
        (own, _), other = self._from_file(name), vision.Template(picture_path(like))
        if name == like or not other.ready or "screen" not in other.info:
            raise ConfigError("Choose a picture that came from your own screen")
        # By area, as one of them may be turned, like a snowflake that fell when it was picked.
        return {"factor": round(float(other.area() / own.area()) ** 0.5, 3)}

    def use_size(self, name, like, factor):
        """Make a picture from a file ready, without having seen it in the game."""
        self.guess_size(name, like)  # refuses the same things
        factor = float(factor)
        if not 0.2 <= factor <= 20:
            raise ConfigError("That size is not possible")
        with self.lock:
            _, side = self._from_file(name)
            screen = vision.Template(picture_path(like)).info["screen"]
            # As if the file was cut from a smaller screen: then all the scaling works by itself.
            config.write_json(side, {**config.read_json(side), "size": "borrowed",
                                     "screen": [round(n / factor, 2) for n in screen]})
            self.changed()

    @staticmethod
    def _from_file(name):
        path = picture_path(name)
        template = vision.Template(path)
        if "size" not in template.info:
            raise ConfigError("This picture is from your own screen, so its size is right already")
        return template, path.with_suffix(".json")

    def set_picture(self, name, values):
        """Change how a picture is recognised. None takes a setting away."""
        side = picture_path(name).with_suffix(".json")
        allowed = {"area", "threshold", "colour", "offset", "blocks"}
        if set(values) - allowed:
            raise ConfigError("Unknown picture setting")
        with self.lock:
            info = {**(config.read_json(side) if side.exists() else {}), **values}
            config.write_json(side, {k: v for k, v in info.items() if v is not None})
            self.changed()

    def _files(self):
        """All macro files that can be read, as (path, data)."""
        for path in sorted(macros.FOLDER.glob("*.json")):
            try:
                yield path, config.read_json(path)
            except ConfigError:
                pass  # shown as broken in the list

    def rename_picture(self, name, new):
        old_path, new_path = picture_path(name), picture_path(new)
        with self.lock:
            if not old_path.exists():
                raise ConfigError(f"There is no picture {name}")
            if new_path.exists():
                raise ConfigError(f"There already is a picture called {new}")
            if (name.split("/")[0] == "never") != (new.split("/")[0] == "never"):
                raise ConfigError("Never-tap pictures cannot be turned into normal ones, "
                                  "or the other way around. Make a new picture instead")
            edits = []
            for path, data in self._files():
                def swap(text):
                    if text == name:
                        return new
                    if "*" in text and fnmatchcase(name, text) and not fnmatchcase(new, text):
                        raise ConfigError(f'{path.stem} uses every picture called "{text}", '
                                          "so the new name must fit that too")
                    return text
                edited = walk(data, swap)
                if edited != data:
                    edits.append((path, edited))
            new_path.parent.mkdir(parents=True, exist_ok=True)
            old_path.rename(new_path)
            if old_path.with_suffix(".json").exists():
                old_path.with_suffix(".json").rename(new_path.with_suffix(".json"))
            for path, edited in edits:
                config.write_json(path, edited)
            order = self._order()
            (group, short), (new_group, new_short) = name.split("/"), new.split("/")
            if group == new_group and short in order["pictures"].get(group, []):  # keeps its place
                order["pictures"][group] = [new_short if n == short else n
                                            for n in order["pictures"][group]]
                self._save_order(order)
            self.changed()

    def move_picture(self, name, section, before=None):
        """Puts a picture in a section, before another one there, or at the end. Gives its name."""
        short = name.split("/")[-1]
        new = f"{section}/{short}"
        picture_path(new)
        with self.lock:
            if not picture_path(name).exists():
                raise ConfigError(f"There is no picture {name}")
            if new != name:
                self.rename_picture(name, new)
            there = [p.stem for p in self._arranged() if p.parent.name == section and p.stem != short]
            there.insert(there.index(before) if before in there else len(there), short)
            order = self._order()
            order["pictures"][section] = there
            self._save_order(order)
        return {"name": new}

    def move_section(self, name, before=None):
        """Puts a section before another one, or at the end."""
        with self.lock:
            there = [n for n in dict.fromkeys(p.parent.name for p in self._arranged())
                     if n not in (name, "never")]
            there.insert(there.index(before) if before in there else len(there), name)
            self._save_order({**self._order(), "sections": there})

    def fold_sections(self, names, closed):
        """Closes or opens sections on the Pictures page."""
        with self.lock:
            order = self._order()
            rest = [n for n in order["closed"] if n not in names]
            self._save_order({**order, "closed": rest + (list(names) if closed else [])})

    def fold_label(self, label, closed):
        """Closes or opens the macros with this label on the first page."""
        with self.lock:
            order = self._order()
            rest = [n for n in order["labels"] if n != label]
            self._save_order({**order, "labels": rest + ([label] if closed else [])})

    def set_label(self, name, label):
        """Puts a macro with others of the same label, on the first page. An empty one takes it off."""
        path = macro_path(name)
        with self.lock:
            data = config.read_json(path)
            config.write_json(path, self._labelled(name, {**data, "label": label}))
            self.revision += 1  # only for show, so a run that is going on is not out of date

    def _labelled(self, name, data):
        """data with a tidy label. Spelled as others have it, so "shop" goes with "Shop"."""
        label = " ".join(str(data.get("label") or "").split())
        data = {k: v for k, v in data.items() if k != "label"}
        if len(label) > 30:
            raise ConfigError("Use a shorter label, up to 30 letters")
        if label:
            there = [str(d.get("label")) for path, d in self._files() if path.stem != name and d.get("label")]
            data["label"] = next((t for t in there if t.lower() == label.lower()), label)
        return data

    def delete_picture(self, name):
        path = picture_path(name)
        with self.lock:
            undo = self._throw_away([path, path.with_suffix(".json")])
            self.changed()
        return {"undo": undo}

    def _throw_away(self, paths, settings=None, added=()):
        """Moves files to .trash, where Undo finds them. added: new files, that Undo takes away."""
        key = f"{time.time_ns()}"
        moved = []
        for path in paths:
            if path.exists():
                target = TRASH / key / path.parent.name / path.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(target))
                moved.append((path, target))
        self.deleted[key] = (moved, settings, added)
        return key

    def undo(self, key):
        with self.lock:
            moved, settings, added = self.deleted.get(key, ([], None, ()))
            if any(path.exists() and path not in added for path, _ in moved):
                raise ConfigError("Something with that name exists again, so it stays deleted")
            self.deleted.pop(key, None)
            if added:
                self._throw_away(added)
            for path, target in moved:
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(target), str(path))
            if settings:
                config.save_local({"features": settings})
            self.changed()

    # Macros and collectors

    def _build(self, name, data, old=None):
        """The real thing from unsaved data. Complains if something is wrong."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"{name}.json"
            config.write_json(path, data)
            kind = Collector if "collect" in data else macros.Macro
            callers = (old,) if old and old != name else ()  # others may still run it by its old name
            return kind(path, None, {}, self.log, config.load().get("safety", {}), callers)

    @staticmethod
    def _check_screen(data):
        if data.get("steps") and not (data.get("when") or macros.menu_screen(data.get("under"))):
            raise ConfigError("Pick its screen first, so it cannot start in the wrong place")

    def test(self, name, data):
        """Tries it on the recording. Nothing gets tapped."""
        macro_path(name)
        self._check_screen(data)
        if not len(self.shots):
            raise ConfigError("Record first, then there is something to test on")
        thing, shots, times = self._build(name, data), self.shots, self.times
        if "collect" in data:
            return {"results": preview(thing, times, shots)}
        return {"results": rehearse(thing, shots)}

    def save_macro(self, name, data, old=None):
        """old: the name it had when it was opened, None for a new one."""
        path = macro_path(name)
        data = self._labelled(old or name, data)
        with self.lock:
            session = Session(lambda _text: None)
            taken = {f.name for f in session.features} | {p.stem for p in
                                                         macros.FOLDER.glob("*.json")}
            if name != old and name in taken:
                raise ConfigError(f"There already is something called {name}")
            old_path = macro_path(old) if old else None
            if data.get("under") in (name, old):
                data.pop("under", None)
            before = config.read_json(old_path) if old_path and old_path.exists() else {}
            if not before or before.get("when") or before.get("under"):
                self._check_screen(data)
            every = data.get("every", 60)
            if isinstance(every, bool) or not isinstance(every, (int, float)) or every <= 0:
                raise ConfigError("How often must be a number above 0")
            # Room for every repeat, so a scroll does not use up the limit.
            needed = sum(s.get("repeat", 1) for s in data.get("steps", [])
                         if "tap" in s or "swipe" in s)
            if needed > data.get("max_taps", 10):
                data["max_taps"] = needed
            if old and not data.get("screen"):
                self._check_children(old)
            for other, theirs in self._files() if old and not data.get("steps") else ():
                if self._runs(theirs, old):
                    raise ConfigError(f"{other.stem} runs it as a step, so it needs steps")
            self._build(name, data, old)
            path.parent.mkdir(exist_ok=True)
            if not old:
                data["enabled"] = False
            config.write_json(path, data)
            if old and old != name:
                self._follow_rename(old, name)
                old_path.unlink()
            self.changed()

    def _check_children(self, name):
        """What sits inside a menu may count on its screen."""
        for path, data in self._files():
            if data.get("under") == name and not data.get("when") and macros.menu_screen(name):
                raise ConfigError(f"{path.stem} is inside it and uses its screen. "
                                  "Take that out first")

    def _follow_rename(self, old, name):
        for path, data in self._files():
            new = {**data, "under": name} if data.get("under") == old else dict(data)
            if self._runs(data, old):
                new["steps"] = [{**s, "run": name} if s.get("run") == old else s for s in data["steps"]]
            if new != data:
                config.write_json(path, new)
        local = config.read_json(config.LOCAL) if config.LOCAL.exists() else {}
        features = local.get("features", {})
        if old in features:
            features[name] = features.pop(old)
            config.write_json(config.LOCAL, local)

    @staticmethod
    def _runs(data, name):
        """Does this macro run the one called name as a step?"""
        return any(step.get("run") == name for step in data.get("steps") or [])

    def delete_macro(self, name):
        path = macro_path(name)
        with self.lock:
            for other, data in self._files():
                if data.get("under") == name:
                    raise ConfigError(f"{other.stem} only runs while {name} is on. "
                                      "Change that first")
                if self._runs(data, name):
                    raise ConfigError(f"{other.stem} runs {name} as a step. Take that step out first")
            undo = self._throw_away([path], self._forget_switches([name]))
            self.changed()
            if self.engine.running:  # gone means gone, also in the run that is going on
                for feature in self.engine.session.features:
                    if feature.name == name:
                        feature.enabled = False
        return {"undo": undo}

    @staticmethod
    def _forget_switches(names):
        """Or a new macro with one of these names would start switched on. Gives what they were."""
        local = config.read_json(config.LOCAL) if config.LOCAL.exists() else {}
        features = local.get("features", {})
        before = {name: features.pop(name) for name in names if name in features}
        if before:
            config.write_json(config.LOCAL, local)
        return before

    @staticmethod
    def _free_name(name, taken=()):
        """Craft_2 for Craft, and Craft_3 for Craft_2, or the first one after it that is free."""
        start, number = re.fullmatch(r"(.+?)(?:_(\d{1,4}))?", name).groups()
        taken, number = {t.lower() for t in taken}, int(number or 1) + 1
        while f"{start}_{number}".lower() in taken or macro_path(f"{start}_{number}").exists():
            number += 1
        return f"{start}_{number}"

    def duplicate(self, name):
        """A copy to change into something similar. It uses the same pictures, and is switched off."""
        path = macro_path(name)
        with self.lock:
            if not path.exists():
                raise ConfigError(f"There is no {name}")
            new = self._free_name(name)
            self._forget_switches([new])
            config.write_json(macro_path(new), {**config.read_json(path), "enabled": False})
            self.changed()
        return {"name": new}

    # Export and import, see share.py

    def share_look(self, names=None, inside=True):
        """What would go in an export of these macros. None: everything there is.
        inside: also take the macros in the menus they open. The answer says which those are."""
        files = dict(self._by_name())
        within = share.inside(names or [], files)
        chosen, pictures, missing = share.contents(names + within if names and inside else names, files)
        needed = share.needed(names or [], files)
        return {"macros": chosen, "pictures": pictures, "missing": missing,
                "inside": [name for name in within if name not in needed]}

    def share(self, names=None, inside=True):
        """The export itself, as a file for the page to save."""
        with self.lock:
            files = dict(self._by_name())
            within = share.inside(names, files) if names and inside else []
            chosen, pictures, _ = share.contents(names + within if within else names, files)
            if not chosen and names is not None:
                raise ConfigError("Choose at least one macro")
            data = share.pack(chosen, pictures, files)
        name = f"{names[0]}.zip" if names and len(names) == 1 else (
            f"obelisk_{'macros' if names else 'everything'}_{time.strftime('%Y-%m-%d')}.zip")
        return {"name": name, "data": base64.b64encode(data).decode()}

    def _by_name(self):
        return ((path.stem, data) for path, data in self._files())

    def import_look(self, data):
        """What is in a file, and what of it is here already. Saves nothing."""
        found, pictures = share.unpack(read_file(data))
        return {"macros": [{"name": name, "state": self._compare_macro(name, theirs)}
                           for name, theirs in found.items()],
                "pictures": [self._offer(name, *theirs) for name, theirs in pictures.items()]}

    @staticmethod
    def _compare_macro(name, theirs):
        path = macro_path(name)
        if not path.exists():
            return "new"
        try:
            return "same" if share.same_macro(config.read_json(path), theirs) else "different"
        except (ConfigError, AttributeError):
            return "different"

    @staticmethod
    def _offer(name, png, info):
        state = share.compare_picture(name, png, info)
        offer = {"name": name, "state": state}
        if state == "different":  # to show next to the one there is
            offer["image"] = "data:image/png;base64," + base64.b64encode(png).decode()
        return offer

    def import_file(self, data, choices=None):
        """Saves what is in a file. Nothing that is here already changes, unless choices says so.

        choices: {"macros": {name: "mine", "new" or "both"}, "pictures": {name: "mine" or "new"}}
        """
        choices = choices or {}
        found, pictures = share.unpack(read_file(data))
        with self.lock:
            names, images = {}, {}  # what to save: {name in the file: name here}, {name: (png, info)}
            for name, theirs in found.items():
                state = self._compare_macro(name, theirs)
                choice = "new" if state == "new" else "mine" if state == "same" else (
                    choices.get("macros", {}).get(name, "mine"))
                if choice != "mine":
                    names[name] = name if choice == "new" else self._free_name(
                        name, [*found, *names.values()])
            for name, theirs in pictures.items():
                state = share.compare_picture(name, *theirs)
                if state == "new" or (state == "different"
                                      and choices.get("pictures", {}).get(name) == "new"):
                    images[name] = theirs
            ours = {new: self._tidy(new, found[name], names) for name, new in names.items()}
            paths = [macro_path(name) for name in ours]
            for name in images:
                paths += [picture_path(name), picture_path(name).with_suffix(".json")]
            undo = self._throw_away(paths, self._forget_switches(ours))
            for name, (png, info) in images.items():
                path = picture_path(name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(png)
                config.write_json(path.with_suffix(".json"), info)
            macros.FOLDER.mkdir(exist_ok=True)
            for name, theirs in ours.items():
                config.write_json(macro_path(name), theirs)
            left_out = self._take_out_broken(ours, undo)
            moved, settings, _ = self.deleted[undo]
            mine = [macro_path(name) for name in left_out]  # back in place, so not to be undone
            self.deleted[undo] = (moved, settings, [p for p in paths if p.exists() and p not in mine])
            self.changed()
        return {"undo": undo, "macros": [n for n in ours if n not in left_out],
                "pictures": len(images), "left_out": left_out}

    @staticmethod
    def _tidy(name, data, names):
        """A macro from a file as it is saved here: switched off, and with the new names of the others."""
        data = {**data, "enabled": False}
        if isinstance(data.get("label"), str) and data["label"].strip():
            data["label"] = " ".join(data["label"].split())[:30].strip()
        else:
            data.pop("label", None)
        if "collect" not in data:
            data["steps"] = [{**s, "run": names.get(s["run"], s["run"])} if s.get("run") else s
                             for s in data.get("steps") or []]
        if data.get("under"):
            data["under"] = names.get(data["under"], data["under"])
        return data

    def _take_out_broken(self, ours, undo):
        """Macros from a file that cannot work, with why. What they took the place of comes back."""
        left_out, before = {}, -1
        while len(left_out) != before:  # one that runs a broken one is broken too
            before = len(left_out)
            for name, data in ours.items():
                if name in left_out:
                    continue
                try:
                    macro_path(data.get("under") or name)
                    every = data.get("every", 60)
                    if isinstance(every, bool) or not isinstance(every, (int, float)) or every <= 0:
                        raise ConfigError("How often must be a number above 0")
                    self._check_screen(data)
                    self._build(name, data)
                except Exception as error:  # anything can be in there
                    left_out[name] = str(error) if isinstance(error, ConfigError) else share.DAMAGED
                    macro_path(name).unlink()
                    moved, settings, added = self.deleted[undo]
                    for path, target in moved:
                        if path == macro_path(name):
                            shutil.move(str(target), str(path))
                    moved = [pair for pair in moved if pair[0] != macro_path(name)]
                    if name in (settings or {}):
                        config.save_local({"features": {name: settings.pop(name)}})
                    self.deleted[undo] = (moved, settings, added)
        return left_out
