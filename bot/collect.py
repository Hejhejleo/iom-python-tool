"""Collectors: macros that keep tapping things of a kind, such as event ores and snowflakes.

A collector is a file in macros/ with a "collect" block instead of steps. The window
makes them, no code needed:
  area      [left, top, right, bottom] as 0..1. It never taps outside this
  still     images of things that stay where they are
  falling   images of things that fall. They may spin while falling
  flying    images of things that cross the screen in any direction, such as stars. They may spin too
It only works while the "when" image is on screen, or the menu it is inside.
"""
import time

import cv2
import numpy as np

from . import shapes, vision
from .config import ConfigError
from .log import Detail
from .macros import Macro, check_keys, names

KEYS = {"area", "still", "falling", "flying", "still_threshold", "falling_threshold", "flying_threshold",
        "fall_speed", "fly_speed",
        "taps_per_look"}
SMALL = 34          # falling things are shrunk to about this many pixels, for speed
BORROWED = 0.65     # images whose size is not exact must look at least this much alike
FALL_SPEED = (70, 230)  # pixels per second on a screen 900 wide
FLY_SPEED = (50, 1500)  # the same for things that fly
FLY_COLOUR = 45     # how far their colours may be off. Falling things are told apart by how they move instead
REMEMBER = 2.5      # seconds that a flying thing is followed


def screen_scale(img):
    return vision.game_scale(img) * 1440 / 900


