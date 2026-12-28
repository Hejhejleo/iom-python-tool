"""Records screenshots in the background, while you play."""
import collections
import threading
import time

import cv2

from . import config
from .device import Device

MOST = 150  # pictures, a minute or more


class Shots:
    """A list of screenshots, kept packed because they are big."""

    def __init__(self, images=()):
        self.packed = []
        self.recent = collections.OrderedDict()  # the last few, unpacked
        for img in images:
            self.append(img)

    def append(self, img):
        self.packed.append(cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1])

    def __len__(self):
        return len(self.packed)

    def __getitem__(self, index):
        img = self.recent.pop(index, None)
        if img is None:
            img = cv2.imdecode(self.packed[index], cv2.IMREAD_COLOR)
            img.flags.writeable = False  # it is shared, so copy it before drawing on it
        self.recent[index] = img
        while len(self.recent) > 8:
            try:
                self.recent.popitem(last=False)
            except KeyError:  # another thread was first
                break
        return img


class Recorder:
    def __init__(self, log):
        self.shots, self.times, self.error = Shots(), [], None
        self.device = Device(config.load(), log)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    @property
    def running(self):
        return self.thread.is_alive()

    def stop(self):
        self.device.stop_event.set()

    def _run(self):
        try:
            self.device.connect()
            while len(self.shots) < MOST and not self.device.stop_event.is_set():
                now = time.monotonic()
                img = self.device.screen()
                self.shots.append(img)
                self.times.append(now)
                # Slower phones need no pause. Fast emulators would fill the memory.
                self.device.stop_event.wait(max(0, 0.3 - (time.monotonic() - now)))
        except Exception as error:
            self.error = error
