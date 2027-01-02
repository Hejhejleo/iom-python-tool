"""A pretend game on a pretend phone, to try the whole bot without a device.

    python -m tests.pretend                  opens the window's address, prints every tap it gets
    python -m tests.pretend --devices none   no phone. Also: two, unauthorized
    python -m tests.pretend --popups         now and then a popup, each time with something else in it

It answers as adb does, so everything above bot.connection.call is the real code. Macros, pictures
and settings go to a temporary folder, never to your own.

While a recording runs, the game plays itself: main screen, shop, scrolling, claiming, back, and then
the event. That is enough to follow every guide.
"""
import argparse
import gzip
import re
import tempfile
import time
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from bot import config, connection, device, macros, server, studio, vision

WIDTH, HEIGHT = 720, 1560
TOP, BOTTOM = 200, 1400  # the part of the shop that scrolls
GAME = "com.checkbox.minershminer"
DEVICES = {"one": {"emulator-5554": "device"}, "none": {}, "unauthorized": {"PHONE": "unauthorized"},
           "two": {"emulator-5554": "device", "PHONE": "device"}, "no-adb": {"emulator-5554": "device"}}

# Where things are, as (left, top, width, height). In the shop: from the top of its list.
SHOP, EVENT, CLOSE = (580, 1440, 90, 80), (590, 900, 100, 110), (420, 1440, 80, 80)
TABLES, WAVES = (540, 110, 160, 50), (60, 1310, 170, 50)
PACK, CLAIM, PRICE = (40, 2070, 220, 44), (520, 2060, 150, 80), (520, 2360, 150, 80)
LIST_HEIGHT = 3000
NOTE, GEMS = (110, 560, 500), (380, 90, 110, 60)  # a popup: left, top, width. In it: a button that costs gems
ORES = [(100, 350 + 150 * n) for n in range(6)] + [(560, 350 + 150 * n) for n in range(6)]
TOUR = [("main", 0, 1.5), *[("shop", at, 0.7) for at in range(0, 1500, 300)], ("shop", 1500, 2),
        ("main", 0, 1.5), ("event", 0, 60)]  # screen, scrolled to, seconds


def drawing(seed, colour, size):
    """Made-up pixel art with a dark outline, like the icons of the game."""
    dots = np.random.default_rng(seed).integers(0, 3, (8, 8))
    img = np.full((8, 8, 3), colour, np.uint8)
    img[dots == 1], img[dots == 2] = 235, np.array(colour) // 2
    return cv2.copyMakeBorder(cv2.resize(img, (size - 8, size - 8), interpolation=cv2.INTER_NEAREST),
                              4, 4, 4, 4, cv2.BORDER_CONSTANT, value=(15, 15, 15))


def drawing_star(side):
    """A star with four points and the colours of a rainbow, see-through around it."""
    img = np.zeros((side, side, 4), np.uint8)
    hues = np.linspace(0, 150, side).astype(np.uint8)[:, None].repeat(side, 1)
    img[:, :, :3] = cv2.cvtColor(np.dstack([hues, np.full_like(hues, 220), np.full_like(hues, 240)]), cv2.COLOR_HSV2BGR)
    m, r, n = side // 2, side // 2 - 2, side // 8
    points = [(m, m - r), (m + n, m - n), (m + r, m), (m + n, m + n), (m, m + r), (m - n, m + n), (m - r, m), (m - n, m - n)]
    shape = np.zeros((side, side), np.uint8)
    cv2.fillPoly(shape, [np.array(points)], 255)
    img[:, :, 3] = shape
    return img


