"""Works out what the user points at: one click on a screenshot, and the box around the thing.

There is no single right answer. A click on the picture in a button can mean the picture or the
whole button. So it gives several boxes from small to big, and says which one is most likely.
"""
import cv2
import numpy as np

from .vision import game_scale

SIZE = 1 / 2           # screenshots are shrunk to this part of a phone's, so all give the same
SMALLEST = 14          # sides of a box in those pixels
WIDEST, TALLEST = 0.9, 0.25  # parts of the screen. Bigger is background
USUAL = (32, 130)      # most buttons and icons are about this big
MISSED = 28            # pixels that a click may be off, on a phone screen
VOTES = 0.25           # how much it counts when several ways of looking find the same box


def _masks(img, x, y):
    """Different ways to split the screen in things and background."""
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(int)
    light = lab[:, :, 0]
    for limit in (28, 45, 62):          # inside a dark outline, or dark itself
        yield light > limit
        yield light <= limit
    spot = lab[max(0, y - 1):y + 2, max(0, x - 1):x + 2].reshape(-1, 3)
    here = np.median(spot, axis=0)
    for limit in (12, 24, 40):          # the same colour as where the click was
        yield np.abs(lab - here).max(axis=2) < limit
    half = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    half = cv2.cvtColor(half, cv2.COLOR_BGR2LAB)
    for around in (31, 57, 95):         # different from what is around it
        usual = cv2.resize(cv2.medianBlur(half, around), img.shape[1::-1]).astype(int)
        off = np.abs(lab - usual).max(axis=2)
        for limit in (18, 28, 45):
            yield off > limit


def _around(mask, x, y):
    """The parts of a mask that have the click inside, as (box, filled shape)."""
    tall, wide = mask.shape
    mask = mask.astype(np.uint8)
    for tidy in (1, 5):
        closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((tidy, tidy), np.uint8))
        _, labels, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=4)
        a, b, w, h, area = stats.T
        inside = ((a <= x) & (x < a + w) & (b <= y) & (y < b + h) & (w >= SMALLEST)
                  & (h >= SMALLEST) & (w < WIDEST * wide) & (h < TALLEST * tall)
                  & (area > 0.1 * w * h))
        for n in np.flatnonzero(inside):
            if n:
                left, top, w, h = (int(v) for v in stats[n][:4])
                yield (left, top, w, h), labels[top:top + h, left:left + w] == n


def overlap(one, two):
    """1 for the same box, 0 for boxes that do not touch."""
    w = min(one[0] + one[2], two[0] + two[2]) - max(one[0], two[0])
    h = min(one[1] + one[3], two[1] + two[3]) - max(one[1], two[1])
    both = max(0, w) * max(0, h)
    return both / (one[2] * one[3] + two[2] * two[3] - both)


def _clear(edges, box, shape):
    """How sharply the shape ends, 0 to 1."""
    padded = np.pad(shape.astype(np.uint8), 1)
    lines, _ = cv2.findContours(padded, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    line = max(lines, key=len)[:, 0] - 1
    x = np.clip(line[:, 0] + box[0], 0, edges.shape[1] - 1)
    y = np.clip(line[:, 1] + box[1], 0, edges.shape[0] - 1)
    return float((edges[y, x] > 25).mean())


def outline(img, box):
    """The shape of the thing in box, as a mask of that size: 255 where it is, 0 for background."""
    x, y, w, h = box
    pad = max(6, round(max(w, h) * 0.2))  # what is around the box shows what background looks like
    left, top = max(0, x - pad), max(0, y - pad)
    part = img[top:y + h + pad, left:x + w + pad]
    marks = np.full(part.shape[:2], cv2.GC_BGD, np.uint8)
    marks[y - top:y - top + h, x - left:x - left + w] = cv2.GC_PR_FGD
    whole = np.full((h, w), 255, np.uint8)
    if (marks == cv2.GC_PR_FGD).all():
        return whole
    shrink = min(1, 300 / max(part.shape[:2]))  # big things would take long
    if shrink < 1:
        part = cv2.resize(part, None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
        marks = cv2.resize(marks, part.shape[1::-1], interpolation=cv2.INTER_NEAREST)
    cv2.setRNGSeed(1)  # the same click gives the same shape
    try:
        cv2.grabCut(part.copy(), marks, None, np.zeros((1, 65)), np.zeros((1, 65)), 5,
                    cv2.GC_INIT_WITH_MASK)
    except cv2.error:  # everything has one colour
        return whole
    thing = np.isin(marks, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8) * 255
    if shrink < 1:
        thing = cv2.resize(thing, (min(img.shape[1], x + w + pad) - left,
                                   min(img.shape[0], y + h + pad) - top),
                           interpolation=cv2.INTER_NEAREST)
    thing = thing[y - top:y - top + h, x - left:x - left + w]
    lines, _ = cv2.findContours(thing, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not lines:
        return whole
    biggest = max(map(cv2.contourArea, lines))
    shape = np.zeros((h, w), np.uint8)  # without holes and crumbs
    cv2.drawContours(shape, [c for c in lines if cv2.contourArea(c) >= biggest * 0.1], -1, 255, -1)
    return shape if np.count_nonzero(shape) > 0.05 * w * h else whole


def _likely(box, votes, clear, x, y):
    left, top, w, h = box
    size = (w * h) ** 0.5
    low, high = USUAL
    fits = min(1, size / low, high / size)
    off = max(abs(x - left - w / 2) / w, abs(y - top - h / 2) / h)  # 0 middle, 0.5 at the edge
    shape = min(1, 3 * min(w, h) / max(w, h))
    return clear * fits * shape * (1 - 0.6 * off) * (1 + VOTES * np.log2(votes))


def boxes(img, x, y):
    """Returns ([box, ...] from small to big, index of the most likely one)."""
    near = MISSED * game_scale(img)
    for right, down in ((0, 0), (0, 1), (0, -1), (1, 0), (-1, 0)):
        # Nothing right there? Then the click was probably just next to something.
        a, b = x + right * near, y + down * near
        if 0 <= a < img.shape[1] and 0 <= b < img.shape[0]:
            found, best = _boxes_at(img, a, b)
            if found:
                return found, best
    return [], None


def _boxes_at(img, x, y):
    scale = SIZE / game_scale(img)
    small = cv2.resize(img, None, fx=scale, fy=scale,
                       interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_NEAREST)
    x = min(small.shape[1] - 1, int(x * scale))
    y = min(small.shape[0] - 1, int(y * scale))
    # What is far away does not matter, and leaving it out is faster.
    reach = round(TALLEST * small.shape[0])
    top = max(0, y - reach)
    small, y = small[top:y + reach], y - top
    grown = np.ones((3, 3), np.uint8)
    edges = (cv2.dilate(small, grown).astype(int) - cv2.erode(small, grown)).max(axis=2)
    groups = []  # boxes that are nearly the same: [box, votes, clearest]
    for mask in _masks(small, x, y):
        for box, shape in _around(mask, x, y):
            clear = _clear(edges, box, shape)
            same = next((g for g in groups if overlap(g[0], box) > 0.85), None)
            if not same:
                groups.append([box, 1, clear])
                continue
            same[1] += 1
            if clear > same[2]:
                same[0], same[2] = box, clear
    if not groups:
        return [], None
    groups.sort(key=lambda g: -_likely(*g, x, y))
    best = groups[0][0]
    kept = sorted((g[0] for g in groups[:7]), key=lambda b: b[2] * b[3])
    full = [tuple(round(v / scale) for v in (a, b + top, w, h)) for a, b, w, h in kept]
    return full, kept.index(best)
