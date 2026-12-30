"""Everything that talks to the emulator or phone."""
import gzip
import re
import struct
import threading
import time
import zlib

import cv2
import numpy as np

from .config import ConfigError
from .connection import NO_TAPS, call, describe, find_adb, find_device
from .log import Detail


class Stopped(Exception):
    """Stop was pressed. Ends whatever is running, before the next tap."""


class Device:
    now = None   # what the bot does with it at this moment, for the window. See Macro._show
    link = None  # the device that was reached last, for the window: {"serial", "name"}

    def __init__(self, data, log=print):
        self.data, self.log = data, log
        self.game = data["game"]
        self.fast = True
        self.stop_event = threading.Event()
        self.adb = self.serial = None
        self.tap_display = self.shot_display = None  # None = the only display
        self.front, self.front_at = False, float("-inf")

    def _run(self, *args):
        try:
            return call(self.adb, "-s", self.serial, *args)
        except RuntimeError as error:
            if re.search(r"device .*(not found|offline)|no devices", str(error)):
                Device.link = None
            raise

    def connect(self):
        Device.link = None
        self.adb = find_adb(self.data["adb"])
        self.serial = find_device(self.adb, self.game, self.data["device"])
        self._find_display()
        Device.link = {"serial": self.serial, "name": describe(self.adb, self.serial)}
        self.log(f"connected to {Device.link['name']}")

    def _find_display(self):
        # Taps and screenshots use different numbers for the same display.
        info = self._run("shell", "dumpsys", "display").decode(errors="ignore")
        displays = dict(re.findall(r"displayId=(\d+), uniqueId='local:(\d+)'", info))
        wanted = str(self.data.get("display", "auto"))
        if wanted == "auto":
            if len(displays) < 2:
                return
            wanted = self._game_display()
            if wanted is None:
                raise RuntimeError("open the game first, so its display can be found")
        if wanted not in displays:
            raise ConfigError(f'display {wanted} not found. Choices: {", ".join(displays) or "auto"}')
        self.tap_display, self.shot_display = wanted, displays[wanted]

    def _activities(self):
        return self._run("shell", "dumpsys", "activity", "activities").decode(errors="ignore")

    def _game_display(self):
        display = None
        for line in self._activities().splitlines():
            match = re.match(r"\s*Display #(\d+)", line)
            if match:
                display = match.group(1)
            elif "ResumedActivity" in line and f"{self.game}/" in line and display:
                return display
        return None

    def game_in_front(self):
        """Is the game the open app? Asked at most every 2 seconds."""
        if time.monotonic() - self.front_at > 2:
            self.front = any("ResumedActivity" in line and f"{self.game}/" in line
                             for line in self._activities().splitlines())
            self.front_at = time.monotonic()
        return self.front

    def check_stop(self):
        if self.stop_event.is_set():
            raise Stopped

    def wait(self, seconds):
        """Sleep, but wake up at once when Stop is pressed."""
        if self.stop_event.wait(seconds):
            raise Stopped

    def screen(self):
        self.check_stop()
        if self.fast:
            try:
                return self._fast_screen()
            except (RuntimeError, OSError, EOFError, ValueError, zlib.error, struct.error):
                self.fast = False
                self.log(Detail("fast screenshots do not work here, using the slower kind"))
        display = ["-d", self.shot_display] if self.shot_display else []
        data = self._run("exec-out", "screencap", *display, "-p")
        start = data.find(b"\x89PNG")  # skip any warning text in front
        img = None
        if start >= 0:
            img = cv2.imdecode(np.frombuffer(data[start:], np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("could not read the screen")
        return img

    def _fast_screen(self):
        """Raw pixels, lightly packed. Making a PNG takes the phone much longer."""
        display = f"-d {self.shot_display} " if self.shot_display else ""
        data = self._run("exec-out", f"screencap {display}2>/dev/null | gzip -1")
        data = gzip.decompress(data[max(0, data.find(b"\x1f\x8b\x08")):])
        width, height, kind = struct.unpack("<III", data[:12])
        extra = len(data) - width * height * 4  # the header is 12 or 16 bytes
        if kind not in (1, 2) or extra not in (12, 16):
            raise ValueError("unknown screenshot format")
        pixels = np.frombuffer(data, np.uint8, offset=extra).reshape(height, width, 4)
        return cv2.cvtColor(pixels, cv2.COLOR_RGBA2BGR)

    def tap(self, x, y):
        # A swipe that stays put is an 80 ms press. The game misses instant taps.
        self._input(f"tap {x},{y}", x, y, x, y, 80)

    def swipe(self, x1, y1, x2, y2, ms=400, hold=0):
        """hold: seconds the finger stays down at the end. Lists in the game go faster the longer it does."""
        held = f", held for {hold:g} s" if hold else ""
        self._input(f"swipe {x1},{y1} to {x2},{y2}{held}", x1, y1, x2, y2, ms, *([hold] if hold else []))

    def _input(self, text, *numbers):
        self.check_stop()
        self.log(Detail(text))
        display = ["-d", self.tap_display] if self.tap_display else []
        if len(numbers) == 6:
            if self._hold(display, *numbers):
                return
            *numbers, hold = numbers  # an old Android cannot hold still, but it can be slow
            numbers[4] += int(hold * 1000)
        self._run("shell", "input", *display, "swipe", *map(str, numbers))

    def _hold(self, display, x1, y1, x2, y2, ms, hold):
        """Swipes and stays there. False if this Android cannot do that."""
        touch = " ".join(["input", *map(str, display), "motionevent"])
        path = [(x1 + (x2 - x1) * n // 4, y1 + (y2 - y1) * n // 4) for n in range(1, 5)]
        # All in one command, so that the finger always comes up, also if the connection is lost halfway.
        script = "; ".join([f"{touch} DOWN {x1} {y1}", *(f"{touch} MOVE {x} {y}" for x, y in path),
                            f"sleep {hold:g}", f"{touch} UP {x2} {y2}"])
        try:
            said = self._run("shell", f"({script}) 2>&1") or b""
            if b"INJECT_EVENTS" in said:
                raise RuntimeError(NO_TAPS)
        except RuntimeError as error:
            said = str(error).encode()
            if b"motionevent" not in said and b"sage: input" not in said:
                raise
        return b"nknown command" not in said and b"sage: input" not in said
