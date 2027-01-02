"""Run with: python -m unittest discover tests"""
import base64
import gzip
import hashlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from bot import (capture, collect, config, connection, device, engine, finder, macros, pointer, rehearse,
                 server, shapes, share, studio, trial, update, vision)
from bot.log import Detail
from tests import pretend

GREEN, RED, BLUE = (60, 180, 20), (40, 30, 170), (200, 90, 30)


def icon(colour, seed=1, size=48):
    """A made-up pixel art button."""
    small = np.random.default_rng(seed).integers(0, 2, (8, 8), np.uint8)
    img = np.full((size, size, 3), colour, np.uint8)
    img[cv2.resize(small, (size, size), interpolation=cv2.INTER_NEAREST) == 1] = 235
    return img


def screen(*things, size=(500, 900)):
    img = np.full((size[1], size[0], 3), 90, np.uint8)
    for piece, x, y in things:
        img[y:y + piece.shape[0], x:x + piece.shape[1]] = piece
    return img


class FakeDevice(device.Device):
    """Shows a list of screens. Each tap moves on to the next one."""

    def __init__(self, *screens):
        self.lines, self.sent, self.screens = [], [], list(screens)
        super().__init__({"adb": "x", "device": "x", "game": "g"}, self.lines.append)

    def screen(self):
        self.check_stop()
        return self.screens[0]

    def _run(self, *args):
        self.sent.append([int(n) for n in args[3:7]])
        if len(self.screens) > 1:
            self.screens.pop(0)

    def wait(self, seconds):
        super().wait(min(seconds, 0.01))


