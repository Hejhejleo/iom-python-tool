"""Image matching."""
import cv2
import numpy as np

from .config import ROOT


def load_templates(folder):
    files = sorted((ROOT / "templates" / folder).glob("*.png"))
    return [(f.stem, cv2.imread(str(f))) for f in files]


def find(img, template, threshold):
    """Centres of all matches, best first, without duplicates."""
    result = cv2.matchTemplate(img, template, cv2.TM_CCOEFF_NORMED)
    h, w = template.shape[:2]
    ys, xs = np.where(result >= threshold)
    hits = []
    for i in np.argsort(-result[ys, xs]):
        x, y = int(xs[i]) + w // 2, int(ys[i]) + h // 2
        if all(abs(x - a) > w // 2 or abs(y - b) > h // 2 for a, b in hits):
            hits.append((x, y))
    return hits
