"""Image matching, with the checks that keep look-alikes from being tapped.

An image is templates/<group>/<name>.png. See-through parts of it do not count, so a picture can
have any shape. Next to it may sit <name>.json:
  screen     [width, height] of the screen it was captured on, used for scaling
  area       [left, top, right, bottom] as 0..1, the only place it may be found
  threshold  how alike the shape must be, 0..1 (default 0.9)
  colour     how far the colours may be off, 0..255 (default 30, false = any)
  offset     [x, y] from the image to where to tap, in pixels of this image
  kind       "box": not this image, but any box like it, with the same place and about the same size.
             What is in it does not count. See panels.py
  size       for an image from a file: "unknown" until its size in the game is known, it matches
             nothing yet. "borrowed" if the size was taken from another picture, so it is not exact
"""
from dataclasses import dataclass
from fnmatch import fnmatch

import cv2
import numpy as np

from . import panels, shapes
from .config import ROOT, ConfigError, read_json

TEMPLATES = ROOT / "templates"
KEYS = {"screen", "area", "threshold", "colour", "offset", "blocks", "size", "kind"}
MAX_HITS = 20
cv2.setNumThreads(2)  # with more it is hardly faster, but takes far more of the computer
AROUND = (1, 0.97, 1.03, 0.94, 1.06)  # sizes to try if it is not known exactly