class FolderTest(unittest.TestCase):
    """Runs with its own empty templates and macros folders."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for target, name in ((vision, "TEMPLATES"), (macros, "FOLDER")):
            path = self.root / name
            path.mkdir()
            patch = mock.patch.object(target, name, path)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(config, "LOCAL", self.root / "config.local.json")  # never that of the user
        patch.start()
        self.addCleanup(patch.stop)
        self.title, self.button = icon(BLUE, 7), icon(GREEN, 1)
        self.image("shop/title", self.title)
        self.image("shop/claim", self.button)
        self.shop = screen((self.title, 200, 20), (self.button, 100, 600))

    def image(self, name, img, **info):
        path = vision.TEMPLATES / f"{name}.png"
        path.parent.mkdir(exist_ok=True)
        cv2.imwrite(str(path), img)
        if info:
            path.with_suffix(".json").write_text(json.dumps(info))


class MacroTest(FolderTest):
    def macro(self, dev, *steps, **extra):
        data = {"enabled": True, "when": "shop/title", "steps": list(steps), **extra}
        path = macros.FOLDER / "test.json"
        path.write_text(json.dumps(data))
        return macros.Macro(path, dev, {}, dev.log, {})

    def taps(self, img, **step):
        dev = FakeDevice(*(img if isinstance(img, list) else [img]))
        self.macro(dev, {"tap": "shop/claim", **step}).tick()
        self.log = "\n".join(dev.lines)
        return [tuple(s[:2]) for s in dev.sent]

    def test_taps_the_button(self):
        self.assertEqual(self.taps(self.shop), [(124, 624)])

    def test_wrong_screen(self):
        self.assertEqual(self.taps(screen((self.button, 100, 600))), [])

    def test_same_shape_other_colour(self):
        self.assertEqual(self.taps(screen((self.title, 200, 20), (icon(RED, 1), 100, 600))), [])

    def test_greyed_out(self):
        dark = (self.button * 0.4).astype(np.uint8)
        self.assertEqual(self.taps(screen((self.title, 200, 20), (dark, 100, 600))), [])

    def test_two_look_alikes(self):
        two = screen((self.title, 200, 20), (self.button, 100, 600), (self.button, 300, 600))
        self.assertEqual(self.taps(two), [])
        self.assertIn("look-alikes", self.log)
        self.assertEqual(len(self.taps(two, pick="best")), 1)

    def test_outside_its_area(self):
        self.image("shop/claim", self.button, area=[0, 0, 1, 0.5])
        self.assertEqual(self.taps(self.shop), [])

    def test_not_like(self):
        real = self.button.copy()
        real[30:, 30:] = 0  # nearly the same button, with a price on it
        self.image("shop/buy", real)
        img = screen((self.title, 200, 20), (real, 100, 600))
        self.assertEqual(len(self.taps(img, threshold=0.6, colour=False)), 1)
        self.assertEqual(self.taps(img, threshold=0.6, colour=False, not_like="shop/buy"), [])

    def test_never_next_to_the_button(self):
        gem = icon(RED, 5, 24)
        self.image("never/gem", gem)
        near = screen((self.title, 200, 20), (self.button, 100, 600), (gem, 150, 610))
        far = screen((self.title, 200, 20), (self.button, 100, 600), (gem, 400, 100))
        self.assertEqual(self.taps(near), [])
        self.assertIn("never/gem", self.log)
        self.assertEqual(len(self.taps(far)), 1)

    def test_never_on_the_whole_screen(self):
        popup = icon(RED, 6, 60)
        self.image("never/confirm", popup, blocks="screen")
        self.assertEqual(self.taps(screen((self.title, 200, 20), (self.button, 100, 600),
                                          (popup, 400, 100))), [])

    def test_offset_off_the_screen(self):
        self.assertEqual(self.taps(self.shop, offset=[0, -5000]), [])

    def test_other_screen_size(self):
        self.image("shop/claim", self.button, screen=[500, 900])
        self.image("shop/title", self.title, screen=[500, 900])
        big = cv2.resize(self.shop, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
        self.assertEqual(self.taps(big, offset=[0, 10]), [(248, 1268)])

    def test_strikes_switch_it_off(self):
        dev = FakeDevice(self.shop)
        macro = self.macro(dev, {"tap": "shop/claim", "then_gone": "shop/claim", "timeout": 0.05})
        for _ in range(3):
            self.assertTrue(macro.enabled)
            macro.tick()
        self.assertFalse(macro.enabled)

    def test_tap_limit(self):
        dev = FakeDevice(self.shop)
        self.macro(dev, {"tap": "shop/claim", "repeat": 99}, max_taps=4).tick()
        self.assertEqual(len(dev.sent), 4)

    def test_stop_ends_a_repeat(self):
        dev = FakeDevice(self.shop)
        macro = self.macro(dev, {"tap": "shop/claim", "repeat": 9})
        original = dev._run

        def run(*args):
            original(*args)
            dev.stop_event.set()
        dev._run = run
        with self.assertRaises(device.Stopped):
            macro.tick()
        self.assertEqual(len(dev.sent), 1)

    def test_repeat_stops_when_it_appears(self):
        """A menu button is still there when the menu is open, and would close it again."""
        opened = icon(RED, 3)
        self.image("menu/craft", opened)
        menu = screen((self.title, 200, 20), (self.button, 100, 600), (opened, 300, 300))
        step = {"repeat": 3, "then_see": "menu/craft", "timeout": 0.05}
        self.assertEqual(len(self.taps([self.shop, menu, self.shop], **step)), 1)
        self.assertEqual(len(self.taps([self.shop, self.shop, menu, self.shop], **step)), 2)
        self.assertIn("tries again", self.log)
        self.assertEqual(len(self.taps(self.shop, **step)), 3)
        self.assertIn("did not appear", self.log)
        gone = screen((self.title, 200, 20))
        self.assertEqual(len(self.taps([self.shop, gone], **step)), 1)
        self.assertIn("did not appear", self.log)

    def test_repeat_does_not_tap_when_it_appears_late(self):
        opened = icon(RED, 3)
        self.image("menu/craft", opened)
        menu = screen((self.title, 200, 20), (self.button, 100, 600), (opened, 300, 300))
        dev = FakeDevice(self.shop)
        macro = self.macro(dev, {"tap": "shop/claim", "repeat": 3, "then_see": "menu/craft"})

        def until(*_args):  # it gives up, and just then the menu opens
            dev.screens = [menu]
            return False
        macro._until = until
        macro.tick()
        self.assertEqual((len(dev.sent), macro.strikes), (1, 0))

    def test_blind_swipe_needs_a_screen(self):
        with self.assertRaisesRegex(config.ConfigError, "blind"):
            self.macro(FakeDevice(self.shop), {"swipe": [0.5, 0.8, 0.5, 0.2]}, when=[])

    def test_swipe_after_leaving_the_screen(self):
        dev = FakeDevice(self.shop, screen())
        self.macro(dev, {"tap": "shop/claim"}, {"swipe": [0.5, 0.8, 0.5, 0.2]}).tick()
        self.assertEqual(len(dev.sent), 1)

    def test_scrolls_until_found(self):
        moving = [screen((self.title, 200, 20), (icon(RED, 3), 220, y)) for y in (640, 540, 440)]
        dev = FakeDevice(*moving, self.shop)
        self.macro(dev, {"swipe": [0.5, 0.8, 0.5, 0.4], "if": "shop/title", "unless": "shop/claim",
                         "repeat": 9}, {"tap": "shop/claim"}).tick()
        self.assertEqual([s[:2] for s in dev.sent], [[249, 719]] * 3 + [[124, 624]])

    def test_mistakes_are_explained(self):
        for step, text in (({"tap": "shop/claim", "repaet": 2}, 'did you mean "repeat"'),
                           ({"tap": "shop/nope"}, "no image"), ({"tap": "shop/claim", "if": "@x"},
                           "no detector"), ({}, "needs one of")):
            with self.assertRaisesRegex(config.ConfigError, text):
                self.macro(FakeDevice(self.shop), step)

    def test_broken_macro_does_not_stop_the_others(self):
        self.macro(FakeDevice(self.shop), {"tap": "shop/claim"})
        (macros.FOLDER / "bad.json").write_text("{oops")
        lines = []
        good = macros.load_macros(FakeDevice(self.shop), {"features": {}}, lines.append)
        self.assertEqual([m.name for m in good], ["test"])
        self.assertIn("bad.json, line 1", lines[0])

    def test_capture_then_find(self):
        box = (100, 600, 48, 48)
        capture.save(self.shop, box, "shop/new")
        self.assertEqual(len(vision.find(self.shop, vision.load("shop/new")[0])), 1)
        with self.assertRaises(config.ConfigError):
            capture.save(self.shop, (300, 300, 50, 50), "shop/plain")


class RunTest(FolderTest):
    """A macro as a step of another one."""

    def setUp(self):
        super().setUp()
        self.other = icon(RED, 9)
        self.image("main/open", self.other)
        self.main = screen((self.other, 300, 300))
        self.empty = screen((self.title, 200, 20))

    def write(self, name, *steps, **extra):
        path = macros.FOLDER / f"{name}.json"
        path.write_text(json.dumps({"steps": list(steps), **extra}))
        return path

    def flow(self, dev, *steps, kind=macros.Macro, **extra):
        self.write("open_shop", {"tap": "main/open", "then_see": "shop/title", "timeout": 0}, when="main/open")
        path = self.write("flow", *steps or ({"run": "open_shop"}, {"tap": "shop/claim"}),
                          when="main/open", enabled=True, **extra)
        return kind(path, dev, {}, dev.log, {})

    def test_runs_it_and_goes_on(self):
        dev = FakeDevice(self.main, self.shop, self.empty)
        flow = self.flow(dev)
        flow.tick()  # the small one is switched off, which does not matter here
        self.assertEqual([tuple(s[:2]) for s in dev.sent], [(324, 324), (124, 624)])
        self.assertEqual((flow.taps, flow.all_taps, flow.strikes), (1, 2, 0))

    def test_a_problem_in_it_stops_everything(self):
        dev = FakeDevice(self.main, self.main)
        flow = self.flow(dev)
        flow.tick()
        self.assertEqual((len(dev.sent), flow.strikes), (1, 1))
        self.assertIn("open_shop: tapped main/open", dev.lines[-1])

    def test_nothing_to_do_in_it_is_fine(self):
        self.write("claim", {"tap": "main/open"}, {"tap": "main/open"}, when="shop/title")
        dev = FakeDevice(self.shop, self.empty)
        path = self.write("flow", {"run": "claim"}, {"tap": "shop/claim"}, when="shop/title")
        macros.Macro(path, dev, {}, dev.log, {}).tick()
        self.assertEqual([tuple(s[:2]) for s in dev.sent], [(124, 624)])

    def test_never_starts_on_another_screen(self):
        self.write("claim", {"tap": "main/open"}, when="shop/title")
        for optional, taps in ((False, 0), (True, 1)):
            dev = FakeDevice(self.main, self.empty)
            path = self.write("flow", {"run": "claim", "timeout": 0, "optional": optional},
                              {"tap": "main/open"}, when="main/open")
            macros.Macro(path, dev, {}, dev.log, {}).tick()
            self.assertEqual(len(dev.sent), taps, optional)

    def test_not_needed(self):
        self.write("claim", {"tap": "main/open"}, when="main/open", unless="main/open")
        dev = FakeDevice(self.main, self.empty)
        self.flow(dev, {"run": "claim"}, {"tap": "main/open"}).tick()
        self.assertEqual(len(dev.sent), 1)

    def test_keeps_its_limit_and_what_is_never_tapped(self):
        self.write("many", {"tap": "main/open", "repeat": 9}, when="main/open", max_taps=2)
        dev = FakeDevice(self.main)
        self.flow(dev, {"run": "many"}).tick()
        self.assertEqual(len(dev.sent), 2)
        self.assertIn("limit of 2", dev.lines[-1])
        self.image("never/open", self.other)
        dev = FakeDevice(self.main)
        self.flow(dev).tick()
        self.assertEqual(dev.sent, [])

    def test_mistakes(self):
        dev = FakeDevice(self.main)
        self.write("a", {"run": "b"}, when="main/open")
        self.write("b", {"run": "a"}, when="main/open")
        self.write("ores", collect={"area": [0, 0, 1, 1], "still": "main/open"}, when="main/open")
        for step, why in (({"run": "a"}, "never end"), ({"run": "flow"}, "never end"), ({"run": "gone"}, "no macro called"),
                          ({"run": "ores"}, "no steps"), ({"run": "../x"}, "no macro called"),
                          ({"run": "open_shop", "tap": "main/open"}, "needs one of")):
            with self.assertRaisesRegex(config.ConfigError, why):
                self.flow(dev, step)

    def test_try_it_tells_about_both(self):
        class Phone(trial.Filmed, FakeDevice):
            def game_in_front(self):
                return True
        for screens, end in (((self.main, self.shop, self.empty), "done"), ((self.main, self.main), "failed")):
            dev, events = Phone(*screens), []
            flow = self.flow(dev, kind=trial.FollowedMacro)
            flow.follow(lambda ok, text, img, **marks: events.append((flow.at, ok, text)))
            self.assertEqual(flow.run(), end)
            self.assertIn((0, True, "open_shop: Tapped Main screen › open, 100% alike"), events)
            self.assertEqual(sum(ok is False for _, ok, _ in events), int(end == "failed"))
        self.assertEqual(flow.all_taps, 1)

    def test_try_it_asks_before_every_tap(self):
        class Phone(trial.Filmed, FakeDevice):
            def game_in_front(self):
                return True
        dev, asked = Phone(self.main, self.shop, self.empty), []
        flow = self.flow(dev, kind=trial.FollowedMacro)
        flow.follow(lambda *_, **__: None, lambda text, img, **marks: asked.append((text, len(dev.sent))))
        flow.run()
        self.assertEqual(asked, [("open_shop: Tap Main screen › open?", 0), ("Tap Shop › claim?", 1)])

    def test_on_a_recording(self):
        dev = FakeDevice(self.main)
        results = rehearse.rehearse(self.flow(dev), [self.main, self.shop, self.empty])
        self.assertEqual([(r["step"], r["ok"]) for r in results], [(None, True), (0, True), (1, True)])
        self.assertIn("open_shop to its end", results[1]["text"])
        results = rehearse.rehearse(self.flow(dev), [self.main, self.main])
        self.assertFalse(results[-1]["ok"])
        self.assertEqual(dev.sent, [])

    def test_in_the_window(self):
        app = studio.Studio()
        app.save_macro("open_shop", {"when": "main/open", "steps": [{"tap": "main/open"}]})
        app.save_macro("flow", {"when": "main/open", "steps": [{"run": "open_shop"}, {"wait": 1}]})
        with self.assertRaisesRegex(config.ConfigError, "flow runs open_shop"):
            app.delete_macro("open_shop")
        with self.assertRaisesRegex(config.ConfigError, "never end"):
            app.save_macro("open_shop", {"when": "main/open", "steps": [{"run": "flow"}]}, "open_shop")
        with self.assertRaisesRegex(config.ConfigError, "never end"):
            app.save_macro("shop2", {"when": "main/open", "steps": [{"run": "flow"}]}, "open_shop")
        app.save_macro("to_shop", {"when": "main/open", "steps": [{"tap": "main/open"}]}, "open_shop")
        self.assertEqual(config.read_json(macros.FOLDER / "flow.json")["steps"], [{"run": "to_shop"}, {"wait": 1}])
        self.assertEqual({i["name"] for i in app.state()["items"]}, {"flow", "to_shop"})


class LabelTest(FolderTest):
    def setUp(self):
        super().setUp()
        self.app = studio.Studio()
        for name in ("a", "b"):
            self.app.save_macro(name, {"when": "shop/title", "steps": [{"tap": "shop/claim"}]})

    def label(self, name):
        return config.read_json(macros.FOLDER / f"{name}.json").get("label")

    def test_label(self):
        self.app.set_label("a", "  My   shop ")
        self.app.set_label("b", "my SHOP")  # goes with the one there is
        self.assertEqual((self.label("a"), self.label("b")), ("My shop", "My shop"))
        self.app.set_label("a", "MY SHOP")
        self.app.set_label("b", "")
        self.assertIsNone(self.label("b"))
        self.app.set_label("a", "Shop")  # its own spelling can change
        self.assertEqual(self.label("a"), "Shop")
        self.assertEqual({i["name"]: i["data"].get("label") for i in self.app.state()["items"]}, {"a": "Shop", "b": None})
        with self.assertRaises(config.ConfigError):
            self.app.set_label("a", "x" * 31)

    def test_saved_with_the_macro(self):
        data = {"when": "shop/title", "steps": [{"tap": "shop/claim"}]}
        self.app.set_label("a", "Shop")
        self.app.save_macro("c", {**data, "label": "shop"}, "b")
        self.assertEqual(self.label("c"), "Shop")
        self.app.save_macro("c", {**data, "label": " "}, "c")
        self.assertIsNone(self.label("c"))

    def test_closed(self):
        self.app.fold_label("Shop", True)
        self.app.fold_label("", True)
        self.app.fold_label("Shop", False)
        self.app.fold_sections(["shop"], True)
        state = self.app.state()
        self.assertEqual((state["closed_labels"], state["closed"]), ([""], ["shop"]))


class TrialTest(FolderTest):
    """Try it: one round, with a word about everything."""

    class Phone(trial.Filmed, FakeDevice):
        front_now = True

        def game_in_front(self):
            return self.front_now

    def setUp(self):
        super().setUp()
        self.after = screen((self.title, 200, 20))

    def run_on(self, dev, *steps, ask=None, **extra):
        path = macros.FOLDER / "test.json"
        data = {"when": "shop/title", **({"steps": list(steps)} if steps else {}), **extra}
        path.write_text(json.dumps(data))
        kind = trial.FollowedCollector if "collect" in data else trial.FollowedMacro
        macro, self.events = kind(path, dev, {}, dev.log, {}), []
        macro.follow(lambda ok, text, img, **marks: self.events.append(
            {"step": macro.at, "ok": ok, "text": text, **marks}), ask)
        return macro.run()

    def texts(self):
        return [e["text"] for e in self.events]

    def test_tells_every_step(self):
        dev = self.Phone(self.shop, self.after)
        end = self.run_on(dev, {"tap": "shop/claim", "then_gone": "shop/claim"},
                          {"swipe": [0.5, 0.8, 0.5, 0.4]}, {"wait": 0.1})
        self.assertEqual(end, "done")
        self.assertEqual(self.texts(), [
            "It is on the right screen, so it starts", "Tapped Shop › claim, 100% alike",
            "Shop › claim went away", "Scrolled down", "Paused 0.1 s",
            "This is how the game looked after it"])
        self.assertEqual([e["step"] for e in self.events], [None, 0, 0, 1, 2, 2])
        self.assertEqual((self.events[1]["point"], self.events[1]["good"]),
                         ([124, 624], [[100, 600, 48, 48]]))
        self.assertEqual(self.events[3]["arrow"], [249, 719, 249, 359])

    def test_does_the_same_as_the_real_thing(self):
        steps = [{"tap": "shop/claim", "repeat": 2, "wait": 0.01}, {"tap": "shop/claim"}]
        one, two = self.Phone(self.shop, self.shop, self.after), FakeDevice(
            self.shop, self.shop, self.after)
        self.assertEqual(self.run_on(one, *steps), "ended")
        macros.Macro(macros.FOLDER / "test.json", two, {}, two.log, {}).tick()
        self.assertEqual(one.sent, two.sent)
        self.assertEqual(len(one.sent), 2)

    def test_tells_that_it_tries_again(self):
        opened = icon(RED, 3)
        self.image("menu/craft", opened)
        menu = screen((self.title, 200, 20), (self.button, 100, 600), (opened, 300, 300))
        step = {"tap": "shop/claim", "repeat": 3, "then_see": "menu/craft", "timeout": 0.05, "wait": 0.01}
        self.assertEqual(self.run_on(self.Phone(self.shop, self.shop, menu, self.shop), step), "done")
        self.assertEqual(sum("Tapped" in t for t in self.texts()), 2)
        self.assertEqual(sum("tries again" in t for t in self.texts()), 1)
        self.assertEqual(sum("appeared" in t for t in self.texts()), 1)
        gone = screen((self.title, 200, 20))
        self.assertEqual(self.run_on(self.Phone(self.shop, gone), step), "failed")
        self.assertFalse(any("next step" in t for t in self.texts()))

    def test_says_why_not(self):
        self.assertEqual(self.run_on(self.Phone(screen()), {"tap": "shop/claim"}), "failed")
        self.assertIn("Shop › title is not showing, nothing on the screen", self.texts()[0])
        self.assertEqual(self.run_on(self.Phone(self.after), {"tap": "shop/claim"}), "ended")
        self.assertRegex(self.texts()[-1], "is not there, .*So it ends here")
        dark = (self.button * 0.4).astype(np.uint8)
        grey = screen((self.title, 200, 20), (dark, 100, 600))
        self.run_on(self.Phone(grey), {"tap": "shop/claim"})
        self.assertIn("other colours", self.texts()[-1])
        self.assertEqual(self.events[-1]["bad"], [[100, 600, 48, 48]])
        two = screen((self.title, 200, 20), (self.button, 100, 600), (self.button, 300, 600))
        self.run_on(self.Phone(two), {"tap": "shop/claim"})
        self.assertIn("2 look-alikes", self.texts()[-1])
        self.assertEqual(len(self.events[-1]["bad"]), 2)
        end = self.run_on(self.Phone(self.shop), {"tap": "shop/claim", "then_gone": "shop/claim",
                                                  "timeout": 0.05})
        self.assertEqual((end, self.events[-1]["ok"]), ("failed", False))
        self.assertIn("is still there", self.texts()[-1])

    def test_skips_and_waits(self):
        end = self.run_on(self.Phone(self.shop), {"tap": "shop/claim", "unless": "shop/title"},
                          {"wait_for": "shop/claim"})
        self.assertEqual(end, "done")
        self.assertIn("Not needed, Shop › title is showing already", self.texts())
        self.assertRegex(self.texts()[-1], "claim showed up after 0")

    def test_waits_for_one_of_several(self):
        self.image("shop/other", icon(RED, 5))
        both, step = ["shop/other", "shop/claim"], {"wait": 0.01}
        dev = self.Phone(self.after)

        def appears(_seconds):  # by itself, while the bot waits
            dev.screens = [self.shop]
        dev.wait = appears
        end = self.run_on(dev, {"wait_for": both}, {"tap": both, **step})
        self.assertEqual((end, len(dev.sent)), ("done", 1))
        self.assertRegex(self.texts()[1], "^Shop › claim showed up after")
        self.assertEqual(self.events[1]["good"], [[100, 600, 48, 48]])
        self.assertIn("test: shop/claim showed up", dev.lines)
        end = self.run_on(self.Phone(self.after), {"wait_for": both, "timeout": 0.05}, {"tap": both})
        self.assertEqual(end, "failed")
        self.assertIn("Shop › other or Shop › claim did not appear", self.texts()[-1])
        self.assertRegex(self.texts()[-1], "Shop › other: .*Shop › claim: ")  # about each of them

    def test_one_of_several_is_enough(self):
        """Wherever pictures can be named, one good match does it, and a bad one is no problem."""
        self.image("shop/other", icon(RED, 5))
        for both in (["shop/other", "shop/claim"], ["shop/claim", "shop/other"]):
            for step in ({"tap": both}, {"tap": "shop/claim", "if": both}):
                dev = self.Phone(self.shop, self.after)
                self.assertEqual(self.run_on(dev, step, when=both), "done")
                self.assertEqual(len(dev.sent), 1)
            self.assertEqual(self.run_on(self.Phone(self.shop), {"wait_for": both}, when=both), "done")
            self.assertEqual(self.run_on(self.Phone(self.shop), {"tap": "shop/claim", "unless": both}), "done")
            self.assertIn("showing already", self.texts()[1])

    def test_asks_first(self):
        asked = []
        dev = self.Phone(self.shop, self.after)
        self.run_on(dev, {"tap": "shop/claim"}, ask=lambda text, img, **marks: asked.append(
            (text, marks["point"], len(dev.sent))))
        self.assertEqual(asked, [("Tap Shop › claim?", [124, 624], 0)])
        self.assertEqual(len(dev.sent), 1)
        # It checks again after the wait.
        dev = self.Phone(self.shop)
        end = self.run_on(dev, {"tap": "shop/claim"},
                          ask=lambda *_, **__: dev.screens.__setitem__(0, self.after))
        self.assertEqual((end, dev.sent), ("failed", []))
        self.assertIn("went away while it waited", self.texts()[-1])

    def test_never_taps_when_the_game_is_gone(self):
        dev = self.Phone(self.shop)
        dev.front_now = False
        self.assertEqual(self.run_on(dev, {"tap": "shop/claim"}), "failed")
        self.assertEqual(dev.sent, [])

    def test_collector(self):
        with mock.patch.object(trial, "COLLECT_FOR", 0.3):
            end = self.run_on(self.Phone(self.shop), collect={"area": [0, 0.5, 1, 1],
                                                              "still": "shop/claim"})
        self.assertEqual(end, "done")
        self.assertEqual(self.texts()[1], "Tapped Shop › claim")
        x, y = self.events[1]["point"]
        self.assertLess(abs(x - 124) + abs(y - 624), 6)  # collectors look less exactly


class ShapeTest(FolderTest):
    """Pictures that are not a box."""

    def setUp(self):
        super().setUp()
        self.round = np.zeros((48, 48), np.uint8)
        cv2.circle(self.round, (24, 24), 21, 255, -1)
        self.app = studio.Studio()

    def scene(self, seed, *spots, thing=None):
        """The round thing, on scenery that is different for every seed."""
        thing = self.button if thing is None else thing
        noise = np.random.default_rng(seed).integers(0, 255, (90, 50, 3), np.uint8)
        img = cv2.resize(noise, (500, 900), interpolation=cv2.INTER_NEAREST)
        for x, y in spots:
            img[y:y + 48, x:x + 48][self.round > 0] = thing[self.round > 0]
        return img

    def address(self, mask):
        png = cv2.imencode(".png", np.dstack([np.full((*mask.shape, 3), 255, np.uint8), mask]))[1]
        return "data:image/png;base64," + base64.b64encode(png).decode()

    def test_what_is_behind_it_does_not_matter(self):
        self.app.shots = [self.scene(1, (100, 600))]
        box = [100, 600, 48, 48]
        self.app.save_picture("shop/boxed", 0, box, anywhere=True)
        self.app.save_picture("shop/ball", 0, box, anywhere=True, mask=self.address(self.round))
        ball, = vision.load("shop/ball")
        self.assertTrue((ball.mask == self.round).all())
        there = self.scene(2, (300, 200), (50, 700))
        self.assertEqual(sorted((h.x, h.y) for h in vision.find(there, ball)), [(74, 724), (324, 224)])
        self.assertEqual(vision.find(there, vision.load("shop/boxed")[0]), [])
        # Another colour, or nothing there, is still not it.
        self.assertEqual(vision.find(self.scene(3, (300, 200), thing=icon(RED, 1)), ball), [])
        self.assertEqual(vision.find(self.scene(4), ball), [])
        self.assertEqual(vision.find(screen(), ball), [])

    def test_other_screen_size(self):
        self.app.shots = [self.scene(1, (100, 600))]
        self.app.save_picture("shop/ball", 0, [100, 600, 48, 48], True, mask=self.address(self.round))
        big = cv2.resize(self.scene(2, (300, 200)), None, fx=1.5, fy=1.5)
        hit, = vision.find(big, vision.load("shop/ball")[0])
        self.assertLess(abs(hit.x - 486) + abs(hit.y - 336), 5)

    def test_finds_the_shape(self):
        img = screen()
        cv2.circle(img, (200, 300), 21, (15, 15, 15), -1)
        cv2.circle(img, (200, 300), 17, GREEN, -1)
        self.app.shots = [img]
        shape = studio.read_mask(self.app.outline(0, [176, 276, 48, 48])["mask"])
        self.assertEqual((shape[24, 24], shape[1, 1], shape[46, 46]), (255, 0, 0))
        self.assertLess(abs(np.count_nonzero(shape) - np.pi * 21 ** 2), 150)
        for box in ([0, 0, 500, 900], [10, 10, 60, 60]):  # all of it, and one flat colour
            self.assertIn("mask", self.app.outline(0, box))
        with self.assertRaises(config.ConfigError):
            self.app.outline(0, [480, 0, 60, 60])

    def test_bad_shapes(self):
        self.app.shots = [self.scene(1, (100, 600))]
        for mask in ("nonsense", "data:image/png;base64,AAAA", self.address(self.round[:20]),
                     self.address(np.zeros((48, 48), np.uint8))):
            with self.assertRaises(config.ConfigError):
                self.app.save_picture("shop/bad", 0, [100, 600, 48, 48], mask=mask)
        self.assertFalse((vision.TEMPLATES / "shop/bad.png").exists())

    def test_falling(self):
        self.app.shots = [self.scene(1, (100, 600))]
        self.app.save_picture("event/ball", 0, [100, 600, 48, 48], True, mask=self.address(self.round))
        finder = collect.Spinning(vision.load("event/ball"))
        turned = np.rot90(self.button).copy()
        for thing in (self.button, turned):
            found = finder.find(self.scene(5, (300, 200), thing=thing), (0, 0, 500, 900), 0.7)
            self.assertEqual(len(found), 1)
            self.assertLess(abs(found[0][0] - 324) + abs(found[0][1] - 224), 8)

    def test_says_when_there_is_one_already(self):
        self.app.shots = [self.shop]
        at = [100, 600, 48, 48]
        self.assertEqual(self.app.inspect(0, at)["same"], "shop/claim")
        self.assertIsNone(self.app.inspect(0, [200, 20, 40, 90])["same"])
        self.image("shop/claim", self.button, area=[0, 0.5, 1, 1])  # not for use everywhere
        self.assertEqual(self.app.inspect(0, at)["same"], "shop/claim")
        self.assertIsNone(self.app.inspect(0, at, anywhere=True)["same"])


class FileTest(FolderTest):
    """Pictures from files, such as a wiki has, whose size in the game nobody knows."""

    def setUp(self):
        super().setUp()
        self.app = studio.Studio()
        self.small = np.zeros((40, 40, 4), np.uint8)  # a 32 pixel icon with empty space around it
        self.small[4:36, 4:36, :3] = np.random.default_rng(3).integers(0, 255, (8, 8, 3)).repeat(4, 0).repeat(4, 1)
        yy, xx = np.mgrid[:32, :32]
        self.small[4:36, 4:36, 3] = np.where((yy - 15.5) ** 2 + (xx - 15.5) ** 2 < 256, 255, 0)

    @staticmethod
    def data(img):
        return "data:image/png;base64," + base64.b64encode(cv2.imencode(".png", img)[1]).decode()

    def in_game(self, side, how=cv2.INTER_LINEAR):
        """A screen with the icon drawn on it, side pixels wide, on busy ground."""
        img = screen((self.title, 200, 20))
        ground = np.random.default_rng(1).integers(60, 120, (side, side, 3), np.uint8)
        big = cv2.resize(self.small[4:36, 4:36], (side, side), interpolation=how)
        img[500:500 + side, 210:210 + side] = np.where(big[:, :, 3:] > 127, big[:, :, :3], ground)
        return img

    def look_at(self, img):
        dev = FakeDevice(img)
        dev.connect, dev.game_in_front = (lambda: None), (lambda: True)
        with mock.patch.object(studio, "Device", lambda *_: dev):
            return self.app.find_sizes()

    def test_any_size(self):
        self.app.add_file("event/bauble", self.data(self.small))
        for side, how in ((23, cv2.INTER_AREA), (47, cv2.INTER_LINEAR), (90, cv2.INTER_NEAREST)):
            answer = self.look_at(self.in_game(side, how))
            self.assertEqual([f["name"] for f in answer["found"]], ["event/bauble"], side)
            x, y, w, h = answer["found"][0]["box"]
            self.assertTrue(answer["found"][0]["sure"])
            self.assertLess(max(abs(x - 210), abs(y - 500), abs(w - side), abs(h - side)), 4)

    def test_small_icons(self):
        """The counters at the top of an event are only 3% of the screen wide."""
        self.app.add_file("event/coin", self.data(self.small))
        side = round(min(self.in_game(40).shape[:2]) * 0.03)
        answer = self.look_at(self.in_game(side, cv2.INTER_AREA))
        self.assertEqual([f["name"] for f in answer["found"]], ["event/coin"])
        x, y, w, h = answer["found"][0]["box"]
        self.assertLess(max(abs(x - 210), abs(y - 500), abs(w - side), abs(h - side)), 3)

    def test_becomes_a_normal_picture(self):
        self.app.add_file("event/bauble", self.data(self.small))
        img, (template,) = self.in_game(60), vision.load("event/bauble")
        self.assertEqual((template.img.shape[:2], template.ready), ((32, 32), False))
        found = self.look_at(img)["found"][0]
        self.assertEqual(vision.find(img, template), [])  # only once the user said yes
        self.app.save_picture(found["name"], 0, found["box"], True, True, found["mask"])
        (template,) = vision.load("event/bauble")
        self.assertTrue(template.ready)
        self.assertIsNotNone(template.mask)
        self.assertEqual([(h.x, h.y) for h in vision.find(img, template)],
                         [(found["box"][0] + found["box"][2] // 2, found["box"][1] + found["box"][3] // 2)])
        self.assertEqual(self.look_at(img)["looked"], 0)

    def test_size_from_another_picture(self):
        """For rare things: the other one was picked while it was turned, and is on a bigger screen now."""
        side = 60
        other = np.zeros((90, 90, 4), np.uint8)
        other[15:75, 15:75, :3] = np.random.default_rng(8).integers(0, 255, (side, side, 3))
        other[15:75, 15:75, 3] = 255
        other = cv2.warpAffine(other, cv2.getRotationMatrix2D((44.5, 44.5), 45, 1), (90, 90), flags=cv2.INTER_NEAREST)
        self.image("event/normal", other)
        config.write_json(vision.TEMPLATES / "event/normal.json", {"screen": [500, 900]})
        self.small[4:36, 4:36, 3] = 255
        self.app.add_file("event/rare", self.data(self.small))
        factor = self.app.guess_size("event/rare", "event/normal")["factor"]
        self.assertAlmostEqual(factor, side / 32, delta=0.08)
        self.app.use_size("event/rare", "event/normal", factor)
        (rare,) = vision.load("event/rare")
        self.assertTrue(rare.ready and rare.borrowed)
        for size in (57, 60, 63):  # a loose box makes it a bit wrong
            hits = vision.find(self.in_game(size), rare)
            self.assertEqual(len(hits), 1, size)
            self.assertLess(abs(hits[0].x - 210 - size / 2) + abs(hits[0].y - 500 - size / 2), 6)
        big = cv2.resize(self.in_game(60), None, fx=1.5, fy=1.5)
        self.assertEqual(len(vision.find(big, rare)), 1)
        self.assertEqual(vision.find(self.shop, rare), [])
        for name, like in (("event/rare", "event/rare"), ("event/normal", "event/rare")):
            with self.assertRaises(config.ConfigError):
                self.app.guess_size(name, like)

    def test_borrowed_size_falling_is_stricter(self):
        self.app.add_file("event/ball", self.data(self.small))
        (ball,) = vision.load("event/ball")
        ball.info = {"screen": [500, 900], "size": "borrowed"}
        finder = collect.Spinning([ball])
        finder._prepare(900, 500)
        self.assertEqual({least for *_, least in finder.patches}, {collect.BORROWED})

    def test_not_on_the_screen(self):
        self.app.add_file("event/bauble", self.data(self.small))
        self.assertEqual(self.look_at(self.shop)["found"], [])

    def test_never_taps_before_it_is_ready(self):
        self.app.add_file("shop/new", self.data(self.small))
        dev = FakeDevice(self.in_game(32))
        path = macros.FOLDER / "test.json"
        path.write_text(json.dumps({"enabled": True, "steps": [{"tap": "shop/new"}]}))
        macros.Macro(path, dev, {}, dev.log, {}).tick()
        self.assertEqual(dev.sent, [])
        self.assertIn("not ready", dev.lines[0])

    def test_refuses(self):
        plain, huge = np.full((40, 40, 4), 255, np.uint8), np.zeros((900, 900, 3), np.uint8)
        good = self.data(self.small)
        for name, data in (("a/b", "nonsense!"), ("a/b", ""), ("a/b", self.data(plain)), ("a/b", self.data(huge)),
                           ("a/b", self.data(np.zeros((40, 40, 4), np.uint8))), ("never/b", good),
                           ("../b", good), ("shop/claim", good)):
            with self.assertRaises(config.ConfigError):
                self.app.add_file(name, data)
        self.assertFalse((vision.TEMPLATES / "a").exists())


class ArrangeTest(FolderTest):
    """The order of the pictures, as the user drags them."""

    def setUp(self):
        super().setUp()
        for name in ("shop/buy", "main/menu", "never/gem"):
            self.image(name, self.button)
        self.app = studio.Studio()

    def names(self):
        return [p["name"] for p in self.app.state()["pictures"]]

    def test_order(self):
        self.assertEqual(self.names(), ["never/gem", "main/menu", "shop/buy", "shop/claim", "shop/title"])
        self.app.move_picture("shop/title", "shop", before="buy")
        self.app.move_section("shop", before="main")
        self.assertEqual(self.names(), ["never/gem", "shop/title", "shop/buy", "shop/claim", "main/menu"])
        self.image("shop/another", self.button)  # new ones come last
        self.app.rename_picture("shop/title", "shop/name")
        self.assertEqual(self.names()[1:5], ["shop/name", "shop/buy", "shop/claim", "shop/another"])

    def test_to_another_section(self):
        self.app.save_macro("m", {"when": "shop/title", "steps": [{"tap": "shop/claim"}]})
        self.assertEqual(self.app.move_picture("shop/claim", "main", before="menu"),
                         {"name": "main/claim"})
        self.assertEqual(self.names()[1:3], ["main/claim", "main/menu"])
        self.assertEqual(config.read_json(macros.FOLDER / "m.json")["steps"], [{"tap": "main/claim"}])
        self.image("shop/menu", self.button)
        for name, section in (("shop/menu", "main"), ("shop/buy", "never"), ("never/gem", "shop"),
                              ("shop/buy", "../x"), ("shop/none", "main")):
            with self.assertRaises(config.ConfigError):
                self.app.move_picture(name, section)
        self.assertIn("never/gem", self.names())

    def test_closed_and_broken_file(self):
        self.app.fold_sections(["shop", "main"], True)
        self.app.fold_sections(["main"], False)
        self.assertEqual(self.app.state()["closed"], ["shop"])
        for text in ("nonsense", "[1]", '{"pictures": 3}'):
            (vision.TEMPLATES / "order.json").write_text(text)
            self.assertEqual(len(self.names()), 5)


class CollectorTest(FolderTest):
    AREA = [0.1, 0.2, 0.9, 0.9]

    def flake(self, angle):
        img = np.full((60, 60, 3), 90, np.uint8)
        for turn in range(0, 180, 45):
            a = np.radians(turn + angle)
            dx, dy = int(26 * np.cos(a)), int(26 * np.sin(a))
            colour = (240, 240, 240) if turn % 90 == 0 else (200, 120, 60)
            cv2.line(img, (30 - dx, 30 - dy), (30 + dx, 30 + dy), colour, 7)
        return img

    def collector(self, dev, **what):
        path = macros.FOLDER / "ores.json"
        path.write_text(json.dumps({"enabled": True, "when": "shop/title",
                                    "collect": {"area": self.AREA, **what}}))
        return macros.load_macros(dev, {"features": {}}, dev.lines.append)[0]

    def test_ores_only_in_the_area_and_on_the_screen(self):
        ore = icon(GREEN, 3)
        self.image("ores/a", ore)
        things = (ore, 100, 300), (ore, 300, 500), (ore, 100, 850)  # the last is outside
        dev = FakeDevice(screen((self.title, 200, 20), *things))
        self.collector(dev, still="ores/a").tick()
        self.assertEqual(len(dev.sent), 2)
        for x, y in ((124, 324), (324, 524)):
            self.assertTrue(any(abs(s[0] - x) < 5 and abs(s[1] - y) < 5 for s in dev.sent))
        dev = FakeDevice(screen(*things))  # another screen
        self.collector(dev, still="ores/a").tick()
        self.assertEqual(dev.sent, [])

    def test_never_goes_for_ores_too(self):
        ore, gem = icon(GREEN, 3), icon(RED, 5, 24)
        self.image("ores/a", ore)
        self.image("never/gem", gem)
        dev = FakeDevice(screen((self.title, 200, 20), (ore, 100, 300), (gem, 115, 340)))
        self.collector(dev, still="ores/a").tick()
        self.assertEqual(dev.sent, [])

    def test_falling_and_spinning(self):
        self.image("ores/flake", self.flake(0))
        dev = FakeDevice(screen())
        bot = self.collector(dev, falling="ores/flake")
        at = [screen((self.title, 200, 20), (self.flake(10 + 20 * n), 200, 250 + 60 * n))
              for n in range(3)]
        self.assertEqual(bot.falling_ones(at[0], 10.0), [])  # one look says nothing yet
        x, y, side, fall = bot.falling_ones(at[1], 10.5)[0]
        self.assertTrue(abs(x - 230) < 8 and abs(y - 340) < 8 and 100 < fall < 140, (x, y, fall))
        self.assertEqual(bot.falling_ones(at[1], 11.0), [])  # it stays put, so not falling

    def star_screen(self, x, y, angle):
        """The screen with a star that has its middle there."""
        img = screen((self.title, 200, 20))
        star = pretend.drawing_star(70)
        turned = cv2.warpAffine(star, cv2.getRotationMatrix2D((35, 35), angle, 1), (70, 70), flags=cv2.INTER_NEAREST)
        shown = turned[:, :, 3] > 0
        img[y - 35:y + 35, x - 35:x + 35][shown] = turned[:, :, :3][shown]
        return img

    def test_finds_a_star_at_every_angle(self):
        self.image("ores/star", pretend.drawing_star(70))
        bot = self.collector(FakeDevice(screen()), flying="ores/star")
        for angle in range(0, 360, 17):
            found = bot.flyers.find(self.star_screen(250, 400, angle), (50, 180, 450, 810), 0.5)
            self.assertEqual(len(found), 1, angle)
            self.assertLess(abs(found[0][0] - 250) + abs(found[0][1] - 400), 12, angle)

    def test_stars_fly_any_way(self):
        self.image("ores/star", pretend.drawing_star(70))
        bot = self.collector(FakeDevice(screen()), flying="ores/star")
        for way in range(0, 360, 45):
            bot.start()
            dx, dy = 150 * np.cos(np.radians(way)), 150 * np.sin(np.radians(way))  # in a second
            seen = [bot.flying_ones(self.star_screen(int(250 + dx * t), int(450 + dy * t), way + 190 * t), 10 + t)
                    for t in (0, 0.5, 0.9)]
            self.assertEqual(seen[:2], [[], []])  # two looks say nothing yet
            (x, y, side, down), = seen[2]
            self.assertLess(abs(x - 250 - dx * 0.9) + abs(y - 450 - dy * 0.9), 14, way)
            self.assertLess(abs(side - dx) + abs(down - dy), 30, way)

    def test_only_what_really_flies(self):
        self.image("ores/star", pretend.drawing_star(70))
        bot = self.collector(FakeDevice(screen()), flying="ores/star")
        for places in ([(250, 450)] * 4, [(100, 300), (400, 700), (120, 720), (380, 320)]):  # stays put, jumps about
            bot.start()
            for n, (x, y) in enumerate(places):
                self.assertEqual(bot.flying_ones(self.star_screen(x, y, 40 * n), 10 + n * 0.4), [], places)

    def test_mistakes(self):
        dev = FakeDevice(screen())
        for what in ({"still": []}, {"still": "shop/claim", "area": [0, 0, 2, 1]},
                     {"stil": "shop/claim"}):
            with self.assertRaises(IndexError):
                self.collector(dev, **what)
        self.assertIn('did you mean "still"', dev.lines[-1])


class StudioTest(FolderTest):
    """What the window does with the files."""

    def setUp(self):
        FolderTest.setUp(self)  # ShareTest uses this too
        for target, name, path in ((config, "LOCAL", "local.json"), (studio, "TRASH", "trash")):
            patch = mock.patch.object(target, name, self.root / path)
            patch.start()
            self.addCleanup(patch.stop)
        self.studio = studio.Studio()
        self.data = {"when": "shop/title", "every": 60, "steps": [{"tap": "shop/claim"}]}

    def saved(self, name):
        return config.read_json(macros.FOLDER / f"{name}.json")

    def test_says_its_version(self):  # people are asked for it when they tell about a problem
        self.assertRegex(self.studio.state()["version"], r"^\d+\.\d+\.\d+(-beta\.\d+)?$")

    def test_save_change_and_rename_a_macro(self):
        self.studio.save_macro("daily", self.data)
        self.assertFalse(self.saved("daily")["enabled"])  # new ones never start by themselves
        self.studio.switch("daily", True)
        self.studio.save_macro("child", {**self.data, "under": "daily"})
        self.studio.save_macro("reward", self.data, old="daily")
        self.assertFalse((macros.FOLDER / "daily.json").exists())
        self.assertEqual(self.saved("child")["under"], "reward")
        self.assertTrue(next(i for i in self.studio.state()["items"]
                             if i["name"] == "reward")["enabled"])

    def test_refuses_unsafe_or_wrong_macros(self):
        self.studio.save_macro("daily", self.data)
        for name, data in (("daily", self.data), ("../x", self.data), ("never", self.data),
                           ("a", {**self.data, "every": 0}),
                           ("a", {"steps": self.data["steps"]}),
                           ("a", {**self.data, "steps": [{"tap": "shop/nothing"}]})):
            with self.assertRaises(config.ConfigError):
                self.studio.save_macro(name, data)
        self.assertEqual([p.stem for p in macros.FOLDER.glob("*")], ["daily"])

    def test_room_for_repeats(self):
        self.data["steps"][0]["repeat"] = 25
        self.studio.save_macro("daily", self.data)
        self.assertEqual(self.saved("daily")["max_taps"], 25)

    def test_delete_and_undo(self):
        self.studio.save_macro("daily", self.data)
        self.studio.switch("daily", True)
        key = self.studio.delete_macro("daily")["undo"]
        self.studio.save_macro("daily", self.data)  # must not inherit the old switch
        self.assertFalse(next(i for i in self.studio.state()["items"]
                              if i["name"] == "daily")["enabled"])
        with self.assertRaises(config.ConfigError):
            self.studio.undo(key)
        self.studio.delete_macro("daily")
        self.studio.undo(key)
        self.assertEqual(self.saved("daily")["steps"], self.data["steps"])

    def test_rename_a_picture_everywhere(self):
        steps = [{"tap": ["shop/claim", "shop/title"], "note": "shop/claim"}]
        self.studio.save_macro("daily", {**self.data, "steps": steps})
        self.studio.rename_picture("shop/claim", "shop/get")
        self.assertEqual(self.saved("daily")["steps"],
                         [{"tap": ["shop/get", "shop/title"], "note": "shop/claim"}])
        self.studio.save_macro("all", {**self.data, "steps": [{"tap": "shop/g*"}]})
        with self.assertRaises(config.ConfigError):
            self.studio.rename_picture("shop/get", "shop/claim")
        with self.assertRaises(config.ConfigError):
            self.studio.rename_picture("shop/get", "never/get")

    def test_replace_keeps_settings(self):
        self.studio._use(studio.Shots([self.shop]), [0])
        self.studio.set_picture("shop/claim", {"threshold": 0.7, "blocks": None})
        with self.assertRaises(config.ConfigError):
            self.studio.save_picture("shop/claim", 0, [100, 600, 48, 48])
        self.studio.save_picture("shop/claim", 0, [100, 600, 48, 48], replace=True)
        info = vision.load("shop/claim")[0].info
        self.assertEqual((info["threshold"], info["screen"]), (0.7, [500, 900]))

    def test_inspect_warns_about_look_alikes(self):
        two = screen((self.button, 100, 600), (self.button, 300, 600))
        self.studio._use(studio.Shots([two, self.shop]), [0, 1])
        answer = self.studio.inspect(0, [100, 600, 48, 48], anywhere=True)
        self.assertEqual((len(answer["places"]), answer["seen"], answer["looked"]), (2, 2, 2))

    def test_trying_a_macro_on_a_recording(self):
        shut = screen((self.button, 100, 600))
        self.studio._use(studio.Shots([shut, self.shop]), [0, 1])
        good = self.studio.test("x", self.data)["results"]
        self.assertEqual([(r["step"], r["ok"], r["shot"]) for r in good],
                         [(None, True, 1), (0, True, 1)])
        self.assertEqual(good[1]["point"], [124, 624])
        self.data["steps"][0]["then_gone"] = "shop/claim"
        self.assertFalse(self.studio.test("x", self.data)["results"][-1]["ok"])

    def test_trying_goes_on_where_the_shop_is_open(self):
        """The scroll must not be judged by the picture of the tap, but once the shop is open."""
        opener = icon(RED, 8)
        self.image("shop/open", opener)
        main, shop = screen((opener, 300, 700)), screen((self.title, 200, 20), (opener, 300, 700))
        self.studio._use(studio.Shots([main, main, shop, shop, self.shop]), [0, 1, 2, 3, 4])
        same = {"if": "shop/title", "unless": "shop/claim", "repeat": 5}
        answer = self.studio.test("daily", {"every": 60, "when": "shop/open", "steps": [
            {"tap": "shop/open", "unless": "shop/title", "then_see": "shop/title"},
            {"swipe": [0.5, 0.7, 0.5, 0.4], **same}, {"tap": "shop/claim"}]})
        self.assertEqual([r["text"] for r in answer["results"]][1:],
                         ["Taps in picture 1", "Scrolls until picture 5", "Taps in picture 5"])

    def test_only_the_window_itself_may_ask(self):
        window = server.Window(self.studio)
        threading.Thread(target=window.serve_forever, daemon=True).start()
        self.addCleanup(window.server_close)
        self.addCleanup(window.shutdown)
        base = f"http://127.0.0.1:{window.port}"
        cookie = f"obelisk{window.port}={window.key}"

        def ask(path, body=None, **headers):
            request = urllib.request.Request(base + path, body, {
                k.replace("_", "-"): v for k, v in headers.items()})
            try:
                with urllib.request.urlopen(request, timeout=5) as answer:
                    return answer.status
            except urllib.error.HTTPError as error:
                return error.code

        kind = "application/json"
        self.assertEqual(ask("/", Cookie=cookie), 200)
        self.assertEqual(ask("/"), 403)
        self.assertEqual(ask("/?key=wrong"), 403)
        self.assertEqual(ask("/", Cookie=cookie, Host="evil.example"), 403)
        self.assertEqual(ask("/api/state", b"{}", Content_Type=kind), 403)
        self.assertEqual(ask("/api/state", b"{}", Content_Type="text/plain", Cookie=cookie), 403)
        self.assertEqual(ask("/api/state", b"{}", Content_Type=kind, Cookie=cookie), 200)
        self.assertEqual(ask("/api/_shot", b"{}", Content_Type=kind, Cookie=cookie), 404)
        for path in ("/../server.py", "/%2e%2e/server.py", "/picture/../../config",
                     "/picture/%2e%2e/config"):
            self.assertEqual(ask(path, Cookie=cookie), 404)


class ShareTest(FolderTest):
    """Export and import, copies, and the switch for all."""

    saved = StudioTest.saved

    def setUp(self):
        StudioTest.setUp(self)
        self.image("main/open", icon(RED, 2), screen=[500, 900])
        self.image("main/unused", icon(RED, 4))
        self.image("never/price", icon(RED, 5))
        self.studio.save_macro("open_shop", {"when": "main/open", "steps": [{"tap": "main/open"}]})
        self.studio.save_macro("daily", {**self.data, "steps": [{"run": "open_shop"}, {"tap": "shop/cl*"}]})
        self.studio.save_macro("other", self.data)

    def elsewhere(self):
        """The rest of the test is on a computer with nothing on it."""
        for target, name in ((vision, "TEMPLATES"), (macros, "FOLDER")):
            path = self.root / "elsewhere" / name
            path.mkdir(parents=True)
            patch = mock.patch.object(target, name, path)
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def packed(**files):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as package:
            for name, content in files.items():
                package.writestr(name, content if isinstance(content, (bytes, str)) else json.dumps(content))
        return base64.b64encode(out.getvalue()).decode()

    def test_export_takes_what_it_needs(self):
        look = self.studio.share_look(["daily"])
        self.assertEqual(look["macros"], ["daily", "open_shop"])
        self.assertEqual(look["pictures"], ["main/open", "never/price", "shop/claim", "shop/title"])
        self.assertEqual(look["missing"], [])
        self.assertIn("main/unused", self.studio.share_look()["pictures"])
        (vision.TEMPLATES / "shop/title.png").unlink()
        self.assertEqual(self.studio.share_look(["daily"])["missing"], ["shop/title"])
        with self.assertRaises(config.ConfigError):
            self.studio.share([])

    def test_export_takes_what_is_inside_a_menu(self):
        self.studio.save_macro("event", {**self.data, "screen": "shop/title"})
        self.studio.save_macro("shelf", {**self.data, "under": "event", "steps": [{"run": "open_shop"}]})
        self.studio.save_macro("box", {**self.data, "under": "event"})
        look = self.studio.share_look(["event"])
        self.assertEqual(look["macros"], ["event", "box", "shelf", "open_shop"])
        self.assertEqual(look["inside"], ["box", "shelf"])
        self.assertIn("main/open", look["pictures"])
        look = self.studio.share_look(["event"], inside=False)
        self.assertEqual((look["macros"], look["inside"]), (["event"], ["box", "shelf"]))
        # The other way round only the menu comes along, not everything else that is in it.
        look = self.studio.share_look(["box"])
        self.assertEqual((look["macros"], look["inside"]), (["box", "event"], []))
        for inside, there in ((True, ["box", "event", "open_shop", "shelf"]), (False, ["event"])):
            found = self.studio.import_look(self.studio.share(["event"], inside)["data"])
            self.assertEqual(sorted(m["name"] for m in found["macros"]), there)

    def test_there_and_back(self):
        self.studio.switch("daily", True)
        before = {n: self.saved(n) for n in ("daily", "open_shop", "other")}
        file = self.studio.share()
        self.assertRegex(file["name"], "everything.*zip")
        look = self.studio.import_look(file["data"])
        self.assertEqual({t["state"] for t in look["macros"] + look["pictures"]}, {"same"})
        self.elsewhere()
        done = self.studio.import_file(file["data"])
        self.assertEqual((sorted(done["macros"]), done["left_out"]), (sorted(before), {}))
        self.assertEqual({n: self.saved(n) for n in before}, before)
        self.assertEqual(vision.load("main/open")[0].info, {"screen": [500, 900]})
        self.assertFalse(any(i["enabled"] for i in self.studio.state()["items"]))
        self.studio.undo(done["undo"])
        self.assertEqual((self.studio.state()["items"], self.studio.state()["pictures"]), ([], []))

    def test_never_changes_yours_unless_asked(self):
        file = self.studio.share(["daily"])["data"]
        self.studio.save_macro("open_shop", {"when": "main/open", "steps": [{"wait": 1}]}, "open_shop")
        self.studio.save_macro("daily", self.data, "daily")
        self.image("shop/claim", icon(BLUE, 9))
        self.studio.switch("daily", True)
        mine = [self.saved("daily"), self.saved("open_shop"), (vision.TEMPLATES / "shop/claim.png").read_bytes()]

        def now():
            return [self.saved("daily"), self.saved("open_shop"),
                    (vision.TEMPLATES / "shop/claim.png").read_bytes()]
        self.studio.import_file(file)
        self.assertEqual(now(), mine)

        both = self.studio.import_file(file, {"macros": {"daily": "both", "open_shop": "both"}})
        self.assertEqual(now(), mine)
        self.assertEqual(sorted(both["macros"]), ["daily_2", "open_shop_2"])
        self.assertEqual(self.saved("daily_2")["steps"][0], {"run": "open_shop_2"})
        self.studio.undo(both["undo"])
        self.assertFalse((macros.FOLDER / "daily_2.json").exists())

        done = self.studio.import_file(file, {"macros": {"daily": "new"}, "pictures": {"shop/claim": "new"}})
        self.assertNotEqual(now()[0], mine[0])
        self.assertEqual(now()[1], mine[1])
        self.assertNotEqual(now()[2], mine[2])
        on = {i["name"]: i["enabled"] for i in self.studio.state()["items"]}
        self.assertFalse(on["daily"])  # the switch was for the old one
        self.studio.undo(done["undo"])
        self.assertEqual(now(), mine)
        self.assertTrue({i["name"]: i["enabled"] for i in self.studio.state()["items"]}["daily"])

    def test_leaves_out_what_cannot_work(self):
        self.studio.switch("other", True)
        mine = self.saved("other")
        good = {"when": "shop/title", "steps": [{"tap": "shop/claim"}]}
        done = self.studio.import_file(self.packed(**{
            "macros/good.json": {**good, "enabled": True}, "macros/other.json": {**good, "tapp": 1},
            "macros/runs.json": {**good, "steps": [{"run": "gone"}]},
            "macros/runs_it.json": {**good, "steps": [{"run": "runs"}]},
            "macros/blind.json": {"steps": [{"tap": "shop/claim"}]},
            "macros/odd.json": {**good, "every": "x"}}), {"macros": {"other": "new"}})
        self.assertEqual(done["macros"], ["good"])
        self.assertEqual(set(done["left_out"]), {"other", "runs", "runs_it", "blind", "odd"})
        self.assertFalse(self.saved("good")["enabled"])
        self.assertEqual(self.saved("other"), mine)
        self.studio.undo(done["undo"])
        self.assertEqual(self.saved("other"), mine)
        on = {i["name"]: i["enabled"] for i in self.studio.state()["items"]}
        self.assertEqual(on, {"daily": False, "open_shop": False, "other": True})

    def test_refuses_bad_files(self):
        png = (vision.TEMPLATES / "shop/claim.png").read_bytes()
        before = sorted(p for p in self.root.rglob("*") if p.is_file())
        for files in ({}, {"../macros/x.json": {}}, {"macros/../../x.json": {}}, {"templates/a/../../x.png": png},
                      {"macros/x.json": "{"}, {"macros/x.json": []}, {"macros/x.json": {"steps": [1]}},
                      {"macros/x.json": {"steps": [{"run": []}]}}, {"macros/never.json": {}},
                      {"macros/x.json": {}, "macros/X.json": {}}, {"templates/a/b.png": b"MZ"},
                      {"templates/a/b.png": png, "templates/a/b.json": {"screen": "big"}},
                      {"templates/a/b.png": png, "templates/a/b.json": {"what": 1}}):
            with self.assertRaises(config.ConfigError, msg=files):
                self.studio.import_file(self.packed(**files))
        for data in ("", "hello", base64.b64encode(b"PK\x03\x04 nonsense").decode()):
            with self.assertRaises(config.ConfigError):
                self.studio.import_look(data)
        with mock.patch.object(share, "MOST_BYTES", 10), self.assertRaisesRegex(config.ConfigError, "too big"):
            self.studio.import_look(self.packed(**{"macros/x.json": self.data}))
        self.assertEqual(sorted(p for p in self.root.rglob("*") if p.is_file()), before)

    def test_duplicate(self):
        self.studio.switch("daily", True)
        self.assertEqual(self.studio.duplicate("daily"), {"name": "daily_2"})
        self.assertEqual(self.studio.duplicate("daily_2"), {"name": "daily_3"})
        self.assertEqual(self.saved("daily_3"), self.saved("daily"))
        on = {i["name"]: i["enabled"] for i in self.studio.state()["items"]}
        self.assertEqual([n for n in on if on[n]], ["daily"])
        with self.assertRaises(config.ConfigError):
            self.studio.duplicate("nothing")

    def test_switch_all_off(self):
        self.studio.switch("daily", True)
        self.studio.switch("other", True)
        self.assertEqual(self.studio.switch_all_off(), {"names": ["daily", "other"]})
        self.assertFalse(any(i["enabled"] for i in self.studio.state()["items"]))
        self.assertEqual(self.studio.switch_all_off(), {"names": []})


class FinderTest(FolderTest):
    """Finding icons in a recording."""

    def setUp(self):
        super().setUp()
        self.field = np.full((900, 500, 3), (150, 90, 110), np.uint8)
        self.ore, self.gem = self.outlined(icon(GREEN, 3, 34)), self.outlined(icon(RED, 5, 34))

    @staticmethod
    def outlined(img):
        return cv2.copyMakeBorder(img, 3, 3, 3, 3, cv2.BORDER_CONSTANT, value=(10, 10, 10))

    def put(self, *things):
        img = self.field.copy()
        for piece, x, y in things:
            img[y:y + piece.shape[0], x:x + piece.shape[1]] = piece
        return img

    def search(self, frames, step=0.6):
        return finder.find(studio.Shots(frames), [n * step for n in range(len(frames))],
                           list(vision.load_all(print)))

    def test_groups_what_is_the_same(self):
        frame = self.put((self.ore, 100, 300), (self.ore, 100, 500), (self.gem, 300, 400))
        found = self.search([frame] * 3)
        self.assertEqual(sorted((i.kind, i.count, i.known) for i in found),
                         [("still", 1, None), ("still", 2, None)])

    def test_ignores_what_is_gone_at_once(self):
        empty, flash = self.put(), self.put((self.ore, 100, 300))
        self.assertEqual(self.search([empty, flash, empty, empty]), [])

    def test_knows_pictures_and_protects_prices(self):
        self.image("ores/green", self.ore)
        self.image("never/price", self.gem[8:32, 8:32])
        found = self.search([self.put((self.ore, 100, 300), (self.gem, 300, 400))])
        self.assertEqual(sorted(i.known for i in found), ["never/price", "ores/green"])

    def test_falling_at_different_screenshot_speeds(self):
        for step, speed in ((0.2, 90), (0.6, 90), (0.5, 120)):
            frames = [self.put((self.gem, 300, 450), (self.ore, 100 + n % 2 * 4,
                                                      100 + int(n * step * speed)))
                      for n in range(round(4 / step))]
            found = self.search(frames, step)
            self.assertEqual([i.kind for i in found], ["falling", "still"], (step, speed))
            self.assertTrue(finder.alike(found[0].look, finder._look(self.ore, (0, 0, 40, 40))))

    def test_other_background_is_the_same_but_gold_is_not(self):
        gold = self.outlined(icon((40, 170, 210), 3, 34))
        self.image("ores/green", self.ore)
        flower = np.full((60, 60, 3), (170, 60, 150), np.uint8)
        frame = self.put((self.ore, 100, 300), (flower, 290, 290), (self.ore, 300, 300),
                         (gold, 100, 600))
        found = self.search([frame] * 3)
        self.assertEqual(sorted((i.count, i.known or "") for i in found),
                         [(1, ""), (2, "ores/green")])

    def test_scenery_without_an_outline(self):
        flower = icon((170, 60, 150), 4, 40)
        self.assertEqual(self.search([self.put((flower, 100, 300))] * 3), [])

    def test_wide_screen(self):
        """On a wide emulator window the game goes by the height, so things are small."""
        small = [self.outlined(icon(c, n, 34)) for c, n in ((GREEN, 3), (RED, 5))]
        img = np.full((1350, 2400, 3), (150, 90, 110), np.uint8)
        for piece, x, y in ((small[0], 800, 300), (small[1], 1500, 800)):
            img[y:y + 40, x:x + 40] = piece
        self.assertEqual(len(self.search([img] * 3)), 2)
        boxes, best = pointer.boxes(img, 820, 320)
        self.assertGreater(pointer.overlap(boxes[best], (800, 300, 40, 40)), 0.7)

    def test_saves_all_or_nothing(self):
        app = studio.Studio()
        app._use(studio.Shots([self.put((self.ore, 100, 300), (self.gem, 300, 400))]), [0])
        found = app.find_icons()
        icons = [{"name": f"event/i{n}", "shot": i["shot"], "box": i["box"]}
                 for n, i in enumerate(found["icons"])]
        self.assertEqual(len(icons), 2)
        for wrong in ({**icons[1], "name": icons[0]["name"]}, {**icons[1], "name": "../x"},
                      {**icons[1], "box": [5, 700, 50, 50]}):
            with self.assertRaises(config.ConfigError):
                app.save_icons(found["id"], [icons[0], wrong])
        with self.assertRaises(config.ConfigError):
            app.save_icons(found["id"] - 1, icons)
        self.assertFalse((vision.TEMPLATES / "event").exists())
        app.save_icons(found["id"], icons)
        self.assertTrue(all(i["known"] for i in app.find_icons()["icons"]))


class PointerTest(FolderTest):
    """One click, and the box around the thing."""

    def setUp(self):
        super().setUp()
        self.screen = np.full((1600, 720, 3), (120, 150, 170), np.uint8)
        # A button with a picture and a text in it.
        cv2.rectangle(self.screen, (300, 400), (419, 479), (10, 10, 10), -1)
        cv2.rectangle(self.screen, (304, 404), (415, 475), (40, 170, 40), -1)
        cv2.circle(self.screen, (330, 440), 14, (20, 20, 220), -1)
        cv2.putText(self.screen, "Go", (355, 450), 0, 1, (255, 255, 255), 2)

    def assertBox(self, box, wanted):
        self.assertGreater(pointer.overlap(box, wanted), 0.8, box)

    def test_button_from_its_text_picture_or_side(self):
        for x, y in ((370, 440), (330, 440), (310, 470)):
            boxes, best = pointer.boxes(self.screen, x, y)
            self.assertTrue(any(pointer.overlap(b, (300, 400, 120, 80)) > 0.8 for b in boxes))
            self.assertEqual(boxes, sorted(boxes, key=lambda b: b[2] * b[3]))
        self.assertBox(boxes[best], (300, 400, 120, 80))

    def test_same_on_other_screen_sizes(self):
        for scale in (0.75, 1.5, 2):
            img = cv2.resize(self.screen, None, fx=scale, fy=scale)
            boxes, best = pointer.boxes(img, 310 * scale, 470 * scale)
            self.assertBox(boxes[best], [v * scale for v in (300, 400, 120, 80)])

    def test_click_just_beside_it(self):
        boxes, best = pointer.boxes(self.screen, 360, 390)
        self.assertTrue(any(pointer.overlap(b, (300, 400, 120, 80)) > 0.8 for b in boxes))
        self.assertEqual(pointer.boxes(self.screen, 360, 300), ([], None))

    def test_corners_and_empty_places(self):
        height, width = self.screen.shape[:2]
        for x, y in ((0, 0), (width - 1, height - 1), (100, 1000)):
            boxes, best = pointer.boxes(self.screen, x, y)
            self.assertEqual(best is None, not boxes)

    def test_request_refuses_places_outside(self):
        app = studio.Studio()
        with self.assertRaises(config.ConfigError):
            app.point(0, 1, 1)
        app._use(studio.Shots([self.screen]), [0])
        found = app.point(0, 310, 470)
        self.assertBox(found["boxes"][found["best"]], (300, 400, 120, 80))
        json.dumps(found)
        for x, y in ((-1, 5), (720, 5), (5, 1600)):
            with self.assertRaises(config.ConfigError):
                app.point(0, x, y)


class MenuTest(FolderTest):
    """Macros inside a menu only run while it is open."""

    def setUp(self):
        super().setUp()
        self.inside = icon(RED, 9)
        self.image("menu/inside", self.inside)
        patch = mock.patch.object(config, "LOCAL", self.root / "local.json")
        patch.start()
        self.addCleanup(patch.stop)
        self.app = studio.Studio()
        self.app.save_macro("menu", {"every": 3, "screen": "menu/inside", "steps": []})
        self.child = {"every": 1, "under": "menu", "steps": [{"tap": "shop/claim"}]}

    def load(self, dev, name):
        found = macros.load_macros(dev, {"features": {}}, dev.lines.append)
        self.assertEqual(dev.lines, [])
        return next(m for m in found if m.name == name)

    def test_only_runs_inside(self):
        self.app.save_macro("child", self.child)  # needs no screen of its own
        for things, taps in (([(self.inside, 200, 20)], 1), ([], 0)):
            dev = FakeDevice(screen((self.button, 100, 600), *things))
            self.load(dev, "child").tick()
            self.assertEqual(len(dev.sent), taps)

    def test_collector_and_scroll_inside(self):
        self.app.save_macro("ores", {"every": 1, "under": "menu", "collect": {
            "area": [0, 0.2, 1, 1], "still": "shop/claim"}})
        self.app.save_macro("scroll", {**self.child, "steps": [{"swipe": [0.5, 0.7, 0.5, 0.4]}]})
        for things, taps in (([(self.inside, 200, 20)], 1), ([], 0)):
            for name in ("ores", "scroll"):
                dev = FakeDevice(screen((self.button, 100, 600), *things))
                self.load(dev, name).tick()
                self.assertEqual(len(dev.sent), taps, name)

    def test_menu_keeps_its_screen_while_used(self):
        self.app.save_macro("child", self.child)
        with self.assertRaisesRegex(config.ConfigError, "child is inside it"):
            self.app.save_macro("menu", self.child | {"under": None, "when": "shop/title"}, "menu")
        with self.assertRaises(config.ConfigError):
            self.app.delete_macro("menu")
        self.app.save_macro("other", {"every": 3, "screen": "menu/inside", "steps": []}, "menu")
        self.assertEqual(config.read_json(macros.FOLDER / "child.json")["under"], "other")
        self.app.rename_picture("menu/inside", "menu/new")
        self.assertEqual(config.read_json(macros.FOLDER / "other.json")["screen"], "menu/new")


class ScrollTest(FolderTest):
    """A list that really moves."""

    class List(FakeDevice):
        def __init__(self, length, *things, title=None, ignore=()):
            super().__init__(None)
            self.long = np.random.default_rng(2).integers(60, 160, (length // 20, 25, 3), np.uint8)
            self.long = cv2.resize(self.long, (500, length), interpolation=cv2.INTER_NEAREST)
            for piece, x, y in things:
                self.long[y:y + piece.shape[0], x:x + piece.shape[1]] = piece
            self.title, self.ignore, self.at = title, list(ignore), 0

        def screen(self):
            img = np.full((900, 500, 3), 90, np.uint8)
            img[100:800] = self.long[self.at:self.at + 700]
            if self.title is not None:
                img[20:68, 200:248] = self.title
            return img

        def _run(self, *args):
            x1, y1, x2, y2 = (int(n) for n in args[3:7])
            self.sent.append((x1, y1, x2, y2))
            if len(self.sent) not in self.ignore:
                self.at = int(np.clip(self.at + y1 - y2, 0, len(self.long) - 700))

    def run_on(self, dev, place="shop/title"):
        same = {"if": place, "unless": "shop/claim", "wait": 0.01}
        data = {"every": 1, "when": "shop/title", "max_taps": 30, "steps": [
            {"swipe": [0.5, 0.25, 0.5, 0.95], "repeat": 5, **same},
            {"swipe": [0.5, 0.8, 0.5, 0.05], "repeat": 6, **same}, {"tap": "shop/claim"}]}
        path = macros.FOLDER / "scroll.json"
        path.write_text(json.dumps(data))
        macros.Macro(path, dev, {}, dev.log, {}).tick()
        return dev.sent, "\n".join(dev.lines)

    def test_finds_it_even_if_a_swipe_is_missed(self):
        for ignore in ((), (5,)):
            dev = self.List(2400, (self.button, 100, 2000), title=self.title, ignore=ignore)
            sent, _ = self.run_on(dev)
            self.assertEqual(sent[-1][:2], sent[-1][2:])  # a tap
            self.assertEqual(sum(s[3] > s[1] for s in sent), 2)  # was at the top already

    def test_looks_once_for_each_swipe(self):
        dev = self.List(4000, (self.button, 100, 3800), title=self.title)
        looks = []
        real = dev.screen
        dev.screen = lambda: looks.append(len(dev.sent)) or real()
        sent, _ = self.run_on(dev)
        swipes = len(sent) - 1  # the last one is the tap
        self.assertGreater(swipes, 4)
        for n in range(3, swipes):
            self.assertEqual(looks.count(n), 1)

    def test_holds_at_the_end_of_a_swipe(self):
        dev, sent = FakeDevice(None), []
        dev._run = lambda *args: sent.append(args) or b""
        dev.tap_display = "2"
        dev.swipe(10, 800, 10, 100, 400, 1.5)
        script = sent[0][1]
        self.assertEqual(len(sent), 1)  # all in one, so the finger cannot stay down
        self.assertIn("input -d 2 motionevent DOWN 10 800;", script)
        self.assertIn("MOVE 10 100; sleep 1.5; input -d 2 motionevent UP 10 100", script)

    def test_swipes_slowly_where_it_cannot_hold(self):
        def fails(*args):
            raise RuntimeError("adb: Error: Unknown command: motionevent")

        for old in (lambda *args: b"Error: Unknown command: motionevent", fails):
            dev, sent = FakeDevice(None), []
            dev._run = lambda *args: old() if "motionevent" in args[1] else sent.append(args)
            dev.swipe(10, 800, 10, 100, 400, 1.5)
            self.assertEqual(sent, [("shell", "input", "swipe", "10", "800", "10", "100", "1900")])

    def test_refuses_a_strange_hold(self):
        for hold in (9, -1, "1; reboot", True, float("nan")):
            path = macros.FOLDER / "bad.json"
            path.write_text(json.dumps({"when": "shop/title", "steps": [{"swipe": [0.5, 0.8, 0.5, 0.1], "hold": hold}]}))
            with self.assertRaises(config.ConfigError):
                macros.Macro(path, FakeDevice(None), {}, print, {})

    def test_stops_at_the_end(self):
        sent, log = self.run_on(self.List(1200, title=self.title))
        self.assertLess(len(sent), 9)
        self.assertIn("no shop/claim to tap", log)

    def test_says_when_its_place_went_away(self):
        self.image("shop/row", self.title)
        dev = self.List(2400, (self.button, 100, 2000), (icon(RED, 4), 300, 30), title=self.title)
        self.image("shop/row", icon(RED, 4))
        _, log = self.run_on(dev, "shop/row")
        self.assertIn("went out of view", log)


class LogTest(FolderTest):
    """What the window shows while the bot runs: the banner, the log, and the details."""

    write, flow = RunTest.write, RunTest.flow

    def setUp(self):
        super().setUp()
        self.image("main/open", icon(RED, 9))
        self.main = screen((icon(RED, 9), 300, 300))
        self.empty = screen((self.title, 200, 20))

    def important(self, dev):
        return [line for line in dev.lines if not isinstance(line, Detail)]

    def watch(self, dev):
        """What the banner said at each tap."""
        shown, run = [], dev._run

        def tap(*args):
            shown.append(dev.now)
            return run(*args)
        dev._run = tap
        return shown

    def test_banner_and_steps(self):
        dev = FakeDevice(self.main, self.shop, self.empty)
        flow, shown = self.flow(dev), self.watch(dev)
        flow.tick()
        self.assertEqual([(n["macro"], n["step"], n["of"], n["does"]["tap"]) for n in shown],
                         [(["flow", "open_shop"], 1, 1, "main/open"), (["flow"], 2, 2, "shop/claim")])
        self.assertIsNone(dev.now)
        self.assertEqual(self.important(dev), [
            "flow: step 1 of 2, run open_shop", "open_shop: step 1 of 1, tap main/open",
            "flow: step 2 of 2, tap shop/claim", "flow: done, 2 taps and scrolls"])
        self.assertTrue(any("tap 124,624" in line for line in dev.lines))

    def test_quiet_when_there_is_nothing_to_do(self):
        dev = FakeDevice(self.empty)
        path = self.write("idle", {"tap": "main/open"}, when="shop/title")
        macros.Macro(path, dev, {}, dev.log, {}).tick()
        self.assertEqual((self.important(dev), dev.now), ([], None))

    def test_a_repeated_step_is_told_once(self):
        dev = FakeDevice(self.main)
        path = self.write("many", {"tap": "main/open", "repeat": 3, "wait": 0}, when="main/open")
        macros.Macro(path, dev, {}, dev.log, {}).tick()
        self.assertEqual(self.important(dev), ["many: step 1 of 1, tap main/open", "many: done, 3 taps and scrolls"])

    def test_words(self):
        for step, said in (({"swipe": [0.5, 0.75, 0.5, 0.15], "unless": ["a/b", "a/c"]}, "scroll down until a/b or a/c shows"),
                           ({"swipe": [0.5, 0.35, 0.5, 0.9]}, "scroll up"), ({"swipe": [0.8, 0.5, 0.2, 0.5]}, "scroll right"),
                           ({"wait_for": "a/b"}, "wait for a/b"), ({"wait": 2}, "pause 2 s")):
            self.assertEqual(macros.words(step), said)

    def test_a_collector_says_so_once(self):
        ore = icon(GREEN, 3)
        self.image("ores/a", ore)
        dev = FakeDevice(screen((self.title, 200, 20), (ore, 100, 300)))
        path = macros.FOLDER / "ores.json"
        path.write_text(json.dumps({"when": "shop/title", "collect": {"area": [0, 0.1, 1, 0.9], "still": "ores/a"}}))
        ores = collect.Collector(path, dev, {}, dev.log, {})
        ores.tick()
        ores.tick()
        self.assertEqual((len(dev.sent), self.important(dev)), (2, ["ores: collecting"]))
        # Another macro that has nothing to do here leaves the banner alone.
        path = self.write("other", {"tap": "main/open"}, when="main/open")
        macros.Macro(path, dev, {}, dev.log, {}).tick()
        self.assertEqual(dev.now, {"macro": ["ores"], "text": "Collecting"})
        dev.screens = [self.main]
        ores.tick()
        self.assertIsNone(dev.now)

    def test_details_do_not_push_out_the_rest(self):
        window = studio.Studio()
        window.log("important")
        for number in range(600):
            window.log(Detail(number))
        lines = window._lines_after(0)
        self.assertEqual((len(lines), lines[0]["text"], lines[0]["detail"]), (501, "important", False))
        self.assertEqual([line["id"] for line in lines], sorted(line["id"] for line in lines))
        self.assertEqual(len(window._lines_after(lines[-1]["id"] - 2)), 2)
        self.assertIsNone(window.pulse()["now"])


class SearchedTest(unittest.TestCase):
    """The fast way to find pictures with see-through parts gives the same as OpenCV."""

    def test_same_as_opencv(self):
        rng = np.random.default_rng(3)
        img = cv2.resize(rng.integers(0, 255, (40, 50, 3), np.uint8), (301, 243))
        img[:60, :80] = 50  # a plain spot
        searched = shapes.Searched(img)
        for size in (21, 34):
            mask = np.zeros((size, size - 3), np.uint8)
            cv2.circle(mask, (size // 2, size // 2), size // 3, 255, -1)
            piece = img[100:100 + size, 150:150 + size - 3].copy()
            piece[mask == 0] = 0
            usual = np.nan_to_num(cv2.matchTemplate(img, piece, cv2.TM_CCOEFF_NORMED, mask=mask), nan=-1, posinf=-1, neginf=-1)
            found = searched.match(piece, mask)
            self.assertEqual(found.shape, usual.shape)
            self.assertLess(np.abs(found - usual)[90:, 110:].max(), 0.001)
            self.assertEqual(np.unravel_index(found.argmax(), found.shape), (100, 150))
            self.assertLess(found[:20, :30].max(), 0)


class BoxTest(FolderTest):
    """A kind of box: a popup that is known by its shape, not by what is in it."""

    BOX = (60, 300, 380, 120)

    @staticmethod
    def popup(box=BOX, colour=(30, 24, 24), text="You found it", more=()):
        rough = np.random.default_rng(7).integers(60, 200, (900, 500, 3), np.uint8)
        x, y, w, h = box
        if h:
            cv2.rectangle(rough, (x - 3, y - 3), (x + w + 2, y + h + 2), (150, 150, 150), -1)
            cv2.rectangle(rough, (x, y), (x + w - 1, y + h - 1), colour, -1)
            cv2.putText(rough, text, (x + 12, y + 32), 0, 0.8, (240, 240, 240), 2)
        for piece, a, b in more:
            rough[b:b + piece.shape[0], a:a + piece.shape[1]] = piece
        return rough

    def setUp(self):
        super().setUp()
        self.none = self.popup((0, 0, 0, 0))
        # Drawn by hand, so not exact.
        capture.save(self.popup(), (52, 290, 400, 138), "any/popup", kind="box")
        self.kind = vision.load("any/popup")[0]

    def test_whatever_is_in_it(self):
        self.assertLess(np.abs(np.subtract(self.kind.img.shape[:2], (120, 380))).max(), 5)  # took the real edges
        for img in (self.popup(), self.popup(colour=(90, 40, 120), text="Level 12"),
                    self.popup((60, 260, 380, 190)), self.popup((90, 330, 330, 100), (200, 210, 220))):
            hits = vision.find(img, self.kind)
            self.assertEqual(len(hits), 1)
        for img in (self.none, self.popup((60, 300, 200, 120)), self.popup((60, 700, 380, 120)),
                    self.popup((60, 200, 380, 400))):  # none, too small, elsewhere, too tall
            self.assertEqual(vision.find(img, self.kind), [])

    def test_other_screen_size(self):
        big = cv2.resize(self.popup(text="Something else"), None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
        hit, = vision.find(big, self.kind)
        self.assertLess(abs(hit.x - 500) + abs(hit.y - 720), 12)

    def test_the_colour_can_count(self):
        self.kind.info.pop("colour")
        self.assertEqual(len(vision.find(self.popup(text="Other"), self.kind)), 1)
        self.assertEqual(vision.find(self.popup(colour=(200, 210, 220)), self.kind), [])

    def taps(self, img):
        dev = FakeDevice(img, self.none)
        path = macros.FOLDER / "close.json"
        path.write_text(json.dumps({"when": "any/popup", "steps": [{"tap": "any/popup", "wait": 0}]}))
        macros.Macro(path, dev, {}, dev.log, {}).tick()
        self.log = "\n".join(dev.lines)
        return dev.sent

    def test_never_presses_something_in_it(self):
        for x, y in ((226, 336), (90, 350), (360, 350)):
            (a, b, *_), = self.taps(self.popup(more=[(icon(GREEN, 3), x, y)]))
            self.assertTrue(60 < a < 440 and 300 < b < 420)
            self.assertFalse(x - 5 < a < x + 53 and y - 5 < b < y + 53, (a, b, x, y))

    def test_never_with_a_price_anywhere_in_it(self):
        gem = icon(RED, 5, 24)
        self.image("never/gem", gem)
        for x in (70, 240, 410):
            self.assertEqual(self.taps(self.popup(more=[(gem, x, 385)])), [], x)
            self.assertIn("never/gem is in the way", self.log)

    def test_refuses_what_is_no_box(self):
        with self.assertRaisesRegex(config.ConfigError, "no clear box"):
            capture.save(self.none, self.BOX, "any/other", kind="box")

    def test_becomes_a_picture_again(self):
        capture.save(self.popup(), (60, 300, 200, 60), "any/popup")
        self.assertEqual(set(vision.load("any/popup")[0].info), {"screen", "area"})

    def test_not_for_collecting(self):
        path = macros.FOLDER / "ores.json"
        path.write_text(json.dumps({"when": "any/popup", "collect": {"area": [0, 0, 1, 1], "still": "any/popup"}}))
        with self.assertRaisesRegex(config.ConfigError, "cannot be collected"):
            collect.Collector(path, None, {}, None, {})

    def test_goes_along_in_an_export(self):
        path = vision.TEMPLATES / "any/popup.png"
        share.check_picture("any/popup", path.read_bytes(), self.kind.info)
        with self.assertRaises(config.ConfigError):
            share.check_picture("any/popup", path.read_bytes(), {"kind": "circle"})


class WholeBotTest(unittest.TestCase):
    """Everything together, on the pretend game."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.game = pretend.Game(say=lambda text: None)
        for patch in self.game.patches(Path(folder.name)):
            patch.start()
            self.addCleanup(patch.stop)
        self.app = studio.Studio()

    def picture(self, name, box, where, scrolled=0):
        self.game.where, self.game.scrolled = where, scrolled
        self.app._use(studio.Shots([self.game.screen()]), [0])
        self.app.save_picture(name, 0, list(box), anywhere=where == "shop" and scrolled > 0)

    def test_connect_open_scroll_claim_close(self):
        self.assertTrue(self.app.connect()["in_front"])
        down = pretend.TOP - 1500
        x, y, w, h = pretend.CLAIM
        self.picture("shop/open", pretend.SHOP, "main")
        self.picture("shop/title", pretend.TABLES, "shop")
        self.picture("shop/close", pretend.CLOSE, "shop")
        self.picture("shop/claim", (x, y + down, w, h), "shop", 1500)
        self.game.where = "main"
        self.app.save_macro("freebies", {"every": 60, "when": "shop/open", "steps": [
            {"tap": "shop/open", "then_see": "shop/title", "wait": 0.1},
            {"swipe": [0.5, 0.75, 0.5, 0.45], "repeat": 10, "if": "shop/title",
             "unless": "shop/claim", "wait": 0.1},
            {"tap": "shop/claim", "wait": 0.1}, {"tap": "shop/close", "wait": 0.1}]})
        self.app.switch("freebies", True)
        self.app.start()
        until = time.monotonic() + 30
        while "closes" not in self.game.events and time.monotonic() < until:
            time.sleep(0.05)
        self.app.engine.stop()
        self.app.engine.session.thread.join(5)
        self.assertEqual([e for e in self.game.events if "scrolls" not in e],
                         ["opens the shop", "claims", "closes"], list(self.app.lines))

    def wait_for(self, *states):
        until = time.monotonic() + 15
        while self.app.trial.state not in states and time.monotonic() < until:
            time.sleep(0.02)
        self.assertIn(self.app.trial.state, states, self.app.trial_look())

    def test_try_it(self):
        self.picture("main/shop_button", pretend.SHOP, "main")
        self.picture("shop/title", pretend.TABLES, "shop")
        self.game.where = "main"
        self.app.save_macro("open", {"when": "main/shop_button", "steps": [
            {"tap": "main/shop_button", "then_see": "shop/title", "wait": 0.1}]})
        self.app.try_once("open")
        self.wait_for("done")
        look = self.app.trial_look()
        self.assertEqual((look["taps"], [e["ok"] for e in look["events"]]), (1, [True] * 4))
        self.assertEqual(len(self.app.shots), look["events"][-1]["shot"] + 1)
        self.game.where, self.game.events[:] = "main", []
        self.app.try_once("open", careful=True)
        self.wait_for("asking")
        self.assertEqual(self.app.trial_look()["events"][-1]["ok"], "ask")
        for busy in (self.app.start, self.app.record, self.app.snap,
                     lambda: self.app.try_once("open")):
            self.assertRaises(config.ConfigError, busy)
        self.assertEqual(self.game.events, [])
        self.app.trial_stop()
        self.wait_for("stopped")
        self.assertEqual(self.app.trial_look()["taps"], 0)
        self.assertEqual(self.game.events, [])
        self.app.try_once("open", careful=True)
        self.wait_for("asking")
        self.app.trial_go()
        self.wait_for("done")
        self.assertEqual(self.game.events, ["opens the shop"])
        self.assertNotIn("ask", [e["ok"] for e in self.app.trial_look()["events"]])


