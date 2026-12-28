import time

import cv2
import numpy as np

from .base import Feature
from .baubles import snow_field


def detect(img, top, bottom):
    """Centres of big light-cyan blobs. Works however the flake is rotated."""
    hsv = cv2.cvtColor(img[top:bottom], cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (85, 60, 170), (102, 255, 255))
    mask = cv2.dilate(mask, np.ones((7, 7), np.uint8))
    count, _, stats, centres = cv2.connectedComponentsWithStats(mask)
    found = []
    for i in range(1, count):
        w, h, area = stats[i, 2], stats[i, 3], stats[i, 4]
        if 50 <= w <= 110 and 50 <= h <= 110 and area > 1800:
            found.append((int(centres[i][0]), int(centres[i][1]) + top))
    return found


class Snowflakes(Feature):
    """Taps falling snowflakes in the blue version of the Christmas event, by colour."""
    name = "snowflakes"
    parent = "event"

    def start(self):
        super().start()
        self.previous, self.seen_at = [], 0

    def tick(self):
        now = time.monotonic()
        img = self.device.screen()
        # Shops and menus have light blue things too.
        if not snow_field(img):
            self.previous = []
            return
        top, bottom = (int(p * img.shape[0])
                       for p in self.settings.get("play_area", [0.14, 0.82]))
        current = detect(img, top, bottom)
        passed = now - self.seen_at
        for x, y in current:
            # The same flake in the last frame: about the same x, a bit higher up.
            above = [b for a, b in self.previous if abs(x - a) < 30 and 3 < y - b < 300]
            if above and passed < 2:
                speed = (y - max(above)) / passed  # pixels per second
                aim = int(y + speed * self.settings.get("lead_time", 0.3))
                if aim < bottom:
                    self.log(f"snowflake falling {speed:.0f} px/s")
                    self.device.tap(x, aim)
        self.previous, self.seen_at = current, now