@dataclass
class Hit:
    name: str
    x: int
    y: int
    w: int
    h: int
    score: float
    empty: tuple = None  # for a box: a spot in it where nothing is

    def near(self, other):
        return (abs(self.x - other.x) <= max(self.w, other.w) // 2
                and abs(self.y - other.y) <= max(self.h, other.h) // 2)


class Template:
    def __init__(self, path, img=None, info=None):
        """Reads the files, or takes img and info for a picture that is not saved yet."""
        self.name = f"{path.parent.name}/{path.stem}"
        if img is not None:
            (self.img, self.mask), self.info = split(img), info
            return
        # imdecode, because imread cannot open paths with special letters on Windows
        data = np.fromfile(str(path), np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
        if img is None:
            raise ConfigError(f"{self.name}.png is not a readable image")
        if img.ndim != 3 or img.shape[2] != 4 or img.dtype != np.uint8:
            img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        self.img, self.mask = split(img)
        info = path.with_suffix(".json")
        self.info = read_json(info) if info.exists() else {}
        if not self.box and too_plain(self.img, self.mask):
            raise ConfigError(f"{self.name}.png is one flat colour, so it would match anywhere")
        unknown = set(self.info) - KEYS
        if unknown:
            raise ConfigError(f"{self.name}.json: unknown {', '.join(sorted(unknown))}")

    @property
    def box(self):
        """Is it a kind of box, whatever is in it?"""
        return self.info.get("kind") == "box"

    @property
    def ready(self):
        """Is it known how big this is in the game? Until then it must match nothing."""
        return self.info.get("size") != "unknown"

    @property
    def borrowed(self):
        return self.info.get("size") == "borrowed"

    def area(self):
        """How many pixels of it count. Unlike its width, turning it does not change that."""
        return self.img.shape[0] * self.img.shape[1] if self.mask is None else np.count_nonzero(self.mask)

    def scaled(self, width, height, change=1):
        if "screen" not in self.info:
            return self.img
        w, h = self.info["screen"]
        scale = min(width / w, height / h) * change
        if abs(scale - 1) < 0.005:
            return self.img
        how = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
        return cv2.resize(self.img, None, fx=scale, fy=scale, interpolation=how)


    def mask_like(self, small):
        """The mask in the size of small, or None if the whole box counts."""
        return self.mask if self.mask is None else fit(self.mask, small)


def split(img):
    """The colours of an image, and a mask with 255 where it is not see-through (None: all of it)."""
    if img.shape[2] < 4:
        return img, None
    mask = np.where(img[:, :, 3] > 127, 255, 0).astype(np.uint8)
    return img[:, :, :3].copy(), None if mask.all() else mask


def fit(mask, img):
    return cv2.resize(mask, img.shape[1::-1], interpolation=cv2.INTER_NEAREST)


def match(img, small, mask=None):
    """How alike every place in img is, -1 to 1. Only looks at the mask, if there is one."""
    if mask is not None:
        return shapes.Searched(img).match(small, mask)
    return np.nan_to_num(cv2.matchTemplate(img, small, cv2.TM_CCOEFF_NORMED), nan=-1, posinf=-1, neginf=-1)


def colour_off(piece, small, mask=None):
    """How far the colours are off, 0 to 255."""
    off = np.abs(piece.astype(int) - small)
    return (off if mask is None else off[mask > 0]).mean()


def game_scale(img):
    """About how big the game draws things here. 1 is a phone screen of 1440x3120.

    On a wide screen it goes by the height, as the game has to fit in there.
    """
    height, width = img.shape[:2]
    return height / 3120 if width > height else width / 1440


def too_plain(img, mask=None):
    pixels = img.reshape(-1, 3) if mask is None else img[mask > 0]
    return len(pixels) == 0 or float(pixels.std(axis=0).max()) < 5


def load(pattern):
    """All templates matching a name such as freebies/1_open or freebies/1_open*."""
    group = pattern.split("/")[0]
    files = sorted((TEMPLATES / group).glob("*.png"))
    return [Template(f) for f in files if fnmatch(f"{group}/{f.stem}", pattern)]


def find(img, template, threshold=None, colour=None, quick=False, within=None):
    """All places where the template is, best first. quick is a few pixels less exact.

    within: (left, top, right, bottom) in pixels, to find only what has its middle in there.
    """
    if not template.ready:
        return []
    if template.box:
        return _find_boxes(img, template, threshold, colour)
    tries = [_find(img, template, threshold, colour, quick, change, within)
             for change in (AROUND if template.borrowed else (1,))]
    return max(tries, key=lambda hits: hits[0].score if hits else -1)


def _find(img, template, threshold, colour, quick, change, within):
    height, width = img.shape[:2]
    small = template.scaled(width, height, change)
    h, w = small.shape[:2]
    left, top, right, bottom = template.info.get("area", (0, 0, 1, 1))
    x0, y0 = int(left * width), int(top * height)
    x1, y1 = int(np.ceil(right * width)), int(np.ceil(bottom * height))
    if within:
        x0, y0 = max(x0, within[0] - w), max(y0, within[1] - h)
        x1, y1 = min(x1, within[2] + w), min(y1, within[3] + h)
    part = img[y0:max(y0, y1), x0:max(x0, x1)]
    if part.shape[0] < h or part.shape[1] < w:
        return []
    shrink = min(1, 40 / max(h, w)) if quick else 1
    if shrink < 1:
        part = cv2.resize(part, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
        small = cv2.resize(small, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
        h, w = small.shape[:2]
    mask = template.mask_like(small)
    if mask is not None and not mask.any():
        return []
    if threshold is None:
        threshold = template.info.get("threshold", 0.9)
    if colour is None:
        colour = template.info.get("colour", 30)

    result = match(part, small, mask)
    hits = []
    for _ in range(MAX_HITS):
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < threshold:
            break
        # Shape matching ignores brightness, so compare the colours as well.
        # This rejects greyed out buttons and same icon, other colour.
        off = colour_off(part[y:y + h, x:x + w], small, mask)
        if colour is False or off <= colour:
            hits.append(Hit(template.name, x0 + int((x + w // 2) / shrink),
                            y0 + int((y + h // 2) / shrink),
                            int(w / shrink), int(h / shrink), score))
        result[max(0, y - h // 2):y + h // 2 + 1, max(0, x - w // 2):x + w // 2 + 1] = -1
    return hits


def _find_boxes(img, template, threshold, colour):
    height, width = img.shape[:2]
    tall, wide = template.scaled(width, height).shape[:2]
    left, top, right, bottom = template.info.get("area", (0, 0, 1, 1))
    if threshold is None:
        threshold = template.info.get("threshold", 0.9)
    if colour is None:
        colour = template.info.get("colour", 30)

    def fits(box):
        x, y, w, h = box
        return (panels.WIDER[0] <= w / wide <= panels.WIDER[1]
                and panels.TALLER[0] <= h / tall <= panels.TALLER[1]
                and left <= (x + w / 2) / width <= right and top <= (y + h / 2) / height <= bottom)

    usual = np.median(template.img.reshape(-1, 3), axis=0)
    return [Hit(template.name, x + w // 2, y + h // 2, w, h, panel.score, panel.empty)
            for panel in panels.find(img, game_scale(img), fits) for x, y, w, h in [panel.box]
            if panel.score >= threshold
            and (colour is False or np.abs(usual - panel.colour).mean() <= colour)]


def best_score(img, template):
    """How well it matches anywhere allowed, for the check command."""
    hits = find(img, template, threshold=-0.99, colour=False)
    return hits[0] if hits else None


def load_all(log):
    for path in sorted(TEMPLATES.glob("*/*.png")):
        try:
            yield Template(path)
        except ConfigError as error:
            log(str(error))