def button(img, box, text, colour, picture=None):
    x, y, w, h = box
    cv2.rectangle(img, (x, y), (x + w, y + h), colour, -1)
    cv2.rectangle(img, (x, y), (x + w, y + h), (15, 15, 15), 4)
    if picture is not None:
        side = picture.shape[0]
        left = x + (w - side) // 2
        img[y + 8:y + 8 + side, left:left + side] = picture
    cv2.putText(img, text, (x + 12, y + h - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (240, 240, 240), 2)


def put(img, piece, x, y):
    h, w = piece.shape[:2]
    if 0 <= y and y + h <= img.shape[0]:
        img[y:y + h, x:x + w] = piece


class Game:
    def __init__(self, devices="one", say=print, popups=False):
        self.popups, self.notes, self.note_at = popups, 0, time.monotonic() + 3
        self.devices, self.say = DEVICES[devices], say
        self.adbs = [] if devices == "no-adb" else ["pretend"]
        self.where, self.scrolled, self.events = "main", 0, []
        self.tour_from = self.caught = None
        self.ore, self.gold = drawing(1, (200, 90, 40), 60), drawing(1, (40, 170, 230), 60)
        self.flake = drawing(6, (230, 230, 230), 50)
        self.star = drawing_star(70)
        self.goods = self.draw_goods()

    # What it looks like

    def draw_goods(self):
        img = np.full((LIST_HEIGHT, WIDTH, 3), (60, 20, 50), np.uint8)
        for number, y in enumerate(range(60, LIST_HEIGHT - 200, 300)):
            img[y + 40:y + 160, 30:690] = (90, 80, 110)
            img[y + 60:y + 130, 60:130] = drawing(20 + number, (60 + 15 * number, 120, 160), 70)
            button(img, (520, y + 60, 150, 80), f"{100 + 25 * number}", (40, 30, 160))
        button(img, PACK, "Freebie Pack", (30, 30, 30))
        button(img, CLAIM, "Claim", (60, 170, 30))
        button(img, PRICE, "999", (40, 30, 160))
        return img

    def now(self):
        """The screen that is open, and how far the shop is scrolled."""
        if self.tour_from is None:
            return self.where, self.scrolled
        passed = time.monotonic() - self.tour_from
        for where, scrolled, seconds in TOUR:
            if passed < seconds:
                break
            passed -= seconds
        return where, scrolled

    def note(self):
        """The popup that shows now, as its height and colour, or None."""
        if not self.popups or self.now()[0] != "main":
            return None
        shown = 0.4 < time.monotonic() - self.tour_from if self.tour_from else time.monotonic() > self.note_at
        return ((170, 230, 200)[self.notes % 3], ((30, 24, 24), (70, 40, 90), (40, 80, 40))[self.notes % 3]) if shown else None

    def draw_note(self, img, tall, colour):
        x, y, wide = NOTE
        cv2.rectangle(img, (x - 4, y - 4), (x + wide + 3, y + tall + 3), (20, 20, 20), -1)
        cv2.rectangle(img, (x, y), (x + wide - 1, y + tall - 1), colour, -1)
        text = ("You found the Moon card", "Your pet is now level 7", "New best wave")[self.notes % 3]
        cv2.putText(img, text, (x + 20, y + 45), 0, 0.9, (240, 240, 240), 2)
        put(img, drawing(20 + self.notes, (90, 160, 200), 56), x + 30, y + 90)
        button(img, (x + GEMS[0], y + GEMS[1], *GEMS[2:]), "9 gems", (30, 160, 40))

    def star_at(self):
        """Where the star is now. Each one crosses the screen another way, and is gone once it was tapped."""
        number, passed = divmod(time.monotonic(), 5)
        if number == self.caught:
            return None
        way = number * 2.4
        middle, far = (360, 800), (passed - 2.5) * 260
        return int(middle[0] + np.cos(way) * far), int(middle[1] + np.sin(way) * far)

    def draw_star(self, img):
        at = self.star_at()
        side = self.star.shape[0]
        if at and side < at[0] < WIDTH - side and 200 + side < at[1] < 1400 - side:
            turn = cv2.getRotationMatrix2D((side / 2, side / 2), time.monotonic() * 200 % 360, 1)
            turned = cv2.warpAffine(self.star, turn, (side, side), flags=cv2.INTER_NEAREST)
            x, y = at[0] - side // 2, at[1] - side // 2
            shown = turned[:, :, 3] > 0
            img[y:y + side, x:x + side][shown] = turned[:, :, :3][shown]

    def screen(self):
        where, scrolled = self.now()
        colour = {"main": (110, 140, 170), "shop": (60, 20, 50), "event": (200, 120, 180)}[where]
        img = np.full((HEIGHT, WIDTH, 3), colour, np.uint8)
        img[1420:], img[:190] = (80, 80, 110), (80, 80, 110)
        button(img, SHOP, "Shop", (40, 30, 160), drawing(3, (40, 30, 160), 40))
        if where == "shop":
            img[TOP:BOTTOM] = self.goods[scrolled:scrolled + BOTTOM - TOP]
            button(img, TABLES, "Loot Tables", (40, 30, 160))
        elif where == "event":
            button(img, WAVES, "Refinery", (30, 30, 30))
            for number, (x, y) in enumerate(ORES):
                put(img, self.gold if number % 5 == 2 else self.ore, x, y)
            put(img, self.flake, 330, 220 + int(time.monotonic() * 150) % 1000)
            self.draw_star(img)
        else:
            button(img, EVENT, "Event", (120, 40, 90), drawing(4, (150, 60, 120), 60))
        if where != "main":
            button(img, CLOSE, "X", (40, 30, 160))
        if note := self.note():
            self.draw_note(img, *note)
        return img

    # What it does

    def touch(self, x1, y1, x2, y2):
        def on(box, down=0):
            x, y, w, h = box
            return x <= x1 <= x + w and y + down <= y1 <= y + down + h

        note, star = self.note(), self.star_at()
        what, in_list = "nothing", self.where == "shop" and TOP <= y1 < BOTTOM
        if abs(y1 - y2) > 20:
            what = "scrolls"
            if in_list:
                self.scrolled = int(np.clip(self.scrolled + y1 - y2, 0, LIST_HEIGHT - BOTTOM + TOP))
                what = f"scrolls to {self.scrolled}"
        elif note and on((*NOTE, note[0])):
            if on((NOTE[0] + GEMS[0], NOTE[1] + GEMS[1], *GEMS[2:])):
                what = "SPENDS GEMS"  # must never happen
            else:
                self.notes, self.note_at, what = self.notes + 1, time.monotonic() + 4, "closes the popup"
        elif on(SHOP):
            self.where, self.scrolled, what = "shop", 0, "opens the shop"
        elif on(CLOSE) and self.where != "main":
            self.where, what = "main", "closes"
        elif on(EVENT) and self.where == "main":
            self.where, what = "event", "opens the event"
        elif in_list and on(CLAIM, TOP - self.scrolled):
            what = "claims"
        elif in_list and x1 >= PRICE[0]:
            what = "SPENDS GEMS"  # must never happen
        elif self.where == "event" and star and np.hypot(star[0] - x1, star[1] - y1) < 50:
            self.caught, what = time.monotonic() // 5, "catches the star"
        elif self.where == "event" and any(on((x, y, 60, 60)) for x, y in ORES):
            what = "collects"
        self.events.append(what)
        self.say(f"touch {x1},{y1}: {what}")

    def adb(self, _adb, *args, timeout=15):
        """Stands in for bot.connection.call."""
        if args[0] == "devices":
            rows = "".join(f"{serial}\t{state}\n" for serial, state in self.devices.items())
            return f"List of devices attached\n{rows}".encode()
        if args[0] == "connect":
            return b"cannot connect"
        serial, command = args[1], " ".join(args[2:])
        if self.devices.get(serial) != "device":
            raise RuntimeError(f"adb: device '{serial}' not found")
        if "screencap" in command:
            pixels = cv2.cvtColor(self.screen(), cv2.COLOR_BGR2RGBA)
            head = np.array([WIDTH, HEIGHT, 1, 0], np.uint32).tobytes()
            return gzip.compress(head + pixels.tobytes(), 1)
        held = re.search(r"DOWN (\d+) (\d+);.*sleep ([\d.]+);.*UP (\d+) (\d+)", command)
        if held:  # the list goes on for as long as the finger stays down, faster and faster
            x1, y1, x2, y2 = (int(held[n]) for n in (1, 2, 4, 5))
            self.touch(x1, y1, x2, y2 + int((y2 - y1) * float(held[3]) ** 2))
        elif "input" in command:
            self.touch(*(int(n) for n in args[-5:-1]))
        return {"boot_id": serial, "pm path": "package:x", "product.model": "Pretend phone",
                "activity activities": f"  topResumedActivity=x {GAME}/.Main"}.get(
                    next((key for key in ("boot_id", "pm path", "product.model",
                                          "activity activities") if key in command), ""),
                    "").encode()

    def get_adb(self):
        time.sleep(2)
        self.adbs = ["pretend"]

    def patches(self, folder):
        """Puts the game in place of adb, and folder in place of the user's own files."""
        (folder / "macros").mkdir()
        (folder / "templates").mkdir()
        return [mock.patch.object(target, name, value) for target, name, value in (
            (connection, "call", self.adb), (device, "call", self.adb),
            (connection, "all_adb", lambda setting="auto": self.adbs), (connection, "get_adb", self.get_adb),
            (connection, "listening", lambda port: False), (device.Device, "link", None),
            (vision, "TEMPLATES", folder / "templates"), (macros, "FOLDER", folder / "macros"),
            (config, "LOCAL", folder / "config.local.json"), (studio, "TRASH", folder / "trash"))]


class PlayingStudio(studio.Studio):
    """Lets the game play itself while a recording runs."""
    game = None

    def record(self):
        self.game.tour_from = time.monotonic()
        return super().record()

    def stop_recording(self):
        self.game.tour_from = None
        return super().stop_recording()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--devices", choices=DEVICES, default="one")
    parser.add_argument("--popups", action="store_true")
    options = parser.parse_args()
    game = Game(options.devices, lambda text: print(text, flush=True), options.popups)
    with tempfile.TemporaryDirectory() as folder:
        for patch in game.patches(Path(folder)):
            patch.start()
        app = PlayingStudio()
        app.game = game
        window = server.Window(app)
        print(f"Pretend game at {window.url}\nCtrl+C stops", flush=True)
        try:
            window.serve_forever()
        except KeyboardInterrupt:
            app.engine.stop()


if __name__ == "__main__":
    main()
