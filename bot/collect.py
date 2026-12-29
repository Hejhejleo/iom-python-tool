"""Collectors: macros that keep tapping things of a kind, such as event ores and snowflakes.

A collector is a file in macros/ with a "collect" block instead of steps. The window
makes them, no code needed:
  area      [left, top, right, bottom] as 0..1. It never taps outside this
  still     images of things that stay where they are
  falling   images of things that fall. They may spin while falling
It only works while the "when" image is on screen, or the menu it is inside.
"""
import time

import cv2
import numpy as np

from . import shapes, vision
from .config import ConfigError
from .log import Detail
from .macros import Macro, check_keys, names

KEYS = {"area", "still", "falling", "still_threshold", "falling_threshold", "fall_speed",
        "taps_per_look"}
SMALL = 34          # falling things are shrunk to about this many pixels, for speed
BORROWED = 0.65     # images whose size is not exact must look at least this much alike
FALL_SPEED = (70, 230)  # pixels per second on a screen 900 wide


def screen_scale(img):
    return vision.game_scale(img) * 1440 / 900


class Spinning:
    """Finds images at any angle."""

    def __init__(self, templates):
        self.templates, self.size, self.patches = templates, None, []

    def _prepare(self, height, width):
        self.size, self.patches = (height, width), []
        pictures = [(p, t.mask_like(p), BORROWED if t.borrowed else 0)
                    for t in self.templates for p in [t.scaled(width, height)]]
        self.shrink = min(1, SMALL / max(max(p.shape[:2]) for p, _, _ in pictures))
        for picture, mask, least in pictures:
            small = cv2.resize(picture, None, fx=self.shrink, fy=self.shrink,
                               interpolation=cv2.INTER_AREA)
            mask = mask if mask is None else vision.fit(mask, small)
            h, w = small.shape[:2]
            cut = round(min(h, w) * 0.17)  # the corners are background once it turns
            for angle in range(0, 90 if self._four_sided(small) else 360, 10):
                turn = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), angle, 1)
                turned = cv2.warpAffine(small, turn, (w, h), borderMode=cv2.BORDER_REPLICATE)
                shape = None
                if mask is not None:
                    shape = cv2.warpAffine(mask, turn, (w, h), flags=cv2.INTER_NEAREST)
                    shape = shape[cut:h - cut, cut:w - cut]
                    if not shape.any():
                        continue
                self.patches.append((turned[cut:h - cut, cut:w - cut], shape, least))

    @staticmethod
    def _four_sided(img):
        """Does it look the same after a quarter turn, like a snowflake?"""
        side = min(img.shape[:2])
        top, left = (img.shape[0] - side) // 2, (img.shape[1] - side) // 2
        cut = round(side * 0.2)
        img = img[top + cut:top + side - cut, left + cut:left + side - cut]
        return cv2.matchTemplate(img, np.rot90(img).copy(), cv2.TM_CCOEFF_NORMED).max() > 0.5

    def find(self, img, box, threshold):
        """Centres of everything found inside box (left, top, right, bottom)."""
        if not self.templates:
            return []
        if self.size != img.shape[:2]:
            self._prepare(*img.shape[:2])
        left, top, right, bottom = box
        small = cv2.resize(img[top:bottom, left:right], None, fx=self.shrink, fy=self.shrink,
                           interpolation=cv2.INTER_AREA)
        hits = []
        searched = shapes.Searched(small)
        for patch, shape, least in self.patches:
            h, w = patch.shape[:2]
            if small.shape[0] < h or small.shape[1] < w:
                continue
            result = vision.match(small, patch) if shape is None else searched.match(patch, shape)
            for _ in range(vision.MAX_HITS):
                _, score, _, (x, y) = cv2.minMaxLoc(result)
                if score < max(threshold, least):
                    break
                hits.append((score, x + w / 2, y + h / 2))
                result[max(0, y - h // 2):y + h // 2 + 1,
                       max(0, x - w // 2):x + w // 2 + 1] = -1
        found = []
        for _, x, y in sorted(hits, reverse=True):
            if all(abs(x - a) > SMALL / 2 or abs(y - b) > SMALL / 2 for a, b in found):
                found.append((x, y))
        return [(int(x / self.shrink) + left, int(y / self.shrink) + top) for x, y in found]


class Collector(Macro):
    def _validate(self):
        what = self.collect
        if self.steps or not isinstance(what, dict):
            raise ConfigError(f'{self.name}: use either "steps" or a "collect" block')
        check_keys(self.name, what, KEYS)
        if not (self.when or self.menu):
            raise ConfigError(f'{self.name}: needs "when", an image only that screen has')
        area = what.get("area", [])
        if len(area) != 4 or not (0 <= area[0] < area[2] <= 1 and 0 <= area[1] < area[3] <= 1):
            raise ConfigError(f"{self.name}: area is [left, top, right, bottom], each 0 to 1")
        self.still, falling = names(what.get("still")), names(what.get("falling"))
        if not (self.still or falling):
            raise ConfigError(f"{self.name}: nothing to collect yet")
        self._load(self.name, self.when + self.unless + self.menu + self.still + falling)
        if any(t.box for name in self.still + falling for t in self.templates[name]):
            raise ConfigError(f"{self.name}: a kind of box is for popups, it cannot be collected")
        self.spinning = Spinning([t for n in falling for t in self.templates[n] if t.ready])
        self.start()

    def start(self):
        super().start()
        self.previous, self.seen_at, self.turn, self.busy = [], 0, 0, 0
        self.collecting = False

    def box(self, img):
        height, width = img.shape[:2]
        left, top, right, bottom = self.collect["area"]
        return int(left * width), int(top * height), int(right * width), int(bottom * height)

    def still_ones(self, img):
        """Things that stay put, in the order they are listed in the file."""
        left, top, right, bottom = self.box(img)
        found = []
        threshold = self.collect.get("still_threshold", 0.75)
        for name in self.still:
            for template in self.templates[name]:
                for hit in vision.find(img, template, threshold, quick=True, within=(left, top, right, bottom)):
                    if left <= hit.x < right and top <= hit.y < bottom:
                        same = next((f for f in found if f.near(hit)), None)
                        if same is None:
                            found.append(hit)
                        elif hit.score > same.score:  # keep its place, take the better name
                            found[found.index(same)] = hit
        return found

    def falling_ones(self, img, now):
        """Falling things as (x, y, sideways speed, falling speed)."""
        current = self.spinning.find(img, self.box(img),
                                     self.collect.get("falling_threshold", 0.5))
        passed, scale = now - self.seen_at, screen_scale(img)
        slow, fast = (v * scale for v in self.collect.get("fall_speed", FALL_SPEED))
        moving = []
        if 0 < passed < 2:
            for x, y in current:
                # Only count what fell since the last screenshot, at a likely speed. Things
                # that stay put, walk or go up are not it, so this weeds out wrong finds.
                speeds = [((x - a) / passed, (y - b) / passed) for a, b in self.previous]
                speeds = [s for s in speeds if slow < s[1] < fast and abs(s[0]) < fast * 0.6]
                if speeds:
                    side, fall = min(speeds, key=lambda s: abs(s[0]))
                    # They swing from side to side, so do not trust the sideways speed fully.
                    moving.append((x, y, side / 2, fall))
        self.previous, self.seen_at = current, now
        return moving

    def tick(self):
        now = time.monotonic()
        img = self.device.screen()
        if not self.right_screen(img):
            self.previous = []
            if self.collecting:
                self.collecting, self.device.now = False, None
            return
        self._show(text="Collecting")
        if not self.collecting:
            self.collecting = True
            self.log(f"{self.name}: collecting")
        left, top, right, bottom = self.box(img)
        no_go = None

        def allowed(x, y, w, h):
            nonlocal no_go
            if not (left <= x < right and top <= y < bottom):
                return False
            if no_go is None:  # it takes a while, so only if there is something to tap
                no_go = self.no_go(img)
            return not self.forbidden(no_go, x, y, w, h)

        for x, y, side, fall in self.falling_ones(img, now):
            # It kept falling while the screenshot was made and searched.
            late = time.monotonic() - now
            x, y = int(x + side * late), int(y + fall * late)
            if allowed(x, y, 0, 0):
                self.log(Detail(f"{self.name}: falling, {fall:.0f} px/s"))
                self.device.tap(x, y)

        # Something may be falling: look again right away, but do not forget the rest.
        self.busy = self.busy + 1 if self.previous else 0
        if self.busy % 4:
            return

        # A few at a time, so falling things get their turn. Then on with the next ones.
        ores = [hit for hit in self.still_ones(img) if allowed(hit.x, hit.y, hit.w, hit.h)]
        count = min(len(ores), self.collect.get("taps_per_look", 4))
        for number in range(count):
            hit = ores[(self.turn + number) % len(ores)]
            self.log(Detail(f"{self.name}: {hit.name}"))
            self.device.tap(hit.x, hit.y)
        self.turn = (self.turn + count) % len(ores) if ores else 0