class ShippedFilesTest(unittest.TestCase):
    def test_guides_ask_for_everything_they_use(self):
        def used(value):
            if isinstance(value, dict):
                return set().union(*map(used, value.values()), set())
            if isinstance(value, list):
                return set().union(*map(used, value), set())
            return {value[1:]} if isinstance(value, str) and value.startswith("$") else set()

        paths = list(studio.GUIDES.glob("*.json"))
        self.assertGreaterEqual(len(paths), 6)
        for path in paths:
            guide = config.read_json(path)
            asked = {q["key"] for q in guide["ask"]}
            never = {q["key"] for q in guide["ask"] if q.get("kind") == "never"}
            self.assertEqual(used(guide["macro"]), asked - never, path.stem)
            for question in guide["ask"]:  # such as shop/claim_button
                self.assertRegex(question.get("save_as", "a/b"), r"^(?!never/)[a-z_]+/[a-z_]+$")
            self.assertTrue(guide["title"] and guide["about"] and guide["record"])
            macros.check_keys(path.stem, guide["macro"], macros.MACRO_KEYS)
            for step in guide["macro"].get("steps", []):
                macros.check_keys(path.stem, step, macros.STEP_KEYS | {"scroll_to", "while"})


class UpdateTest(FolderTest):
    def setUp(self):
        super().setUp()
        self.home, self.new = self.root / "home", self.root / "home/.update/obelisk-bot"
        for place, text in ((self.home, "old"), (self.new, "new")):
            for name in ("ObeliskBot.exe", "_internal/a.dll", "config.json", "guides/1.json", "templates/never/gem_price.png"):
                (place / name).parent.mkdir(parents=True, exist_ok=True)
                (place / name).write_text(text)
        for name in ("macros/mine.json", "templates/shop/mine.png", "guides/mine.json", "config.local.json", "_internal/gone.dll"):
            (self.home / name).parent.mkdir(parents=True, exist_ok=True)
            (self.home / name).write_text("mine")

    def read(self, name):
        return (self.home / name).read_text()

    def release(self, version, **more):
        name = f"obelisk-bot-{version}-windows.zip"
        return {"tag_name": f"v{version}", "draft": False, "html_url": "page", "assets": [
            {"name": name, "browser_download_url": update.FILES + name, "digest": "sha256:0", "size": 1}], **more}

    def newest(self, *releases):
        with mock.patch.object(update, "VERSION", "0.1.0-beta.9"), \
                mock.patch.object(update, "_get", return_value=json.dumps(releases).encode()):
            found = update.newest()
        return found and found["version"]

    def test_finds_the_newest(self):
        self.assertEqual(self.newest(self.release("0.1.0-beta.10"), self.release("0.1.0-beta.2")), "0.1.0-beta.10")
        self.assertEqual(self.newest(self.release("0.1.0-beta.10"), self.release("0.1.0")), "0.1.0")
        self.assertIsNone(self.newest(self.release("0.1.0-beta.9"), self.release("nightly"),
                                      self.release("0.2.0", draft=True), self.release("0.3.0", assets=[])))
        self.assertIsNotNone(update.order(update.VERSION))  # or it would never find an update

    def test_replaces_the_program_and_nothing_of_the_user(self):
        update.replace(self.new, self.home, 0)
        for name in ("ObeliskBot.exe", "_internal/a.dll", "config.json", "guides/1.json"):
            self.assertEqual(self.read(name), "new")
        for name in ("macros/mine.json", "templates/shop/mine.png", "guides/mine.json", "config.local.json"):
            self.assertEqual(self.read(name), "mine")
        self.assertEqual(self.read("templates/never/gem_price.png"), "old")
        self.assertEqual(self.read("before-update/config.json"), "old")
        self.assertFalse((self.home / "_internal/gone.dll").exists())
        self.assertEqual([p.name for p in self.home.iterdir() if p.suffix in (".old", ".new")], [])

    def test_puts_the_old_one_back_when_it_fails(self):
        real = os.replace

        def fails(source, target):
            if str(source).endswith("ObeliskBot.exe.new"):
                raise PermissionError("in use")
            real(source, target)
        with mock.patch.object(update.os, "replace", fails), self.assertRaises(PermissionError):
            update.replace(self.new, self.home, 0)
        self.assertEqual((self.read("ObeliskBot.exe"), self.read("_internal/a.dll"), self.read("_internal/gone.dll")),
                         ("old", "old", "mine"))
        self.assertEqual(self.read("config.json"), "old")

    def test_takes_only_what_is_checked(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as file:
            file.writestr("obelisk-bot/ObeliskBot.exe", "x")
            file.writestr("obelisk-bot/_internal/a", "x")
        good = {"file": update.FILES + "a.zip", "digest": "sha256:" + hashlib.sha256(data.getvalue()).hexdigest()}
        with mock.patch.object(update, "NEW", self.root / "down"), mock.patch.object(update, "_get", return_value=data.getvalue()):
            for bad in ({**good, "digest": None}, {**good, "digest": "sha256:0"}, {**good, "file": "https://example.com/a.zip"}):
                with self.assertRaises(config.ConfigError):
                    update.fetch(bad)
            self.assertFalse((self.root / "down").exists())
            self.assertTrue(update.fetch(good).is_file())

    def test_updates_by_itself_only_if_wanted_and_only_once(self):
        app = studio.Studio()
        app.newer = {"version": "9.0.0", "page": "", "size": 1}
        with mock.patch.object(update, "possible", return_value=True):
            self.assertFalse(app.state()["updates"]["now"])
            app.always_update(True)
            self.assertTrue(app.state()["updates"]["now"])
            with mock.patch.object(update, "fetch", side_effect=config.ConfigError("damaged")), \
                    self.assertRaises(config.ConfigError):
                app.update()
            self.assertTrue(app.state()["updates"]["now"])  # the internet may be better next time
            with mock.patch.object(update, "fetch"), mock.patch.object(update, "start"):
                app.update()
            self.assertFalse(app.state()["updates"]["now"])  # not again and again, if the old one comes back
            app.newer["version"] = "9.0.1"
            self.assertTrue(app.state()["updates"]["now"])
            app.always_update(False)
            self.assertFalse(app.state()["updates"]["now"])

    def test_does_not_close_a_bot_that_was_started_meanwhile(self):
        app = studio.Studio()
        app.newer = {"version": "9.0.0", "page": "", "size": 1}
        with mock.patch.object(update, "possible", return_value=True), mock.patch.object(update, "start") as start, \
                mock.patch.object(update, "fetch", side_effect=lambda _newer: app.pressing.acquire()), \
                self.assertRaisesRegex(config.ConfigError, "Stop the bot"):
            app.update()
        start.assert_not_called()
        self.assertFalse(app.closing)

    def test_no_internet_is_no_problem(self):
        app = studio.Studio()
        with mock.patch.object(update, "_get", side_effect=OSError("offline")):
            app._look_for_update()
        self.assertIsNone(app.state()["newer"])
        with self.assertRaises(config.ConfigError):
            app.update()


class ExplainTest(unittest.TestCase):
    TRACE = ("\nException occurred while executing 'swipe':\njava.lang.SecurityException: Injecting input events requires "
             "the caller to have the INJECT_EVENTS permission.\n\tat com.android.server.input.A.b(A.java:1)\n")

    def fail(self, text):
        error = connection.subprocess.CalledProcessError(255, "adb", b"", text.encode())
        with mock.patch.object(connection.subprocess, "run", side_effect=error), \
                self.assertRaises(RuntimeError) as caught:
            connection.call("adb", "shell")
        return str(caught.exception)

    def test_says_what_to_switch_on_when_the_phone_blocks_taps(self):
        self.assertEqual(self.fail(self.TRACE), connection.NO_TAPS)

    def test_leaves_out_the_code_of_android(self):
        said = self.fail("java.lang.Error: no such thing\n\tat android.os.Binder.x(Binder.java:1)\n")
        self.assertEqual(said, "adb: java.lang.Error: no such thing")

    def test_a_held_swipe_says_so_too(self):
        dev = FakeDevice(None)
        dev._run = lambda *args: self.TRACE.replace("swipe", "motionevent").encode()  # the shell may say all is well
        with self.assertRaisesRegex(RuntimeError, "does not let the bot tap"):
            dev.swipe(1, 2, 3, 400, 400, 1)


class ConnectionTest(unittest.TestCase):
    def find(self, answers, with_game=(), ports=()):
        answers = iter(answers)
        with mock.patch.object(connection, "listed", lambda adb: next(answers)), \
                mock.patch.object(connection, "listening", lambda port: port in ports), \
                mock.patch.object(connection, "call", return_value=b"") as self.call, \
                mock.patch.object(connection, "has_game", lambda a, s, g: s in with_game):
            return connection.find_device("adb", "game")

    def test_one_phone(self):
        self.assertEqual(self.find([{"PHONE": "device"}]), "PHONE")

    def test_emulator_that_needs_connecting(self):
        found = self.find([{}, {"127.0.0.1:16416": "device"}], ports=(16416,))
        self.assertEqual(found, "127.0.0.1:16416")
        self.call.assert_called_once_with("adb", "connect", "127.0.0.1:16416", timeout=5)

    def test_same_emulator_listed_twice(self):
        both = {"emulator-5554": "device", "127.0.0.1:5555": "device"}
        self.assertEqual(self.find([both]), "emulator-5554")

    def test_the_one_with_the_game(self):
        self.assertEqual(self.find([{"A": "device", "B": "device"}], with_game=("B",)), "B")

    def test_unclear_is_an_error(self):
        with self.assertRaisesRegex(config.ConfigError, "several"):
            self.find([{"A": "device", "B": "device"}], with_game=("A", "B"))
        with self.assertRaisesRegex(config.ConfigError, "USB debugging"):
            self.find([{"A": "unauthorized"}, {"A": "unauthorized"}])

    def test_fast_screenshot_and_fallback(self):
        img = screen((icon(GREEN), 50, 50), size=(200, 300))
        raw = (np.array([200, 300, 1, 0], np.uint32).tobytes()
               + cv2.cvtColor(img, cv2.COLOR_BGR2RGBA).tobytes())
        png = cv2.imencode(".png", img)[1].tobytes()
        for packed, fast in ((b"warning" + gzip.compress(raw), True), (b"gzip: not found", False)):
            dev = device.Device({"adb": "x", "device": "x", "game": "g"}, lambda _: None)
            dev._run = lambda *args: b"text" + png if args[-1] == "-p" else packed
            self.assertTrue((dev.screen() == img).all())
            self.assertEqual(dev.fast, fast)

    def test_display(self):
        two = b"displayId=0, uniqueId='local:11'\ndisplayId=3, uniqueId='local:22'"
        acts = (b"Display #0 (activities):\n topResumedActivity=x other/.A\n"
                b"Display #3 (activities):\n topResumedActivity=x g/.Main\n")
        dev = FakeDevice()
        dev._run = lambda *args: two if args[2] == "display" else acts
        dev._find_display()
        self.assertEqual((dev.tap_display, dev.shot_display), ("3", "22"))
        self.assertTrue(dev.game_in_front())
        dev = FakeDevice()
        dev._run = lambda *args: b"displayId=0, uniqueId='local:11'"
        dev._find_display()
        self.assertIsNone(dev.tap_display)


class GetAdbTest(FolderTest):
    """Downloading adb, with a pretend Google."""

    def setUp(self):
        super().setUp()
        self.ran, self.asked = [], []
        self.data = self.packed({"platform-tools/adb.exe": b"new", "platform-tools/adb": b"new", "platform-tools/lib/x": b"x"})
        for target, name, value in ((connection, "OWN", self.root / "platform-tools"), (connection, "ROOT", self.root),
                                    (connection, "call", lambda *args, **more: self.ran.append(args) or b""),
                                    (connection, "ADB_PLACES", {}), (connection.shutil, "which", lambda name: None),
                                    (connection.urllib.request, "urlopen", self.answer)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def packed(self, files):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as file:
            for name, content in files.items():
                file.writestr(name, content)
        return data.getvalue()

    def answer(self, url, timeout):
        self.asked.append(url)
        if self.data is None:
            raise urllib.error.URLError("no internet")
        return io.BytesIO(self.data)

    def test_gets_it_once_and_finds_it(self):
        self.assertEqual(connection.all_adb(), [])
        app = studio.Studio()
        app.get_adb()
        app.get_adb()  # there is one now
        self.assertEqual(len(self.asked), 1)
        self.assertTrue(self.asked[0].startswith("https://dl.google.com/"))
        self.assertTrue(connection.all_adb()[0].startswith(str(connection.OWN)))
        self.assertEqual([p.name for p in self.root.glob(".adb-*")], [])

    def test_leaves_nothing_when_it_goes_wrong(self):
        for data, says in ((None, "internet"), (b"<html>", "damaged"), (self.packed({"else/adb.exe": b""}), "no adb")):
            self.data = data
            with self.assertRaisesRegex(config.ConfigError, says):
                connection.get_adb()
            self.assertEqual((connection.OWN.exists(), list(self.root.glob(".adb-*"))), (False, []))

    def test_stays_in_its_folder(self):
        self.data = self.packed({"platform-tools/adb.exe": b"", "platform-tools/adb": b"",
                                 "platform-tools/../../evil": b"", "../evil": b"", "evil": b""})
        connection.get_adb()
        outside = [p for p in (*self.root.rglob("evil"), *self.root.parent.glob("evil")) if connection.OWN not in p.parents]
        self.assertEqual(outside, [])

    def test_only_one_at_a_time(self):
        app = studio.Studio()
        with app.getting, self.assertRaisesRegex(config.ConfigError, "already"):
            app.get_adb()


class ConnectTest(FolderTest):
    """The Connect button, with a pretend adb."""

    def setUp(self):
        super().setUp()
        self.devices, self.apps, self.boot, self.sent, self.broken = {}, set(), {}, [], set()
        self.ports, self.adbs = {}, ["adb1"]
        img = cv2.imencode(".png", screen())[1].tobytes()

        def call(adb, *args, timeout=15):
            self.sent.append((adb, *args))
            if args[0] == "connect":
                self.devices |= {args[1]: "device"} if args[1] in self.ports.values() else {}
                return b""
            if adb == "bad":
                raise RuntimeError("adb: server version does not match")
            if args[0] == "devices":
                return ("List\n" + "".join(f"{s}\t{t}\n" for s, t in self.devices.items())).encode()
            serial, rest = args[1], " ".join(args[2:])
            if "boot_id" in rest:
                return self.boot.get(serial, serial).encode()
            if "pm path" in rest:
                if serial not in self.apps:
                    raise RuntimeError("adb: 1")
                return b"package:x"
            if "screencap" in rest:
                if serial in self.broken:
                    raise RuntimeError("adb: device offline")
                return img
            return b"Pixel 8" if "ro.product.model" in rest else b""

        for target, name, value in (
                (config, "LOCAL", self.root / "local.json"), (connection, "call", call),
                (device, "call", call), (device.Device, "link", None),
                (connection, "all_adb", lambda setting="auto":
                 [a for a in self.adbs if a == setting] + [a for a in self.adbs if a != setting]),
                (connection, "listening", lambda port: port in self.ports)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.app = studio.Studio()

    def saved(self):
        return config.read_json(config.LOCAL)["device"]

    def test_one_phone(self):
        self.devices, self.apps = {"PHONE": "device"}, {"PHONE"}
        answer = self.app.connect()
        self.assertEqual((answer["device"]["name"], self.saved()), ("Pixel 8", "auto"))
        self.assertEqual(self.app.pulse()["device"]["serial"], "PHONE")

    def test_finds_an_emulator_next_to_a_phone_without_the_game(self):
        self.devices = {"PHONE": "device"}
        self.ports, self.apps = {16384: "127.0.0.1:16384"}, {"127.0.0.1:16384"}
        self.assertEqual(self.app.connect()["device"]["name"], "Emulator 16384")

    def test_asks_when_unclear_and_remembers(self):
        self.devices = {"A": "device", "B": "device"}
        self.apps = {"A", "B"}
        self.assertEqual([c["serial"] for c in self.app.connect()["choices"]], ["A", "B"])
        self.assertEqual(self.app.connect("B")["device"]["serial"], "B")
        self.assertEqual(self.saved(), "B")
        self.assertEqual(self.app.connect()["device"]["serial"], "B")

    def test_one_emulator_on_two_ports(self):
        both = {"127.0.0.1:16384", "127.0.0.1:7555"}
        self.devices, self.apps = dict.fromkeys(sorted(both), "device"), both
        self.boot = dict.fromkeys(both, "same")
        self.assertIn("device", self.app.connect())
        self.assertEqual(self.saved(), "auto")
        dev = device.Device(config.load(), lambda _: None)
        dev.connect()  # as Start and Record do
        self.assertIn(dev.serial, both)

    def test_tries_the_next_adb(self):
        self.adbs, self.devices, self.apps = ["bad", "adb1"], {"P": "device"}, {"P"}
        self.assertIn("device", self.app.connect())
        self.assertEqual(config.read_json(config.LOCAL)["adb"], "adb1")

    def test_says_what_is_wrong(self):
        self.assertIn("No phone or emulator", self.app.connect()["problem"])
        self.assertIn("did not answer", self.app.connect("127.0.0.1:5")["problem"])
        self.devices = {"P": "unauthorized"}
        self.assertIn("waiting for your OK", self.app.connect()["problem"])
        self.devices, self.apps = {"P": "device", "Q": "device"}, {"P"}
        self.broken = {"P"}
        answer = self.app.connect()
        self.assertIn("does not work", answer["problem"])
        self.assertEqual([c["serial"] for c in answer["choices"]], ["Q"])
        self.assertIsNone(self.app.pulse()["device"])
        self.adbs = []
        answer = self.app.connect()
        self.assertIn("no adb", answer["problem"])
        self.assertIn("get_adb", answer)
        with self.assertRaises(config.ConfigError):
            self.app.connect("a b; c")


class LiveTest(FolderTest):
    """Click it once, on the pretend game."""

    def setUp(self):
        super().setUp()
        folder = self.root / "game"
        folder.mkdir()
        self.game = pretend.Game("one", lambda _text: None)
        for patch in self.game.patches(folder):
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(device.Device, "wait", lambda self, seconds: None)
        patch.start()
        self.addCleanup(patch.stop)
        self.app = studio.Studio()
        self.app.live_start()

    def press(self, box, **more):
        return self.app.live_press(len(self.app.shots) - 1, [box[0] - 2, box[1] - 2, box[2] + 4, box[3] + 4], **more)

    def test_presses_and_remembers(self):
        opened = self.press(pretend.SHOP)
        self.assertEqual((opened["piece"], opened["name"], opened["screen"], opened["to"]), (0, None, 0, 1))
        self.assertEqual(self.game.events, ["opens the shop"])
        closed = self.press(pretend.CLOSE)
        self.assertEqual((closed["piece"], closed["appeared"], closed["to"]), (1, True, 0))
        again = self.press(pretend.SHOP)
        self.assertEqual((again["piece"], again["name"]), (0, None))  # the same thing is the same picture
        self.app.live_save({"0": "main/open_shop", "1": "shop/close"})
        self.assertEqual({p["name"] for p in self.app.state()["pictures"]}, {"main/open_shop", "shop/close"})
        self.assertEqual(self.press(pretend.CLOSE)["to"], 0)
        self.app.live_start()
        self.assertEqual(self.press(pretend.SHOP)["name"], "main/open_shop")  # one there is already is used

    def test_a_list_that_scrolled_is_the_same_screen(self):
        self.press(pretend.SHOP)
        place = self.app.live_stays(len(self.app.shots) - 1, [538, 108, 164, 54])
        self.assertTrue(place["appeared"])
        for _ in range(3):
            answer = self.app.live_scroll(False, place["piece"])
            self.assertEqual((answer["still"], answer["moved"]), (True, True))
        x, y, w, h = pretend.CLAIM
        claimed = self.press((x, y + pretend.TOP - self.game.scrolled, w, h), anywhere=True)
        self.assertEqual((claimed["screen"], claimed["to"], self.game.events[-1]), (1, 1, "claims"))

    def test_does_not_press_what_is_gone_or_not_the_only_one(self):
        shot = len(self.app.shots) - 1
        self.game.where = "shop"
        self.game.scrolled = 0
        x, y, w, h = pretend.EVENT
        with self.assertRaisesRegex(config.ConfigError, "not there any more"):
            self.app.live_press(shot, [x, y, w, h])
        self.assertEqual(len(self.app.shots), shot + 2)  # it shows how the game looks now
        self.assertEqual(self.game.events, [])

    def test_keeps_away_from_never_tap(self):
        x, y, w, h = pretend.SHOP
        self.app.save_picture("never/shop", 0, [x, y, w, h])
        with self.assertRaisesRegex(config.ConfigError, "must never tap"):
            self.press(pretend.SHOP)
        self.assertEqual(self.game.events, [])
        with self.assertRaisesRegex(config.ConfigError, "never|letters"):
            self.press(pretend.EVENT)
            self.app.live_save({"0": "never/x"})

    def test_not_when_another_app_is_open_or_the_bot_runs(self):
        with mock.patch.object(device.Device, "game_in_front", lambda self: False), \
                self.assertRaisesRegex(config.ConfigError, "not the open app"):
            self.press(pretend.SHOP)
        with self.app.pressing, self.assertRaisesRegex(config.ConfigError, "last one"):
            self.press(pretend.SHOP)
        with self.app.pressing, self.assertRaisesRegex(config.ConfigError, "pressing"):
            self.app.start()
        self.app.snap()
        with self.assertRaisesRegex(config.ConfigError, "Start again"):
            self.press(pretend.SHOP)
        self.assertEqual(self.game.events, [])

    def test_saves_all_names_or_none(self):
        self.press(pretend.SHOP)
        self.press(pretend.CLOSE)
        with self.assertRaises(config.ConfigError):
            self.app.live_save({"0": "main/a", "1": "main/a"})
        self.assertEqual(self.app.state()["pictures"], [])


class EngineTest(FolderTest):
    def test_start_reads_settings_again_and_restarts(self):
        lines, enabled = [], [True, False]
        data = config.read_json(config.FILE)
        path = macros.FOLDER / "daily.json"
        path.write_text(json.dumps({"when": "shop/title", "steps": [{"tap": "shop/claim"}]}))

        def load():
            data["features"]["daily"] = {"enabled": enabled.pop(0)}
            return data
        with mock.patch.object(engine.config, "load", load), \
                mock.patch.object(engine.Device, "connect"), \
                mock.patch.object(engine.Device, "game_in_front", lambda self: False):
            bot = engine.Engine(lines.append)
            first = bot.start()
            time.sleep(0.2)
            second = bot.start()  # while the first is still running
            time.sleep(0.3)
            states = [[f.enabled for f in s.features if f.name == "daily"][0]
                      for s in (first, second)]
            self.assertEqual(states, [True, False])
            self.assertFalse(first.running)
            self.assertTrue(second.running)
            bot.stop()
            second.thread.join(1)
            self.assertFalse(second.running)


if __name__ == "__main__":
    unittest.main()
