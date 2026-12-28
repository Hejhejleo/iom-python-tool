"""Image matching, with the checks that keep look-alikes from being tapped.

An image is templates/<group>/<name>.png. Next to it may sit <name>.json:
  screen     [width, height] of the screen it was captured on, used for scaling
  area       [left, top, right, bottom] as 0..1, the only place it may be found
  threshold  how alike the shape must be, 0..1 (default 0.9)
  colour     how far the colours may be off, 0..255 (default 30, false = any)
  offset     [x, y] from the image to where to tap, in pixels of this image
"""
from dataclasses import dataclass
from fnmatch import fnmatch

import cv2
import numpy as np

from .config import ROOT, ConfigError, read_json

TEMPLATES = ROOT / "templates"
KEYS = {"screen", "area", "threshold", "colour", "offset", "blocks"}
MAX_HITS = 20


@dataclass
class Hit:
    name: str
    x: int
    y: int
    w: int
    h: int
    score: float

    def near(self, other):
        return (abs(self.x - other.x) <= max(self.w, other.w) // 2
                and abs(self.y - other.y) <= max(self.h, other.h) // 2)


class Template:
    def __init__(self, path, img=None, info=None):
        """Reads the files, or takes img and info for a picture that is not saved yet."""
        self.name = f"{path.parent.name}/{path.stem}"
        if img is not None:
            self.img, self.info = img, info
            return
        # imdecode, because imread cannot open paths with special letters on Windows
        self.img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
        if self.img is None:
            raise ConfigError(f"{self.name}.png is not a readable image")
        if too_plain(self.img):
            raise ConfigError(f"{self.name}.png is one flat colour, so it would match anywhere")
        info = path.with_suffix(".json")
        self.info = read_json(info) if info.exists() else {}
        unknown = set(self.info) - KEYS
        if unknown:
            raise ConfigError(f"{self.name}.json: unknown {', '.join(sorted(unknown))}")

    def scaled(self, width, height):
        if "screen" not in self.info:
            return self.img
        w, h = self.info["screen"]
        scale = min(width / w, height / h)
        if abs(scale - 1) < 0.005:
            return self.img
        how = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
        return cv2.resize(self.img, None, fx=scale, fy=scale, interpolation=how)


def game_scale(img):
    """About how big the game draws things here. 1 is a phone screen of 1440x3120.

    On a wide screen it goes by the height, as the game has to fit in there.
    """
    height, width = img.shape[:2]
    return height / 3120 if width > height else width / 1440


def too_plain(img):
    return float(img.reshape(-1, 3).std(axis=0).max()) < 5


def load(pattern):
    """All templates matching a name such as freebies/1_open or freebies/1_open*."""
    group = pattern.split("/")[0]
    files = sorted((TEMPLATES / group).glob("*.png"))
    return [Template(f) for f in files if fnmatch(f"{group}/{f.stem}", pattern)]


def find(img, template, threshold=None, colour=None, quick=False):
    """All places where the template is, best first. quick is a few pixels less exact."""
    height, width = img.shape[:2]
    small = template.scaled(width, height)
    h, w = small.shape[:2]
    left, top, right, bottom = template.info.get("area", (0, 0, 1, 1))
    x0, y0 = int(left * width), int(top * height)
    part = img[y0:int(np.ceil(bottom * height)), x0:int(np.ceil(right * width))]
    if part.shape[0] < h or part.shape[1] < w:
        return []
    shrink = min(1, 40 / max(h, w)) if quick else 1
    if shrink < 1:
        part = cv2.resize(part, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
        small = cv2.resize(small, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
        h, w = small.shape[:2]
    if threshold is None:
        threshold = template.info.get("threshold", 0.9)
    if colour is None:
        colour = template.info.get("colour", 30)

    result = np.nan_to_num(cv2.matchTemplate(part, small, cv2.TM_CCOEFF_NORMED),
                           nan=-1, posinf=-1, neginf=-1)
    hits = []
    for _ in range(MAX_HITS):
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < threshold:
            break
        # Shape matching ignores brightness, so compare the colours as well.
        # This rejects greyed out buttons and same icon, other colour.
        off = np.abs(part[y:y + h, x:x + w].astype(int) - small).mean()
        if colour is False or off <= colour:
            hits.append(Hit(template.name, x0 + int((x + w // 2) / shrink),
                            y0 + int((y + h // 2) / shrink),
                            int(w / shrink), int(h / shrink), score))
        result[max(0, y - h // 2):y + h // 2 + 1, max(0, x - w // 2):x + w // 2 + 1] = -1
    return hits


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
