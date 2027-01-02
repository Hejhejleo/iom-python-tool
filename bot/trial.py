"""Try it: runs one macro one time, and tells about every step.

It is the real macro with real taps and all its checks. The classes here only listen in: what was
on the screen, how alike it was, where it tapped, and why it went no further. Every event is a
plain dictionary with positions in screenshot pixels, as in rehearse.py, for the window to draw.
"""
import threading
import time

from . import config, macros, vision
from .collect import Collector
from .device import Device, Stopped
from .macros import Done, Failed, Macro, names
from .record import Shots
from .rehearse import boxes

COLLECT_FOR = 10  # seconds to try a collector, which has no end by itself
MOST = 60         # taps of a collector to show
CLOSE = 0.5       # less alike than this is not worth pointing at


def pretty(name):
    """Shop › claim button, for shop/claim_button."""
    group, _, short = name.replace("_", " ").partition("/")
    group = "Main screen" if group == "main" else group.capitalize()
    return f"{group} › {short}" if short else name


def either(wanted):
    return " or ".join(pretty(n) for n in names(wanted))


class Filmed:
    """Goes in front of a device class. Remembers the last screenshot, and tells about every tap."""
    last = None
    told = None  # called with (screenshot, x1, y1, x2, y2) after each tap and swipe

    def screen(self):
        self.last = super().screen()
        return self.last

    def _input(self, text, *numbers):
        self.front_at = float("-inf")  # ask again, it may have closed since the last tap
        if not self.game_in_front():
            raise Failed("the game is not the open app any more")
        img = self.last
        super()._input(text, *numbers)
        if self.told:
            self.told(img, *numbers[:4])


class FilmedDevice(Filmed, Device):
    pass


