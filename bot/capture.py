"""Saves pieces of a screenshot as images, and shows what the bot sees."""
import re

import cv2
import numpy as np

from . import config, vision


def valid_name(name):
    return re.fullmatch(r"[\w-]+/[\w-]+", name) is not None


def cut(img, box, anywhere=False, mask=None):
    """Returns the piece of img in box (x, y, w, h), and what to remember about it.

    mask: as big as the box, 255 where the thing is. The rest becomes see-through.
    """
    x, y, w, h = box
    height, width = img.shape[:2]
    piece = img[y:y + h, x:x + w]
    if mask is not None:
        if mask.shape != piece.shape[:2]:
            raise config.ConfigError("The shape does not fit the box. Cut it out again")
        piece = np.dstack([piece, mask])
    if (min(piece.shape[:2]) < 8 or mask is not None and np.count_nonzero(mask) < 64
            or vision.too_plain(*vision.split(piece))):
        raise config.ConfigError("Too small or too plain to recognise. "
                                 "Pick something with more detail")
    info = {"screen": [width, height]}
    if not anywhere:
        # Allow it to sit a tenth of the screen away from here, no further.
        info["area"] = [round(max(0, x / width - 0.1), 3), round(max(0, y / height - 0.1), 3),
                        round(min(1, (x + w) / width + 0.1), 3),
                        round(min(1, (y + h) / height + 0.1), 3)]
    return piece, info


def save(img, box, name, anywhere=False, mask=None):
    """Save box of img as templates/<name>.png. Replacing one keeps its other settings."""
    piece, info = cut(img, box, anywhere, mask)
    path = vision.TEMPLATES / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    side = path.with_suffix(".json")
    old = config.read_json(side) if side.exists() else {}
    kept = {k: v for k, v in old.items() if k not in ("screen", "area", "size")}
    if "size" in old:
        kept.pop("offset", None)  # it was in pixels of the file
    if "offset" in kept and "screen" in old:
        scale = min(info["screen"][0] / old["screen"][0], info["screen"][1] / old["screen"][1])
        kept["offset"] = [round(v * scale) for v in kept["offset"]]
    cv2.imencode(".png", piece)[1].tofile(str(path))
    config.write_json(side, {**info, **kept})


def save_file(data, name):
    """Save an image file, such as one from a wiki. sizer.py has to find its size in the game first."""
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED) if data else None
    if img is None or img.ndim != 3 or img.dtype != np.uint8:
        raise config.ConfigError("This is not a picture the bot can read")
    if max(img.shape[:2]) > 600:
        raise config.ConfigError("Too big for an icon. Use a picture of one thing, not a whole screen")
    if img.shape[2] == 4:  # leave out the empty space around it
        x, y, w, h = cv2.boundingRect((img[:, :, 3] > 127).astype(np.uint8))
        img = img[y:y + h, x:x + w]
    if min(img.shape[:2]) < 8 or vision.too_plain(*vision.split(img)):
        raise config.ConfigError("Too small or too plain to recognise")
    path = vision.TEMPLATES / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imencode(".png", img)[1].tofile(str(path))
    config.write_json(path.with_suffix(".json"), {"size": "unknown"})


def look(img, log=print):
    """How well every picture matches this screen: (template, hits, best score or None)."""
    for template in vision.load_all(log):
        if not template.ready:
            continue
        hits = vision.find(img, template)
        best = hits[0] if hits else vision.best_score(img, template)
        yield template, hits, best and float(best.score)


def check(device, log=print):
    """Report how well every image matches the screen right now."""
    device.connect()
    img = device.screen()
    height, width = img.shape[:2]
    log(f"screen is {width}x{height}, game in front: {'yes' if device.game_in_front() else 'NO'}")
    marked = img.copy()
    for template, hits, best in look(img, log):
        if hits:
            log(f"{template.name}: FOUND {len(hits)}x, best {best:.2f}")
        else:
            log(f"{template.name}: no, too big for this screen" if best is None
                else f"{template.name}: no, best shape {best:.2f}")
        for hit in hits:
            corner = (hit.x - hit.w // 2, hit.y - hit.h // 2)
            cv2.rectangle(marked, corner, (corner[0] + hit.w, corner[1] + hit.h), (0, 0, 255), 2)
            cv2.putText(marked, template.name, (corner[0], corner[1] - 4), 0, 0.5, (0, 0, 255), 1)
    path = config.ROOT / "screen.png"
    cv2.imencode(".png", marked)[1].tofile(str(path))
    log(f"what it found is marked in {path}")
