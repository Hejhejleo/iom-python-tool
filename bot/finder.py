"""Finds icons in a recording by itself, so nobody has to draw a box around each one.

Icons stand out from what is around them. Whatever does so and stays in one place for a few
screenshots is probably one, and whatever keeps coming down at a steady speed is falling.
The user picks from what it finds. It does not know what anything is.
"""
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import vision
from .collect import FALL_SPEED, Spinning, screen_scale

SIZE = 1 / 3                # screenshots are shrunk to this part of a phone's, for speed
SMALLEST, BIGGEST = 21, 100  # sides of an icon in those pixels
LOOKS = ((75, 28), (75, 45), (41, 34))  # size of the surroundings, how much it must differ
APART = 0.5                 # seconds between screenshots when looking for falling things
SAME_COLOUR = 22            # how far the colours may be off. A gold version is something else
STAYS = 3                   # screenshots in a row that something has to stay, or fall


@dataclass
class Thing:
    box: tuple              # x, y, w, h in real screen pixels
    look: np.ndarray        # small picture of it, for comparing
    shot: int
    seen: int = 1           # screenshots in a row
    trouble: float = 0      # how badly it can be seen there


@dataclass
class Icon:
    kind: str               # "still" or "falling"
    shot: int               # the screenshot it is best cut from
    box: tuple
    look: np.ndarray
    count: int = 1          # in how many places, or how many fell
    known: str = None       # the picture you already have of it
    places: set = field(default_factory=set)


def _scale(img):
    return SIZE / vision.game_scale(img)


def _shrunk(img):
    scale = _scale(img)
    small = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2LAB)


def _pieces(difference, least, tidy=3):
    """Icon-sized boxes of what differs, leaving out what the edge cuts off."""
    mask = cv2.morphologyEx((difference > least).astype(np.uint8), cv2.MORPH_CLOSE,
                            np.ones((tidy, tidy), np.uint8))
    tall, wide = mask.shape
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    for x, y, w, h, area in stats[1:]:
        if (SMALLEST <= w <= BIGGEST and SMALLEST <= h <= BIGGEST and 0.45 < w / h < 2.2
                and area > 0.35 * w * h and x and y and x + w < wide and y + h < tall):
            yield int(x), int(y), int(w), int(h)


def _full_size(box, img):
    return tuple(round(v / _scale(img)) for v in box)


