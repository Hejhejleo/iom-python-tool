"""Runs the enabled features, one at a time, so they never tap over each other."""
import threading
import time


class Engine:
    def __init__(self, device, features, log):
        self.device, self.features, self.log = device, features, log
        self.stop_event = threading.Event()
        self.thread = None

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self):
        if self.running:
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def _loop(self):
        try:
            self.device.connect()
            for feature in self.features:
                feature.start()
        except Exception as error:
            self.log(f"could not start: {error}")
            return
        self.log("running")
        while not self.stop_event.is_set():
            for feature in self.features:
                if self.stop_event.is_set():
                    break
                off = any(p.name == feature.parent and not p.enabled for p in self.features)
                if feature.enabled and not off and time.time() >= feature.next_run:
                    try:
                        feature.tick()
                        feature.next_run = time.time() + feature.interval
                    except Exception as error:
                        self.log(f"{feature.name} failed: {error}")
                        feature.next_run = time.time() + 5
            self.stop_event.wait(0.05)
        self.log("stopped")
