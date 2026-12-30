"""Click it once: the user clicks on a screenshot, the bot presses that in the game, and remembers it.

Every press goes through the same checks as a tap of a macro: what was clicked must be on the screen
now, once, in its place, in two screenshots in a row, and away from never-tap pictures. So what could
be pressed here can also be pressed by the macro that is made from it.
"""
import time
from pathlib import Path

import cv2
import numpy as np

from . import capture, macros, vision
from .config import ConfigError
from .device import Device
from .record import Shots

STILL = 0.02        # part of the screen that may change while it counts as standing still
SAME_SCREEN = 0.4   # and while it counts as the same screen of the game
LONGEST = 3         # seconds to wait for it to stand still. Some screens never do


def small(img):
    """Enough of a screenshot to compare it with others."""
    return cv2.resize(img, (45, 80), interpolation=cv2.INTER_AREA).astype(int)


def changed(one, two):
    """Which part of two small ones is different, 0 to 1."""
    return float((np.abs(one - two).max(axis=2) > 25).mean())


def twin(templates, img, box, anywhere):
    """The one of these pictures that shows the same thing as box, and works in that place."""
    height, width = img.shape[:2]
    x, y, w, h = box
    for template in templates:
        area = template.info.get("area")
        if template.box or template.name.startswith("never/") or anywhere and area:
            continue
        tall, wide = template.scaled(width, height).shape[:2]
        if not (0.75 < wide / w < 1.33 and 0.75 < tall / h < 1.33):
            continue
        for hit in vision.find(img, template):
            if abs(hit.x - x - w / 2) < w / 4 and abs(hit.y - y - h / 2) < h / 4:
                return template
    return None


