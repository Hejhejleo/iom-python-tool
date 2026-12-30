"""Macros: small JSON files in macros/ that say what to tap, and when.

A macro only ever taps an image it can see. Before each tap it checks that:
  1. the macro's own screen is open ("when" / "unless"), and the menu it sits in ("under")
  2. the image is there, in the right place, with the right colours
  3. there is only one of it, and no "not_like" image fits better
  4. nothing from templates/never is on or right next to it
  5. it is still there, in the same spot, in a second screenshot
README.md lists every option.
"""
import difflib
import time

import cv2
import numpy as np

from . import vision
from .config import ROOT, ConfigError, read_json
from .features.base import DETECTORS, Feature
from .log import Detail

FOLDER = ROOT / "macros"
MACRO_KEYS = {"note", "label", "enabled", "every", "under", "when", "unless", "threshold",
              "max_taps", "steps", "collect", "screen"}
ACTIONS = ("tap", "wait_for", "swipe", "run", "wait")
STEP_KEYS = {"note", "tap", "wait_for", "swipe", "run", "wait", "if", "unless", "offset", "repeat",
             "optional", "pick", "not_like", "threshold", "colour", "steady", "then_see",
             "then_gone", "timeout", "ms", "hold"}

PICTURE_KEYS = ("tap", "wait_for", "if", "unless", "not_like", "then_see", "then_gone")


class Done(Exception):
    """Nothing more to do this round. Not a problem."""


class Failed(Exception):
    """The game did not react as the macro expected."""


class NotSeen(Failed):
    """What must appear after a tap did not. Another tap may help."""


def names(value):
    return [value] if isinstance(value, str) else list(value or [])


def check_keys(where, given, allowed):
    for key in given:
        if key not in allowed:
            close = difflib.get_close_matches(key, allowed, 1)
            raise ConfigError(f'{where}: unknown "{key}"'
                              + (f', did you mean "{close[0]}"?' if close else ""))


def menu_screen(parent):
    """What shows that the menu called parent is open. Macros inside it only run then."""
    path = FOLDER / f"{parent}.json"
    data = read_json(path) if parent and path.exists() else {}
    return names(data.get("screen")) if isinstance(data, dict) else []


def same_place(before, after, swipe):
    """Did a swipe change nothing? Then the list is at its end."""
    height, width = before.shape[:2]
    x, top, bottom = swipe[0], min(swipe[1], swipe[3]), max(swipe[1], swipe[3])
    if before.shape != after.shape or bottom - top < 0.05:
        return False
    parts = [cv2.resize(img[int(top * height):int(bottom * height),
                            int(max(0, x - 0.3) * width):int(min(1, x + 0.3) * width)],
                        (90, 90), interpolation=cv2.INTER_AREA) for img in (before, after)]
    return (np.abs(parts[0].astype(int) - parts[1]).max(axis=2) > 12).mean() < 0.02


def no_go(img, never):
    """Every templates/never picture on screen, and whether it blocks everything."""
    return [(hit, template.info.get("blocks") == "screen") for template in never for hit in vision.find(img, template)]


def words(step):
    """What a step does, in short, for the log. The window says it with pictures, see sentence in ui.js."""
    def either(key):
        return " or ".join(names(step[key]))

    if "tap" in step:
        return f"tap {either('tap')}"
    if "wait_for" in step:
        return f"wait for {either('wait_for')}"
    if "run" in step:
        return f"run {step['run']}"
    if "swipe" in step:
        x1, y1, x2, y2 = step["swipe"]
        way = (("left" if x2 > x1 else "right") if abs(x2 - x1) > abs(y2 - y1) else
               "up" if y2 > y1 else "down")
        return f"scroll {way}" + (f" until {either('unless')} shows" if "unless" in step else "")
    return f"pause {step['wait']} s"


