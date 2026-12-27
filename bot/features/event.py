from ..vision import find, load_templates
from .base import Feature
from .baubles import on_snow_field


class Event(Feature):
    """Keeps the event open. Features with parent = "event" run under it."""
    name = "event"
    interval = 3

    def tick(self):
        img = self.device.screen()
        if on_snow_field(img):
            return
        # Images in templates/event are steps: 1_..., 2_...
        # The furthest step on screen wins, so it works from wherever you are.
        for name, template in reversed(load_templates("event")):
            hits = find(img, template, self.settings.get("threshold", 0.9))
            if hits:
                self.log(f"event: {name}")
                x, y = hits[0]
                if name == "1_open":
                    y -= 60  # found by the "Event" label, pressed on the icon above
                self.device.tap(x, y)
                return