class Spinning:
    """Finds images at any angle. colour: how far the colours may be off, or None for any."""

    def __init__(self, templates, colour=None):
        self.templates, self.colour, self.size, self.patches = templates, colour, None, []

    def _prepare(self, height, width):
        self.size, self.patches = (height, width), []
        pictures = [(p, t.mask_like(p), BORROWED if t.borrowed else 0)
                    for t in self.templates for p in [t.scaled(width, height)]]
        self.shrink = min(1, SMALL / max(max(p.shape[:2]) for p, _, _ in pictures))
        for picture, mask, least in pictures:
            turns = self._cut_out(picture, mask) if mask is not None else self._whole(picture)
            self.patches += [(patch, shape, least) for patch, shape in turns]

    def _whole(self, picture):
        """A picture without a shape, at every angle."""
        small = cv2.resize(picture, None, fx=self.shrink, fy=self.shrink, interpolation=cv2.INTER_AREA)
        h, w = small.shape[:2]
        cut = round(min(h, w) * 0.17)  # the corners are background once it turns
        for angle in range(0, 90 if self._four_sided(small) else 360, 10):
            turn = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), angle, 1)
            turned = cv2.warpAffine(small, turn, (w, h), borderMode=cv2.BORDER_REPLICATE)
            yield turned[cut:h - cut, cut:w - cut], None

    def _cut_out(self, picture, mask):
        """A picture with a shape, at every angle. All of it counts, also the points of a star."""
        h, w = picture.shape[:2]
        side = int(np.hypot(h, w)) + 2
        counts = (mask > 0).astype(np.float32)[:, :, None]
        # What is see-through counts for nothing, or its colour would get into the edges.
        layers = np.dstack([picture * counts, counts]).astype(np.float32)
        small = max(3, round(side * self.shrink))
        first = None
        for angle in range(0, 360, 10):
            turn = cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), angle, 1)
            turn[:, 2] += (side - w) / 2, (side - h) / 2
            turned = cv2.resize(cv2.warpAffine(layers, turn, (side, side)), (small, small), interpolation=cv2.INTER_AREA)
            part = turned[:, :, 3]
            shape = np.where(part > 0.7, 255, 0).astype(np.uint8)
            if not shape.any():
                continue
            patch = np.clip(turned[:, :, :3] / np.maximum(part, 0.01)[:, :, None], 0, 255).astype(np.uint8)
            if angle == 0:
                first = patch, shape
            elif angle == 90 and first and self._alike(*first, patch, shape):
                return
            left, top, wide, tall = cv2.boundingRect(shape)
            box = np.s_[top:top + tall, left:left + wide]
            yield patch[box], shape[box]

    @staticmethod
    def _alike(one, shape, other, other_shape):
        """Does it look the same after a quarter turn? Then the other three quarters are not needed."""
        both = (shape > 0) & (other_shape > 0)
        if both.sum() < 0.8 * (shape > 0).sum():
            return False
        a, b = (p[both].astype(float) - p[both].mean(axis=0) for p in (one, other))
        return (a * b).sum() / max(np.sqrt((a * a).sum() * (b * b).sum()), 1e-6) > 0.8

    @staticmethod
    def _four_sided(img):
        """The same for a picture without a shape, like a snowflake."""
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
                if self.colour is None or vision.colour_off(small[y:y + h, x:x + w], patch, shape) <= self.colour:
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
        self.still, falling, flying = (names(what.get(key)) for key in ("still", "falling", "flying"))
        if not (self.still or falling or flying):
            raise ConfigError(f"{self.name}: nothing to collect yet")
        self._load(self.name, self.when + self.unless + self.menu + self.still + falling + flying)
        if any(t.box for name in self.still + falling + flying for t in self.templates[name]):
            raise ConfigError(f"{self.name}: a kind of box is for popups, it cannot be collected")
        self.spinning = Spinning([t for n in falling for t in self.templates[n] if t.ready])
        self.flyers = Spinning([t for n in flying for t in self.templates[n] if t.ready], FLY_COLOUR)
        self.start()

    def start(self):
        super().start()
        self.previous, self.seen_at, self.turn, self.busy = [], 0, 0, 0
        self.collecting = False
        self.trail = []  # the last looks at flying things: (time, places)

    def forget(self):
        """Another screen came in between, so nothing there can be the same thing."""
        self.previous, self.trail = [], []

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
        if not self.spinning.templates:
            return []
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

    def flying_ones(self, img, now):
        """Things that cross the screen, as (x, y, sideways speed, downward speed).

        They may go any way, so moving alone says little: two wrong finds look like that too. They count
        once three looks are on a straight line, at a steady speed. That also tells where they will be.
        """
        if not self.flyers.templates:
            return []
        current = self.flyers.find(img, self.box(img), self.collect.get("flying_threshold", 0.5))
        self.trail = [(then, places) for then, places in self.trail if 0 < now - then < REMEMBER][-3:]
        scale = screen_scale(img)
        slow, fast = (v * scale for v in self.collect.get("fly_speed", FLY_SPEED))
        moving = []
        for x, y in current:
            lines = []
            for n, (middle, ones) in enumerate(self.trail):
                for start, others in self.trail[:n]:
                    for a, b in others:
                        side, down = (x - a) / (now - start), (y - b) / (now - start)
                        if not slow < np.hypot(side, down) < fast:
                            continue
                        # Where it should have been at the look in between.
                        late = middle - start
                        room = 12 * scale + 0.1 * np.hypot(x - a, y - b)
                        off = min((np.hypot(a + side * late - c, b + down * late - d) for c, d in ones), default=room)
                        if off < room:
                            lines.append((off, side, down))
            if lines:
                moving.append((x, y, *min(lines)[1:]))
        self.trail.append((now, current))
        return moving

    def tick(self):
        now = time.monotonic()
        img = self.device.screen()
        if not self.right_screen(img):
            self.forget()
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

        moving = [("falling", one) for one in self.falling_ones(img, now)]
        moving += [("flying", one) for one in self.flying_ones(img, now)]
        for how, (x, y, side, fall) in moving:
            # It kept moving while the screenshot was made and searched.
            late = time.monotonic() - now
            x, y = int(x + side * late), int(y + fall * late)
            if allowed(x, y, 0, 0):
                self.log(Detail(f"{self.name}: {how}, {np.hypot(side, fall):.0f} px/s"))
                self.device.tap(x, y)

        # Something may be on its way: look again right away, but do not forget the rest.
        self.busy = self.busy + 1 if self.previous or self.trail and self.trail[-1][1] else 0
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