class Macro(Feature):
    at = None  # the step it is at, from 0

    def __init__(self, path, device, settings, log, safety, callers=()):
        """callers: names of the macros that run this one as a step, so they cannot go in circles."""
        self.name, self.callers = path.stem, (*callers, path.stem)
        self.safety = safety
        data = read_json(path)
        if not isinstance(data, dict):
            raise ConfigError(f"{self.name}: must be one {{...}} block")
        check_keys(self.name, data, MACRO_KEYS)
        self.parent = data.get("under")
        self.interval = data.get("every", 60)
        super().__init__(device, {"enabled": data.get("enabled", False), **settings}, log)
        self.when, self.unless = names(data.get("when")), names(data.get("unless"))
        self.screen = names(data.get("screen"))  # this is a menu, others can sit inside it
        self.menu = menu_screen(self.parent)     # the screen of the menu this one is inside
        self.threshold = data.get("threshold")
        self.max_taps = data.get("max_taps", safety.get("max_taps_per_run", 10))
        self.max_strikes = safety.get("strikes", 3)
        self.strikes = self.taps = 0
        self.others = 0   # taps by the macros it ran
        self.announced = None  # the last step that is in the log
        self.called = {}  # name -> the macro, for "run" steps
        self.looked = None  # the last screenshot while waiting for something
        self.templates = {}
        self.steps = data.get("steps") or []
        self.collect = data.get("collect")
        self._validate()
        self.never = vision.load("never/*")

    # Checking the file, so mistakes show up at Start and not halfway through.

    def _validate(self):
        if not (self.steps or self.screen):
            raise ConfigError(f"{self.name}: has no steps")
        self._load(self.name, self.when + self.unless + self.screen + self.menu)
        for number, step in enumerate(self.steps, 1):
            where = f"{self.name}, step {number}"
            check_keys(where, step, STEP_KEYS)
            actions = [a for a in ACTIONS[:-1] if a in step]
            if len(actions) > 1 or not (actions or "wait" in step):
                raise ConfigError(f"{where}: needs one of {', '.join(ACTIONS)}")
            if "swipe" in step:
                if not (self.when or self.menu or "if" in step):
                    raise ConfigError(f'{where}: a swipe is blind, so say where with "when" or "if"')
                if len(step["swipe"]) != 4 or not all(0 <= n <= 1 for n in step["swipe"]):
                    raise ConfigError(f"{where}: swipe is [x1, y1, x2, y2], each 0 to 1")
                hold = step.get("hold", 0)
                if type(hold) not in (int, float) or not 0 <= hold <= 8:
                    raise ConfigError(f"{where}: hold is 0 to 8 seconds")
            if "run" in step:
                self._link(where, step["run"])
            if step.get("pick", "only") not in ("only", "best"):
                raise ConfigError(f'{where}: pick is "only" or "best"')
            for key in PICTURE_KEYS:
                self._load(where, names(step.get(key)))

    def _link(self, where, name):
        """Gets another macro ready to run as a step of this one. It keeps all its own checks."""
        path = FOLDER / f"{name}.json"
        if not isinstance(name, str) or path.parent != FOLDER or path.stem != name:
            raise ConfigError(f"{where}: there is no macro called {name}")
        if name in self.callers:
            raise ConfigError(f"{where}: {' runs '.join((*self.callers, name))}, so it would never end")
        if not path.exists():
            raise ConfigError(f"{where}: there is no macro called {name}")
        data = read_json(path)
        if not isinstance(data, dict) or not data.get("steps"):
            raise ConfigError(f"{where}: {name} has no steps to run. Collecting things cannot be a step")
        if name not in self.called:
            self.called[name] = type(self)(path, self.device, {}, self.log, self.safety, self.callers)

    def _load(self, where, wanted):
        for name in wanted:
            if name.startswith("@"):
                if name not in DETECTORS:
                    raise ConfigError(f"{where}: no detector {name}. There is {', '.join(DETECTORS)}")
            elif name not in self.templates:
                self.templates[name] = vision.load(name)
                if not self.templates[name]:
                    raise ConfigError(f"{where}: no image templates/{name}.png")
                for template in self.templates[name]:
                    if not template.ready:
                        self.log(f"{self.name}: {template.name} is not ready, so it is never seen. "
                                 "Go to Pictures and press Find their size")

    # Looking

    def hits(self, img, wanted, step=None):
        """Every place where one of the images is, best first."""
        step = step or {}
        found = []
        for name in wanted:
            for template in self.templates[name]:
                found += vision.find(img, template, step.get("threshold", self.threshold),
                                     step.get("colour"))
        kept = []
        for hit in sorted(found, key=lambda h: -h.score):
            if not any(hit.near(k) for k in kept):
                kept.append(hit)
        return kept

    def sees(self, img, wanted):
        return any(DETECTORS[n](img) if n.startswith("@") else self.hits(img, [n])
                   for n in names(wanted))

    def showing(self, img, wanted):
        """Which of these are on the screen."""
        return [n for n in names(wanted) if self.sees(img, n)]

    def right_screen(self, img):
        return not (self.menu and not self.sees(img, self.menu)
                    or self.when and not self.sees(img, self.when)
                    or self.unless and self.sees(img, self.unless))

    def target(self, img, step):
        """The one thing this step may tap, or None."""
        hits = self.hits(img, names(step["tap"]), step)
        for other in self.hits(img, names(step.get("not_like")), {"threshold": 0.7}):
            hits = [h for h in hits if not (h.near(other) and other.score >= h.score)]
        if len(hits) > 1 and step.get("pick", "only") == "only":
            self.log(f"{self.name}: {len(hits)} look-alikes of {step['tap']}, not tapping")
            return None
        return hits[0] if hits else None

    def point(self, hit, step):
        """Where to tap for this hit. Offsets are in template pixels, so they follow its size."""
        if hit.empty:  # what is in a box is not known, so never press anything in there
            return hit.empty
        original = next(t for n in names(step["tap"]) for t in self.templates[n]
                        if t.name == hit.name)
        dx, dy = original.info.get("offset", step.get("offset", (0, 0)))
        scale = hit.w / original.img.shape[1]
        return round(hit.x + dx * scale), round(hit.y + dy * scale)

    def no_go(self, img):
        return no_go(img, self.never)

    def blocked(self, img, hit, x, y):
        """Name of what forbids to tap this hit at x, y, if anything."""
        no_go = self.no_go(img)
        # For a box, x and y are off its middle, and nothing in all of it may be forbidden.
        return (self.forbidden(no_go, x, y, hit.w, hit.h)
                or hit.empty and self.forbidden(no_go, hit.x, hit.y, hit.w, hit.h))

    @staticmethod
    def forbidden(no_go, x, y, w, h):
        """Name of a templates/never image that blocks tapping a w x h thing here, if any."""
        for bad, whole_screen in no_go:
            if whole_screen or (abs(bad.x - x) < (bad.w + w * 1.5) / 2
                                and abs(bad.y - y) < (bad.h + h * 1.5) / 2):
                return bad.name
        return None

    # Doing

    def start(self):
        super().start()
        self.strikes = 0

    def tick(self):
        self.taps = self.others = 0
        try:
            self._round()
            if self.all_taps:
                self.log(f"{self.name}: done, " + (
                    "1 tap" if self.all_taps == 1 else f"{self.all_taps} taps and scrolls"))
        except Done:
            pass
        except Failed as problem:
            self.strikes += 1
            self.log(f"{self.name}: {problem}")
            if self.strikes >= self.max_strikes:
                self.enabled = False
                self.log(f"{self.name}: switched off after {self.strikes} problems in a row. "
                         "Press Start to try again")
            return
        if self.all_taps:
            self.strikes = 0

    @property
    def all_taps(self):
        return self.taps + self.others

    def _round(self):
        if not self.right_screen(self.device.screen()):
            return
        try:
            self._steps()
        finally:
            self.device.now = None

    def _show(self, **what):
        """Tells the window what goes on. callers: the macros that run this one, and its own name."""
        self.device.now = {"macro": list(self.callers), **what}

    def _announce(self):
        """Puts the step in the log, once."""
        if self.announced != self.at:
            self.announced = self.at
            self.log(f"{self.name}: step {self.at + 1} of {len(self.steps)}, {words(self.steps[self.at])}")

    def _steps(self):
        self.announced = None
        for self.at, step in enumerate(self.steps):
            self._step(step)

    def _step(self, step):
        if not self._applies(step):
            self.log(Detail(f"{self.name}: step {self.at + 1} is not needed"))
            return
        self._show(step=self.at + 1, of=len(self.steps), does=step)
        # Many macros look every few seconds and find nothing to do. That would fill the log, so
        # until its first tap (see _count) only the window shows what it tries.
        if self.all_taps:
            self._announce()
        if "tap" in step:
            if "then_see" in step:
                return self._tap_until(step)
            for count in range(step.get("repeat", 1)):
                if not self._tap(step):
                    if count == 0:
                        self._nothing_to_tap(step)
                    return
        elif "wait_for" in step:
            if not self._until(step["wait_for"], True, step.get("timeout", 5)):
                if step.get("optional"):
                    return
                raise Failed(f"{' or '.join(names(step['wait_for']))} did not appear")
            if len(names(step["wait_for"])) > 1:  # say which one it was
                seen = self.showing(self.looked, step["wait_for"])
                self.log(Detail(f"{self.name}: {' and '.join(seen)} showed up"))
        elif "run" in step:
            self._run(step)
        elif "swipe" in step:
            # Repeats until "if" or "unless" says it is far enough.
            stuck = 0
            before = self.device.screen()
            for count in range(step.get("repeat", 1)):
                if count and not self.applies(step, before):
                    if "if" in step and not self.sees(before, step["if"]):
                        self.log(Detail(f"{self.name}: stopped scrolling, {step['if']} went out of view"))
                    break
                self._swipe(step, before)
                after = self.device.screen()  # also what the next swipe goes by, as nothing happens in between
                stuck = stuck + 1 if same_place(before, after, step["swipe"]) else 0
                before = after
                if "unless" in step and stuck == 2:  # the game may miss one swipe
                    break  # the end of the list
        else:
            self.device.wait(step["wait"])

    def _nothing_to_tap(self, step):
        if step.get("optional"):
            self.log(Detail(f"{self.name}: no {' or '.join(names(step['tap']))} to tap, so it goes on"))
            return
        if self.all_taps:  # quiet when there was nothing to do at all
            self.log(f"{self.name}: no {' or '.join(names(step['tap']))} to tap, so it ends here")
        raise Done

    def _tap_until(self, step):
        """Taps again only if "then_see" did not appear. Many buttons also close what they open."""
        missed = None
        for left in reversed(range(step.get("repeat", 1))):
            try:
                if not self._tap(step):
                    if missed:
                        raise missed
                    self._nothing_to_tap(step)
                return
            except NotSeen as problem:
                if missed is problem or not left:
                    raise
                missed = problem
                if not self._again(step):
                    return

    def _again(self, step):
        """Is another tap needed? Not if it appeared just now, a bit late."""
        if self.sees(self.device.screen(), step["then_see"]):
            return False
        self.log(f"{self.name}: {' or '.join(names(step['then_see']))} did not appear, "
                 "so it tries again")
        return True

    def _run(self, step):
        """Another macro, as one step. Nothing to do there is fine, a problem there stops this one too."""
        other = self.called[step["run"]]
        ready = self._ready(other, step.get("timeout", 5))
        if ready is None or not ready and step.get("optional"):
            self.log(f"{self.name}: goes on without {other.name}")
            return
        if not ready:
            if self.all_taps:
                self.log(f"{self.name}: {other.name} cannot start here, so it ends here")
            raise Done
        self._announce()
        try:
            other.play()
        except Failed as problem:
            raise Failed(f"{other.name}: {problem}") from problem
        finally:
            self.others += other.all_taps

    def play(self):
        """All its steps, for another macro. It counts its own taps, up to its own limit."""
        self.taps = self.others = 0
        try:
            self._steps()
        except Done:
            pass

    def _ready(self, other, timeout):
        """Waits for the screen of other. None if it is there, but other is not needed now."""
        end = time.monotonic() + timeout
        while True:
            img = self.device.screen()
            if other.right_screen(img):
                return True
            if other.unless and other.sees(img, other.unless):
                return None
            if time.monotonic() >= end:
                return False
            self.device.wait(0.3)

    def _applies(self, step):
        return ("if" not in step and "unless" not in step
                or self.applies(step, self.device.screen()))

    def applies(self, step, img):
        return not ("if" in step and not self.sees(img, step["if"])
                    or "unless" in step and self.sees(img, step["unless"]))

    def _tap(self, step):
        img = self.device.screen()
        hit = self.target(img, step)
        if hit and step.get("steady", True):
            before, img = hit, self.device.screen()
            hit = self.target(img, step)
            if hit and max(abs(hit.x - before.x), abs(hit.y - before.y)) > 5:
                self.log(Detail(f"{self.name}: {hit.name} is moving, not tapping"))
                hit = None
        if not hit:
            return False

        x, y = self.point(hit, step)
        height, width = img.shape[:2]
        if not (0 <= x < width and 0 <= y < height):
            raise Failed(f"{hit.name} plus its offset is off the screen")
        bad = self.blocked(img, hit, x, y)
        if bad:
            raise Failed(f"{bad} is in the way, not tapping {hit.name}")
        self._count()
        self.log(Detail(f"{self.name}: {hit.name} ({hit.score:.2f})"))
        self.device.tap(x, y)
        self.device.wait(step.get("wait", 1.0))
        timeout = step.get("timeout", 5)
        if "then_see" in step and not self._until(step["then_see"], True, timeout):
            raise NotSeen(f"tapped {hit.name}, but {step['then_see']} did not appear")
        if "then_gone" in step and not self._until(step["then_gone"], False, timeout):
            raise Failed(f"tapped {hit.name}, but {step['then_gone']} is still there")
        return True

    def _swipe(self, step, img):
        """img: a screenshot from just now."""
        # "if" was checked just now. "when" may be out of date after earlier steps.
        if "if" not in step and not self.right_screen(img):
            raise Failed("not on the right screen for the swipe")
        for template in self.never:
            if template.info.get("blocks") == "screen" and vision.find(img, template):
                raise Failed(f"{template.name} is in the way, not swiping")
        height, width = img.shape[:2]
        x1, y1, x2, y2 = step["swipe"]
        self._count()
        self.device.swipe(int(x1 * (width - 1)), int(y1 * (height - 1)),
                          int(x2 * (width - 1)), int(y2 * (height - 1)), step.get("ms", 400), step.get("hold", 0))
        self.device.wait(step.get("wait", 1.0))

    def _count(self):
        if self.taps >= self.max_taps:
            raise Failed(f"stopped at its limit of {self.max_taps} taps")
        self._announce()
        self.taps += 1

    def _until(self, wanted, visible, timeout):
        end = time.monotonic() + timeout
        while True:
            self.looked = self.device.screen()
            if self.sees(self.looked, wanted) == visible:
                return True
            if time.monotonic() >= end:
                return False
            self.device.wait(0.3)


def load_macros(device, data, log, broken=None):
    """All usable macros. A broken one is reported, noted in broken, and left out."""
    from .collect import Collector  # it builds on Macro
    macros = []
    for path in sorted(FOLDER.glob("*.json")):
        try:
            kind = Collector if "collect" in read_json(path) else Macro
            macros.append(kind(path, device, data["features"].get(path.stem, {}), log,
                               data.get("safety", {})))
        except (ConfigError, TypeError, ValueError) as error:
            log(f"macro left out: {error}")
            if broken is not None:
                broken[path.stem] = str(error)
    return macros
