import time

from ..vision import find, load_templates
from .base import Feature
from .baubles import on_snow_field


class Freebies(Feature):
    name = "freebies"

    def press(self, prefix):
        """Tap the first match of any image whose name starts with prefix."""
        templates = [t for t in load_templates("freebies") if t[0].startswith(prefix)]
        if not templates:
            self.log(f"freebies: capture an image called {prefix}")
            return False
        img = self.device.screen()
        for name, template in templates:
            hits = find(img, template, self.settings.get("threshold", 0.9))
            if hits:
                self.log(f"freebies: {name}")
                self.device.tap(*hits[0])
                time.sleep(1.5)
                return True
        return False

    def tick(self):
        self.log("freebies: checking")
        # The freebie button is not on the event screen, so leave it first.
        if on_snow_field(self.device.screen()) and not self.press("3_close"):
            self.log("freebies: in the event, but cannot find the X (3_close)")
            return
        # Close the menu only if we opened it, because other screens have an X too.
        if not self.press("1_open"):
            self.log("freebies: 1_open not found on this screen")
            return
        for _ in range(6):  # up to 6 can be banked
            if not self.press("2_claim"):
                break
        self.press("3_close")