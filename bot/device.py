"""Everything that talks to the emulator."""
import re
import subprocess

import cv2
import numpy as np

# The display the game is on, as screencap names it (mumuscreen001).
GAME_DISPLAY = "4619827767814508545"


class Device:
    def __init__(self, adb, serial, log=print):
        self.adb, self.serial, self.log = adb, serial, log
        self.dry_run = True
        self.input_display = None

    def _run(self, *args):
        return subprocess.run([self.adb, *args], capture_output=True,
                              check=True, timeout=15).stdout

    def connect(self):
        self._run("connect", self.serial)
        # Taps use a different display number than screenshots. Look it up.
        info = self._run("-s", self.serial, "shell", "dumpsys", "display").decode(errors="ignore")
        match = re.search(r"displayId=(\d+), uniqueId='local:" + GAME_DISPLAY + "'", info)
        if not match:
            raise RuntimeError("game display not found, is the game open?")
        self.input_display = match.group(1)
        self.log(f"game is on display {self.input_display}")

    def screen(self):
        data = self._run("-s", self.serial, "exec-out", "screencap",
                         "-d", GAME_DISPLAY, "-p")
        start = data.find(b"\x89PNG")  # skip MuMu's warning text
        img = None
        if start >= 0:
            img = cv2.imdecode(np.frombuffer(data[start:], np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("could not read the screen")
        return img

    def tap(self, x, y):
        self.log(f"{'would tap' if self.dry_run else 'tap'} {x},{y}")
        if not self.dry_run:
            # A swipe that stays put is an 80 ms press. The game misses instant taps.
            self._run("-s", self.serial, "shell", "input", "-d", self.input_display,
                      "swipe", str(x), str(y), str(x), str(y), "80")
