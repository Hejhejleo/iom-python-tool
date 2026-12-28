"""Finds a picture from a file, such as from a wiki, in a screenshot when nobody knows its size there.

The game draws its icons bigger than the files are, and how much depends on the device. So this tries
every size: first roughly on a shrunk screenshot, then exactly around the best places. What it finds is
a suggestion for the user, who says if it is right. Then the real pixels are saved as the picture.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import cv2
import numpy as np

from . import vision

SMALLEST, BIGGEST = 0.026, 0.35  # sizes to try, as part of the short side of the screen
ROUGH = 18        # pixels an icon has in the first, rough look
LIKELY = 0.75     # less alike than this is not worth showing
SURE = 0.88       # from here on it is very likely right
TOGETHER = 4      # pictures looked for side by side
SECONDS = 40      # start no more after this long, the user is waiting


@dataclass
class Found:
    score: float
    box: tuple  # x, y, w, h
    mask: np.ndarray = None  # as big as the box

    @property
    def sure(self):
        return self.score >= SURE


def resized(icon, w, h, how=cv2.INTER_LINEAR):
    return cv2.resize(icon, (w, h), interpolation=how if w > icon.shape[1] else cv2.INTER_AREA)


def _rough(img, icon, mask, smaller):
    """The most promising (score, size, x, y), where size is that of the long side."""
    short, places = min(img.shape[:2]), []
    height, width = icon.shape[:2]
    size = short * SMALLEST
    while size <= short * BIGGEST:
        shrink = min(1, ROUGH / size)
        if shrink not in smaller:  # the same for every picture
            smaller[shrink] = cv2.resize(img, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
        factor = size * shrink / max(height, width)
        small = resized(icon, max(3, round(width * factor)), max(3, round(height * factor)))
        shape = None if mask is None else vision.fit(mask, small)
        result = vision.match(smaller[shrink], small, shape)
        for _ in range(2):
            _, score, _, (x, y) = cv2.minMaxLoc(result)
            places.append((score, size, x / shrink, y / shrink))
            result[max(0, y - 8):y + 9, max(0, x - 8):x + 9] = -1
        size *= 1.05
    return sorted(places, reverse=True)[:6]


def find(img, icon, mask=None, smaller=None):
    """Where icon is in img, at any size. None if nothing looks like it."""
    height, width = icon.shape[:2]
    best = None
    for _, size, x, y in _rough(img, icon, mask, {} if smaller is None else smaller):
        around = int(6 + size * 0.12)
        left, top = max(0, int(x) - around), max(0, int(y) - around)
        for change in np.arange(0.94, 1.065, 0.01):
            factor = size * change / max(height, width)
            w, h = max(1, round(width * factor)), max(1, round(height * factor))
            part = img[top:int(y) + h + around, left:int(x) + w + around]
            if part.shape[0] < h or part.shape[1] < w:
                continue
            for how in (cv2.INTER_NEAREST, cv2.INTER_LINEAR):  # games do either
                small = resized(icon, w, h, how)
                shape = None if mask is None else vision.fit(mask, small)
                _, score, _, (px, py) = cv2.minMaxLoc(vision.match(part, small, shape))
                if score < LIKELY or best and score <= best.score:
                    continue
                if vision.colour_off(part[py:py + h, px:px + w], small, shape) <= 30:
                    best = Found(float(score), (left + px, top + py, w, h), shape)
    return best


def find_all(img, templates):
    """{name: Found or None}. Names that are missing were not tried, as it took too long."""
    until, smaller = time.monotonic() + SECONDS, {}

    def look(template):
        if time.monotonic() < until:
            return template.name, find(img, template.img, template.mask, smaller)
        return None
    with ThreadPoolExecutor(TOGETHER) as pool:
        return dict(answer for answer in pool.map(look, templates) if answer)
