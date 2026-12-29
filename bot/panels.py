"""Finds the boxes the game draws, such as popups and notes, whatever is written in them.

Such a box has one plain colour behind its text, with straight sides. So this looks for plain parts
of the screen that reach along all four sides of a box. It does not matter which colour that is.
"""
from dataclasses import dataclass

import cv2
import numpy as np

SIZE = 1 / 4            # screenshots are shrunk to this part of a phone's
PLAIN = 4               # how much the colour may change from pixel to pixel
SMALLEST = (30, 12)     # width and height in those pixels
SIDE = 0.5              # least part of each side that must be plain. Something may stick out over it
WIDER, TALLER = (0.8, 1.25), (0.6, 1.7)  # more text makes it taller, but hardly wider


@dataclass
class Panel:
    box: tuple      # (x, y, w, h)
    score: float    # part of its sides that is plain, 0 to 1
    colour: tuple
    empty: tuple    # (x, y), the emptiest spot in it: far from text, pictures and buttons


def find(img, scale, fits=lambda box: True):
    """All boxes on the screen, clearest first. scale: how big the game draws things here."""
    shrink = min(1, SIZE / scale)
    small = cv2.resize(img, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
    wide = small.astype(np.int16)
    plain = np.zeros(small.shape[:2], np.uint8)
    plain[:-1, :-1] = ((np.abs(np.diff(wide, axis=1)).max(axis=2) <= PLAIN)[:-1]
                       & (np.abs(np.diff(wide, axis=0)).max(axis=2) <= PLAIN)[:, :-1])
    _, labels, stats, _ = cv2.connectedComponentsWithStats(plain, connectivity=4)
    found = []
    for number, (x, y, w, h, _) in enumerate(stats):
        # The last row and column of a plain part are always lost above.
        box = tuple(round(float(v) / shrink) for v in (x, y, w + 1, h + 1))
        if number == 0 or w < SMALLEST[0] or h < SMALLEST[1] or not fits(box):
            continue
        part = labels[y:y + h, x:x + w] == number
        corner = max(2, round(min(w, h) * 0.12))  # they are often round
        sides = [side.mean() for side in (part[1, corner:-corner], part[-2, corner:-corner],
                                          part[corner:-corner, 1], part[corner:-corner, -2])]
        if min(sides) < SIDE:
            continue
        room = cv2.distanceTransform(np.pad(part.astype(np.uint8), 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
        down, right = np.unravel_index(room.argmax(), room.shape)
        found.append(Panel(box, float(np.mean(sides)),
                           tuple(float(v) for v in np.median(small[y:y + h, x:x + w][part], axis=0)),
                           (round((x + right + 0.5) / shrink), round((y + down + 0.5) / shrink))))
    return sorted(found, key=lambda panel: -panel.score)


def at(img, scale, box):
    """The box that the user drew around, which is never exact. None if there is none."""
    def same(panel):
        (x, y, w, h), (a, b, c, d) = box, panel.box
        both = max(0, min(x + w, a + c) - max(x, a)) * max(0, min(y + h, b + d) - max(y, b))
        return both / (w * h + c * d - both)

    best = max(find(img, scale), key=same, default=None)
    return best if best and same(best) > 0.6 else None
