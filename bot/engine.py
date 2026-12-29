"""Runs the enabled features and macros, one at a time, so they never tap over each other."""
import threading
import time

from . import config
from .device import Device, Stopped
from .features import load_features
from .macros import load_macros


class Session:
    """One run, from Start to Stop, with the settings as they were at Start."""

    def __init__(self, log):
        self.data = config.load()
        self.log = log
        self.device = Device(self.data, log)
        self.broken = {}  # name of a macro that cannot be used -> why
        self.features = (load_features(self.device, self.data, log)
                         + load_macros(self.device, self.data, log, self.broken))
        found = {f.name for f in self.features}
        for feature in self.features:
            if feature.parent and feature.parent not in found:
                log(f"{feature.name} is off: it sits under {feature.parent}, which is missing")
                feature.enabled = False
        self.thread = None

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, after=None):
        self.thread = threading.Thread(target=self._run, args=(after,), daemon=True)
        self.thread.start()

    def stop(self):
        self.device.stop_event.set()

    def _run(self, after):
        if after and after.thread:
            after.thread.join()  # let the previous run finish its last command
        try:
            self.device.check_stop()
            self.device.now = {"text": "Connecting"}
            self.device.connect()
            self.device.now = None
            for feature in self.features:
                feature.start()
            self.log("running")
            self._loop()
        except Stopped:
            self.log("stopped")
        except Exception as error:
            self.log(f"could not start: {error}")

    def _loop(self):
        only_game = self.data.get("safety", {}).get("only_when_game_is_open", True)
        waiting = False
        while True:
            for feature in self.features:
                off = any(p.name == feature.parent and not p.enabled for p in self.features)
                if not feature.enabled or off or time.monotonic() < feature.next_run:
                    continue
                pause = feature.interval
                try:
                    if only_game and not self.device.game_in_front():
                        if not waiting:
                            self.log("waiting, the game is not the open app")
                        waiting = True
                        self.device.now = {"text": "Waiting, the game is not the open app"}
                        self.device.wait(1)
                        break
                    if waiting:
                        waiting, self.device.now = False, None
                    feature.tick()
                except Stopped:
                    raise
                except Exception as error:
                    self.device.now = None
                    self.log(f"{feature.name} failed: {error}")
                    pause = 5
                feature.next_run = time.monotonic() + pause
            self.device.wait(0.05)


class Engine:
    def __init__(self, log):
        self.log = log
        self.session = None

    @property
    def running(self):
        return self.session is not None and self.session.running

    def load(self):
        """Read all settings and macros again, without running anything."""
        if not self.running:
            self.session = Session(self.log)
        return self.session

    def start(self):
        """Read everything again and run. Restarts if it was already running."""
        new = Session(self.log)  # first, so a mistake in a file leaves the old run alone
        old = self.session
        if old:
            old.stop()
        new.start(after=old)
        self.session = new
        return new

    def stop(self):
        if self.session:
            self.session.stop()