class Followed:
    """Goes in front of Macro or Collector. note(ok, text, img, **marks) gets every event.

    ok: True, False for what stops it, or None for something to look at.
    """
    note = ask = None  # ask(text, img, **marks) waits for the user before every tap, if there is one
    at = None          # number of the step, from 0
    said = aim = doing = None
    skipped = False

    def follow(self, note, ask=None):
        self.note, self.ask, self.device.told = note, ask, self._sent
        usual = self.log

        def log(text):
            self.said = str(text).removeprefix(f"{self.name}: ")
            usual(text)
        self.log = log
        for other in self.called.values():  # the macros it runs tell about themselves
            other.follow(self._named(other, note), ask and self._named(other, ask))
        self.device.told = self._sent

    @staticmethod
    def _named(other, tell):
        """Puts the name of the other macro in front of what it says."""
        if tell is None:
            return None

        def named(*args, **marks):
            place = next(i for i, arg in enumerate(args) if isinstance(arg, str) and arg != "ask")
            return tell(*args[:place], f"{other.name}: {args[place]}", *args[place + 1:], **marks)
        return named

    def nice(self, text):
        """Picture names in a message, as the window shows them."""
        text = str(text).replace("['", "").replace("']", "").replace("', '", " or ")
        for name in sorted(self.templates, key=len, reverse=True):
            text = text.replace(name, pretty(name))
        return text[:1].upper() + text[1:]

    def closest(self, img, wanted, step=None):
        """Why none of these is seen: (text, marks). With several, it tells about each of them."""
        wanted = names(wanted)
        if len(wanted) > 1:
            each = [(name, *self.closest(img, name, step)) for name in wanted]
            return ("none of them matches. " + ". ".join(f"{pretty(n)}: {why}" for n, why, _ in each),
                    {"bad": [box for _, _, marks in each for box in marks.get("bad", [])]})
        best = None
        templates = [t for n in wanted for t in self.templates.get(n, ())]
        if templates and not any(t.ready for t in templates):
            return "the bot does not know yet how big it is in your game. See Pictures", {}
        for name in wanted:
            for template in self.templates.get(name, ()):
                hit = vision.best_score(img, template)
                limit = ((step or {}).get("threshold") or self.threshold
                         or template.info.get("threshold", 0.9))
                if hit and (best is None or hit.score - limit > best[0].score - best[1]):
                    best = hit, limit
        if best is None or best[0].score < CLOSE:
            return "nothing on the screen looks like it", {}
        hit, limit = best
        if hit.score >= limit:
            return "the shape is there, but in other colours. Maybe it is greyed out", {"bad": boxes([hit])}
        return (f"the closest is {hit.score:.0%} alike, and it needs {limit:.0%}",
                {"bad": boxes([hit])})

    def run(self):
        """One round. Gives how it ended: done, ended (nothing to tap), or failed."""
        self.taps = self.others = 0
        try:
            if not self._starts(self.device.screen()):
                return "failed"
            if self.collect:
                return self._collect()
            self._round()
            if self.all_taps:
                self.note(True, "This is how the game looked after it", self.device.screen())
            return "done"
        except Done:
            return "ended"
        except Failed as problem:
            self._explain(problem)
            return "failed"

    def _starts(self, img, stops=False):
        """stops: what to call it if it does not start, False for a problem."""
        for wanted, visible in ((self.menu, True), (self.when, True), (self.unless, False)):
            if not wanted or self.sees(img, wanted) == visible:
                continue
            if visible:
                why, marks = self.closest(img, wanted)
                self.note(stops, f"It does not start here: {either(wanted)} is not showing, "
                          f"{why}", img, **marks)
            else:
                self.note(stops, f"It does not start here, because {either(wanted)} is showing", img)
            return False
        self.note(True, "It is on the right screen, so it starts", img)
        return True

    def _explain(self, problem):
        """What stopped it, with what the bot saw at that moment."""
        if isinstance(problem.__cause__, Failed):
            return  # in a macro it ran, which has told about it
        img, step = self.device.last, self.doing or {}
        text, marks = self.nice(problem), {}
        wanted = step.get("then_see") or step.get("wait_for")
        if wanted and "did not appear" in text and not self.sees(img, wanted):
            why, marks = self.closest(img, wanted)
            text = f"{text}, {why}"
        self.note(False, text, img, **marks)

    def _collect(self):
        until = time.monotonic() + COLLECT_FOR
        while time.monotonic() < until and self.taps < MOST:
            self.tick()
            self.device.wait(0.05)
        self.note(True if self.taps else None, f"Tried it for {COLLECT_FOR} seconds, with "
                  f"{self.taps} tap{'' if self.taps == 1 else 's'}", self.device.last)
        return "done" if self.taps else "ended"

    # What the macro does, with a word about it

    def _applies(self, step):
        fits = super()._applies(step)
        self.skipped = not fits
        if not fits:
            img = self.device.last
            if "if" in step and not self.sees(img, step["if"]):
                why = f"{either(step['if'])} is not showing"
            else:
                why = f"{either(step['unless'])} is showing already"
            self.note(True, f"Not needed, {why}", img)
        return fits

    def _step(self, step):
        self.doing, self.said, before, since = step, None, self.taps, time.monotonic()
        self.first = before
        super()._step(step)
        if self.skipped:
            return
        img, passed = self.device.last, time.monotonic() - since
        if "wait_for" in step:
            seen = self.showing(img, step["wait_for"])
            if seen:
                self.note(True, f"{' and '.join(map(pretty, seen))} showed up after {passed:.1f} s", img,
                          good=boxes(self.hits(img, [n for n in seen if not n.startswith("@")])))
            else:
                self.note(None, f"{either(step['wait_for'])} did not show up, so it goes on", img)
        elif "swipe" in step and "unless" in step:
            if self.sees(img, step["unless"]):
                self.note(True, f"{either(step['unless'])} is showing now", img)
            else:
                why = self.said if self.said and "scrolling" in self.said else (
                    f"{either(step['unless'])} did not show up, {self.closest(img, step['unless'])[0]}")
                self.note(None, self.nice(why), img)
        elif not {"tap", "swipe", "run"} & set(step):
            self.note(True, f"Paused {step['wait']} s", None)

    def _ready(self, other, timeout):
        ready = super()._ready(other, timeout)
        other._starts(self.device.last, None)
        return ready

    def _run(self, step):
        self.device.told = self.called[step["run"]]._sent
        try:
            super()._run(step)
        finally:
            self.device.told = self._sent

    def play(self):
        try:
            super().play()
        except Failed as problem:
            self._explain(problem)
            raise

    def target(self, img, step):
        self.aim = super().target(img, step)
        return self.aim

    def _tap(self, step):
        self.said = None
        if super()._tap(step):
            for key, text in (("then_see", "appeared"), ("then_gone", "went away")):
                if key in step:
                    self.note(True, f"{either(step[key])} {text}", self.device.last)
            return True
        img, hits = self.device.last, None
        what = either(step["tap"])
        if self.taps > self.first and "then_see" in step:
            return False  # the tap before did not work, and that gets told
        if self.taps > self.first:
            self.note(True, f"{what} is not there any more, so on to the next step", img)
            return False
        if self.said:  # several of them, or it moves
            hits = self.hits(img, names(step["tap"]), step)
            why, marks = self.nice(self.said), {"bad": boxes(hits)}
        else:
            text, marks = self.closest(img, step["tap"], step)
            why = f"{what} is not there, {text}"
        on = " It goes on without it" if step.get("optional") else " So it ends here"
        self.note(True if step.get("optional") else None, f"{why}.{on}", img, **marks)
        return False

    def _again(self, step):
        again, what = super()._again(step), either(step["then_see"])
        self.note(None if again else True, f"{what} did not appear, so it tries again" if again
                  else f"{what} appeared", self.device.last)
        return again

    def _count(self):
        if self.ask:
            self._ask_first()
        super()._count()  # after the question, or a tap that never came would count

    def _ask_first(self):
        step, img = self.doing, self.device.last
        if "tap" in step:
            hit, (x, y) = self.aim, self.point(self.aim, step)
            self.ask(f"Tap {pretty(hit.name)}?", img, good=boxes([hit]), point=[x, y])
            now = self.device.screen()  # a while has passed, so check it all again
            again = self.target(now, step)
            if not again or max(abs(again.x - hit.x), abs(again.y - hit.y)) > 5:
                raise Failed(f"{hit.name} moved or went away while it waited for you")
            bad = self.blocked(now, again, x, y)
            if bad:
                raise Failed(f"{bad} is in the way, not tapping {hit.name}")
        else:
            height, width = img.shape[:2]
            x1, y1, x2, y2 = step["swipe"]
            self.ask("Scroll?", img, arrow=[int(x1 * width), int(y1 * height),
                                            int(x2 * width), int(y2 * height)])
            now = self.device.screen()
            if not (self.sees(now, step["if"]) if "if" in step else self.right_screen(now)):
                raise Failed("the screen changed while it waited for you")

    def _sent(self, img, x1, y1, x2, y2):
        if self.collect:
            self.taps += 1
            moves = next((text for word, text in (("falling,", "falls"), ("flying,", "flies across")) if word in (self.said or "")), None)
            self.note(True, f"Tapped something that {moves}" if moves
                      else f"Tapped {self.nice(self.said)}", img, point=[x1, y1])
        elif (x1, y1) != (x2, y2):
            way = ("right" if x1 > x2 else "left") if abs(x2 - x1) > abs(y2 - y1) else (
                "down" if y1 > y2 else "up")
            self.note(True, f"Scrolled {way}", img, arrow=[x1, y1, x2, y2])
        else:
            self.note(True, f"Tapped {pretty(self.aim.name)}, {self.aim.score:.0%} alike", img,
                      good=boxes([self.aim]), point=[x1, y1])