class Live:
    def __init__(self, data, log, make=Device):
        self.log = log
        self.shots, self.times = Shots(), []
        self.small = []      # the same, small
        self.on = []         # which screen of the game each one shows: 0 for the first, and so on
        self.pieces = []     # new pictures: {"template", "shot", "box", "mask", "anywhere", "name" once saved}
        self.before = None   # the screen just before the last tap
        self.device = make(data, log)
        self.device.connect()
        self.look()

    def _add(self, img, screen=None):
        """screen: which one it is, if that is known."""
        new = small(img)
        near = [changed(new, other) for other in self.small]
        if screen is None:
            screen = self.on[near.index(min(near))] if near and min(near) < SAME_SCREEN else max(self.on, default=-1) + 1
        self.small.append(new)
        self.on.append(screen)
        self.times.append(time.monotonic())
        self.shots.append(img)  # last, as the window shows it from then on
        return len(self.shots) - 1

    def look(self, screen=None):
        """Adds a screenshot as soon as nothing moves. Gives its number."""
        img, end = self.device.screen(), time.monotonic() + LONGEST
        while time.monotonic() < end:
            self.device.wait(0.25)
            last, img = img, self.device.screen()
            if changed(small(last), small(img)) < STILL:
                break
        return self._add(img, screen)

    def _picture(self, shot, box, mask, anywhere):
        """What was pointed at, as (picture, its number if it is new). One there is already is used again."""
        if not 0 <= shot < len(self.shots):
            raise ConfigError("That screenshot is gone. Start again")
        img, box = self.shots[shot], [int(n) for n in box]
        cut, info = capture.cut(img, box, anywhere, mask)  # complains if it is no good
        for number, piece in enumerate(self.pieces):
            if twin([piece["template"]], img, box, anywhere):
                return piece["template"], number
        known = twin((t for t in vision.load_all(lambda _text: None) if t.ready), img, box, anywhere)
        if known:
            return known, None
        number = len(self.pieces)
        template = vision.Template(Path(f"new/{number}.png"), cut, info)
        self.pieces.append({"template": template, "shot": shot, "box": box, "mask": mask, "anywhere": anywhere})
        return template, number

    def _find(self, template, box):
        """Where it is right now, as (screenshot, place). Complains if a macro could not tap it."""
        self.device.front_at = float("-inf")  # ask again, the user may have done something
        if not self.device.game_in_front():
            raise ConfigError("The game is not the open app. Open it, and press Look again")
        hit = None
        for _ in range(2):
            img, before = self.device.screen(), hit
            hits = vision.find(img, template)
            if len(hits) > 1:
                raise ConfigError(f"{len(hits)} places on this screen look like it, so the bot would not know which one. "
                                  "Make the box bigger, or pick something more special")
            x, y, w, h = box
            hit = hits[0] if hits else None
            if not hit or abs(hit.x - x - w / 2) > w or abs(hit.y - y - h / 2) > h:
                self._add(img)
                raise ConfigError("It is not there any more. This is how the game looks now, so click again")
            if before and max(abs(hit.x - before.x), abs(hit.y - before.y)) > 5:
                raise ConfigError("It is moving, so the bot cannot press it safely")
        return img, hit

    def _told(self, template, number, shot):
        """What the page needs to know. appeared: it was not there yet before the last tap."""
        return {"piece": number, "name": None if number is not None else template.name, "screen": self.on[shot],
                "appeared": self.before is not None and not vision.find(self.before, template)}

    def press(self, shot, box, mask=None, anywhere=False):
        had = len(self.pieces)
        try:
            template, number = self._picture(shot, box, mask, anywhere)
            img, hit = self._find(template, box)
            dx, dy = template.info.get("offset", (0, 0))
            scale = hit.w / template.img.shape[1]
            x, y = round(hit.x + dx * scale), round(hit.y + dy * scale)
            bad = macros.Macro.forbidden(macros.no_go(img, vision.load("never/*")), x, y, hit.w, hit.h)
            if bad:
                raise ConfigError(f"This is on or next to {bad.split('/')[1].replace('_', ' ')}, which the bot must never tap")
            told = self._told(template, number, shot)
            self.device.tap(x, y)
        except (ConfigError, RuntimeError):
            del self.pieces[had:]  # nothing came of it
            raise
        self.before = img
        self.device.wait(0.5)
        new = self.look()
        return {**told, "shot": new, "to": self.on[new]}

    def stays(self, shot, box, mask=None):
        """Something that stays in place while the list scrolls, so the macro knows where it is."""
        template, number = self._picture(shot, box, mask, False)
        return self._told(template, number, shot)

    def scroll(self, up, piece=None, name=None):
        """Scrolls a bit. piece or name: what must be on the screen, from stays(). Says if it still is."""
        template = self.pieces[piece]["template"] if piece is not None else vision.Template(vision.TEMPLATES / f"{name}.png")
        self.device.front_at = float("-inf")
        img = self.device.screen()
        if not self.device.game_in_front() or not vision.find(img, template):
            self._add(img)
            raise ConfigError("This is another screen by now, so it did not scroll")
        if any(whole for _, whole in macros.no_go(img, vision.load("never/*"))):
            raise ConfigError("A never-tap picture that stops everything is showing")
        height, width = img.shape[:2]
        start, end = (0.4, 0.7) if up else (0.7, 0.4)
        self.device.swipe(width // 2, int(start * height), width // 2, int(end * height), 600)
        self.device.wait(0.5)
        new = self.look(self.on[-1])  # it looks different, but it is the same screen
        return {"shot": new, "still": bool(vision.find(self.shots[new], template)),
                "moved": not macros.same_place(img, self.shots[new], (0.5, start, 0.5, end))}

    def save(self, names):
        """Saves the new pictures. names: {number: name}. All or nothing."""
        todo = {int(n): name for n, name in names.items() if self.pieces[int(n)].get("name") != name}
        for number, name in todo.items():
            if not capture.valid_name(name) or name.startswith(("never/", "new/")):
                raise ConfigError("Use only letters, numbers, _ and - in picture names")
            if (vision.TEMPLATES / f"{name}.png").exists() or list(names.values()).count(name) > 1:
                raise ConfigError(f"There already is a picture called {name}")
        for number, name in todo.items():
            piece = self.pieces[number]
            capture.save(self.shots[piece["shot"]], piece["box"], name, piece["anywhere"], piece["mask"])
            piece["name"] = name
