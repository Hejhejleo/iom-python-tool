import cv2
import numpy as np

from .base import Feature, detector


def detect(img, top, bottom):
    """Centres of the blue balls, top one first."""
    hsv = cv2.cvtColor(img[top:bottom], cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (103, 150, 120), (115, 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    count, _, stats, centres = cv2.connectedComponentsWithStats(mask)
    found = []
    for i in range(1, count):
        w, h, area = stats[i, 2], stats[i, 3], stats[i, 4]
        if 30 <= w <= 55 and 30 <= h <= 55 and area > 700:
            found.append((int(centres[i][0]), int(centres[i][1]) + top))
    return sorted(found, key=lambda ball: ball[1])


@detector
def snow_field(img):
    """True only if the middle of the screen is mostly blue snow."""
    h, w = img.shape[:2]
    middle = img[int(h * 0.25):int(h * 0.8), int(w * 0.2):int(w * 0.8)]
    hsv = cv2.cvtColor(middle, cv2.COLOR_BGR2HSV)
    return (cv2.inRange(hsv, (95, 30, 170), (120, 110, 255)) > 0).mean() > 0.5


class Baubles(Feature):
    """Taps blue baubles in the blue version of the Christmas event, by colour."""
    name = "baubles"
    parent = "event"
    interval = 0.5  # seconds between taps

    def tick(self):
        img = self.device.screen()
        # Never tap on shop or menu screens: gem icons are blue too.
        if not snow_field(img):
            return
        # Only the play field, so the ball icons in the menus are left alone.
        height = img.shape[0]
        balls = detect(img, int(height * 0.23), int(height * 0.82))
        # One tap per round, so snowflakes get a turn in between.
        # The same ball is tapped again until it is gone.
        if balls:
            self.device.tap(*balls[0])