class FollowedMacro(Followed, Macro):
    pass


class FollowedCollector(Followed, Collector):
    pass


class Trial:
    """One try, on its own thread, with everything the window wants to show of it."""

    def __init__(self, name, careful, log, make=FilmedDevice):
        path = macros.FOLDER / f"{name}.json"
        if not path.exists():
            raise config.ConfigError(f"There is no {name}. Save it first")
        data = config.load()
        self.name, self.log = name, log
        self.events, self.shots, self.times = [], Shots(), []
        self.state, self.version = "running", 0
        self.answered, self.lock, self.kept = threading.Event(), threading.Lock(), None
        self.began = time.monotonic()
        self.device = make(data, log)
        kind = FollowedCollector if "collect" in config.read_json(path) else FollowedMacro
        self.macro = kind(path, self.device, {}, log, data.get("safety", {}))
        self.macro.follow(self.note, self.ask if careful else None)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    @property
    def running(self):
        return self.state in ("running", "asking")

    def look(self):
        with self.lock:
            return {"name": self.name, "state": self.state, "version": self.version,
                    "taps": self.macro.all_taps, "events": list(self.events)}

    def note(self, ok, text, img, **marks):
        shot = None
        if img is not None:
            if img is not self.kept:  # often several events are about the same screenshot
                self.shots.append(img)
                self.times.append(time.monotonic())
                self.kept = img
            shot = len(self.shots) - 1
        with self.lock:
            if self.events and self.events[-1]["ok"] == "ask":
                self.events.pop()  # answered, and this is what came of it
            self.events.append({"step": self.macro.at, "ok": ok, "text": text, "shot": shot,
                                "time": round(time.monotonic() - self.began, 1), **marks})
            self.version += 1

    def _become(self, state):
        with self.lock:
            self.state = state
            self.version += 1

    def ask(self, text, img, **marks):
        self.answered.clear()
        self.note("ask", text, img, **marks)
        self._become("asking")
        while not self.answered.is_set():
            self.device.wait(0.1)
        self._become("running")

    def stop(self):
        self.device.stop_event.set()

    def _run(self):
        self.log(f"trying {self.name} once")
        try:
            self.device.connect()
            if not self.device.game_in_front():
                self.note(False, "The game is not the open app. Open it, and try again",
                          self.device.screen())
                end = "failed"
            else:
                end = self.macro.run()
        except Stopped:
            self.note(None, "You stopped it", None)
            end = "stopped"
        except Exception as error:
            self.note(False, str(error), None)
            end = "failed"
        self.log(f"tried {self.name}: {end}, {self.macro.all_taps} taps and scrolls")
        self._become(end)