def standing_out(img):
    """Boxes (x, y, w, h) of everything icon-sized that differs from its surroundings."""
    colours = _shrunk(img)
    # Text and shadows have no colour. In LAB, grey is 128 for both colour channels.
    strong = np.abs(colours[:, :, 1:].astype(int) - 128).max(axis=2) > 14
    dark = colours[:, :, 0] < 45
    half = cv2.resize(colours, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    usual = {around: cv2.resize(cv2.medianBlur(half, around // 4 * 2 + 1), colours.shape[1::-1],
                                interpolation=cv2.INTER_LINEAR) for around, _ in LOOKS}
    found = set()
    for around, least in LOOKS:
        off = np.abs(colours.astype(int) - usual[around]).max(axis=2)
        # Icons are drawn with a dark outline. Flowers, paths and clouds are not.
        found.update((x, y, w, h) for x, y, w, h in _pieces(off, least)
                     if strong[y:y + h, x:x + w].mean() > 0.12
                     and dark[y:y + h, x:x + w].mean() > 0.04)
    # Buttons: solid colour inside a dark outline. They can be too big to stand out as above.
    solid = strong & (colours[:, :, 0] > 45)
    found.update((x, y, w, h) for x, y, w, h in _pieces(solid, 0, tidy=1)
                 if solid[y:y + h, x:x + w].mean() > 0.6)
    # The same thing at another strictness: keep the biggest version.
    kept = []
    for box in sorted(found, key=lambda b: -b[2] * b[3]):
        if not any(_shared(box, other) > 0.6 for other in kept):
            kept.append(box)
    return [_full_size(box, img) for box in kept]


def _shared(small, big):
    """How much of the small box lies in the big one."""
    w = min(small[0] + small[2], big[0] + big[2]) - max(small[0], big[0])
    h = min(small[1] + small[3], big[1] + big[3]) - max(small[1], big[1])
    return max(0, w) * max(0, h) / (small[2] * small[3])


def _look(img, box):
    x, y, w, h = box
    return cv2.resize(img[y:y + h, x:x + w], (28, 28), interpolation=cv2.INTER_AREA)


def alike(one, two):
    """Do two looks show the same thing? They may be shifted a little."""
    result = cv2.matchTemplate(one, two[3:-3, 3:-3], cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    if score < 0.75:
        return False
    off = np.abs(one[y:y + 22, x:x + 22].astype(int) - two[3:-3, 3:-3]).mean()
    return off < 30


def _same_size(a, b):
    return all(0.7 < a[i] / b[i] < 1.43 for i in (2, 3))


def _middle(box):
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def staying(shots):
    """Things that stay in one place for a few screenshots."""
    needed = min(STAYS, len(shots))
    before = []
    for index in range(len(shots)):
        img, current = shots[index], []
        near = 14 * vision.game_scale(img)
        for box in standing_out(img):
            x, y = _middle(box)
            thing = Thing(box, _look(img, box), index)
            for old in before:
                a, b = _middle(old.box)
                if (abs(x - a) < near and abs(y - b) < near and _same_size(box, old.box)
                        and alike(thing.look, old.look)):
                    thing = Thing(old.box, old.look, old.shot, old.seen + 1)
                    break
            current.append(thing)
        yield from (t for t in before if t.seen >= needed)
        before = current
    yield from (t for t in before if t.seen >= needed)


def falling(shots, times):
    """Things that keep coming down at a steady speed. May spin."""
    # Far enough apart that it does not overlap itself, or it would look like background.
    picked = []
    for index, now in enumerate(times):
        if not picked or now - times[picked[-1]] >= APART:
            picked.append(index)
    if len(picked) < STAYS:
        return
    times = [times[i] for i in picked]
    small = [_shrunk(shots[i]) for i in picked]
    slow, fast = (v * screen_scale(shots[0]) * _scale(shots[0]) for v in FALL_SPEED)
    before = []  # (box, how long it has been falling, speed, the boxes so far)
    for index, colours in enumerate(small):
        # What was here neither before nor after has moved.
        first = min(max(index - 1, 0), len(small) - 3)
        one, two, three = small[first:first + 3]
        usual = np.maximum(np.minimum(one, two), np.minimum(np.maximum(one, two), three))  # median
        off = np.abs(colours.astype(int) - usual).max(axis=2)
        current = []
        for box in _pieces(off, 22, tidy=7):
            x, y = _middle(box)
            path, speed = [(picked[index], box)], 0
            for old_box, old_path, old_speed in before:
                a, b = _middle(old_box)
                now = (y - b) / max(times[index] - times[index - 1], 0.001)
                if (slow < now < fast and abs(x - a) < 0.6 * (y - b) and _same_size(box, old_box)
                        and (not old_speed or 0.6 < now / old_speed < 1.6)
                        and len(old_path) >= len(path)):
                    path, speed = old_path + [(picked[index], box)], now
            current.append((box, path, speed))
        going_on = {id(p) for _, path, _ in current for p in path[:-1]}
        for _, path, _ in before:
            if len(path) >= STAYS and id(path[-1]) not in going_on:
                yield _best(shots, path)
        before = current
    for _, path, _ in before:
        if len(path) >= STAYS:
            yield _best(shots, path)


def _best(shots, path):
    """The moment a falling thing is seen best: square, so not half hidden, on a calm spot."""
    def trouble(moment):
        index, box = moment
        x, y, w, h = _full_size(box, shots[index])
        pad = w // 5
        around = shots[index][max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
        edge = np.concatenate([around[:pad].reshape(-1, 3), around[-pad:].reshape(-1, 3),
                               around[:, :pad].reshape(-1, 3), around[:, -pad:].reshape(-1, 3)])
        return abs(w / h - 1) + edge.std(axis=0).max() / 60

    least, (index, box) = min(((trouble(m), m) for m in path), key=lambda t: t[0])
    img = shots[index]
    box = _full_size(box, img)
    return Thing(box, _look(img, box), index, len(path), least)


def _same_colours(one, two):
    """Like alike(), for things that spin."""
    counts = [cv2.calcHist([cv2.cvtColor(look[4:-4, 4:-4], cv2.COLOR_BGR2HSV)], [0, 1], None,
                           [12, 4], [0, 180, 0, 256]) for look in (one, two)]
    return cv2.compareHist(*counts, cv2.HISTCMP_CORREL) > 0.6


def _heart(img, box, grow=0.0):
    """The middle of a box, without what is behind the thing. grow makes it bigger instead."""
    x, y, w, h = box
    cut_x, cut_y = (round(-v * grow) if grow else round(v * 0.22) for v in (w, h))
    return img[max(0, y + cut_y):y + h - cut_y, max(0, x + cut_x):x + w - cut_x]


def _shows(big, small, colour):
    """How well a small image is somewhere in a big one, 0 if the colours are off."""
    if any(a < b for a, b in zip(big.shape[:2], small.shape[:2])):
        return 0
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(big, small, cv2.TM_CCOEFF_NORMED))
    tall, wide = small.shape[:2]
    off = np.abs(big[y:y + tall, x:x + wide].astype(int) - small).mean()
    return score if off <= colour else 0


def _merged(icons, shots):
    """Takes together what is the same thing in front of something else. Tightest box wins."""
    kept = []
    for icon in sorted(icons, key=lambda i: i.box[2] * i.box[3]):
        img = shots[icon.shot]
        area = _heart(img, icon.box, grow=0.1)
        same = next((k for k, heart in kept if k.kind == icon.kind == "still"
                     and _shows(area, heart, SAME_COLOUR) > 0.75), None)
        if same:
            same.places |= icon.places
            same.count = len(same.places)
        else:
            kept.append((icon, _heart(img, icon.box)))
    return [icon for icon, _ in kept]


def find(shots, times, pictures):
    """All icons in the recording, the most interesting first.

    pictures: the templates the user has already.
    """
    icons = []
    for thing in sorted(falling(shots, times), key=lambda t: t.trouble):  # the clearest first
        same = next((i for i in icons if _same_colours(i.look, thing.look)), None)
        if same:
            same.count += 1
        else:
            icons.append(Icon("falling", thing.shot, thing.box, thing.look))
    for thing in staying(shots):
        side = max(1, round(28 * vision.game_scale(shots[thing.shot])))
        spot = (thing.box[0] // side, thing.box[1] // side)
        same = next((i for i in icons if i.kind == "still" and _same_size(i.box, thing.box)
                     and alike(i.look, thing.look)), None)
        if same:
            same.places.add(spot)
            same.count = len(same.places)
        else:
            icons.append(Icon("still", thing.shot, thing.box, thing.look, places={spot}))
    icons = _merged(icons, shots)
    spinning = [(t, Spinning([t])) for t in pictures
                if 0.7 < t.img.shape[0] / t.img.shape[1] < 1.4]
    for icon in icons:
        icon.known = _known(shots[icon.shot], icon, pictures, spinning)
    return sorted(icons, key=lambda i: (i.kind == "still", -i.count, i.box[1], i.box[0]))


def _known(img, icon, pictures, spinning):
    """The name of a picture that shows (part of) this icon."""
    x, y, w, h = icon.box
    pad = round(max(w, h) * 0.2)
    left, top = max(0, x - pad), max(0, y - pad)
    right, bottom = min(img.shape[1], x + w + pad), min(img.shape[0], y + h + pad)
    part = img[top:bottom, left:right]
    best = (0.8, None)
    for template in sorted(pictures, key=lambda t: not t.name.startswith("never/")):
        small = template.scaled(img.shape[1], img.shape[0])
        tall, wide = small.shape[:2]
        never = template.name.startswith("never/")
        if tall > part.shape[0] or wide > part.shape[1]:
            continue
        if tall * wide < 0.15 * w * h and not never:  # just a detail of it
            continue
        # Its edges may show another background, so look at the middle of the picture.
        score = _shows(part, small if never else _heart(small, (0, 0, wide, tall)), SAME_COLOUR)
        if score > best[0]:
            best = (score, template.name)
            if never:
                break  # a button with this on it is not to be tapped either
    if best[1] is None and icon.kind == "falling":
        for template, finder in spinning:
            look = cv2.resize(template.img, icon.look.shape[1::-1], interpolation=cv2.INTER_AREA)
            if (_same_colours(look, icon.look)
                    and finder.find(img, (left, top, right, bottom), 0.6)):
                return template.name
    return best[1]
