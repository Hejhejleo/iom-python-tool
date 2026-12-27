# Obelisk Bot

    pip install -r requirements.txt
    python main.py                      # control window
    python main.py crop snow/flake1     # capture a template image

Set `adb` and `device` in config.json. Dry run is on at first.

## Add a feature
1. Create bot/features/ads.py:

        from .base import Feature

        class Ads(Feature):
            name = "ads"
            interval = 60

            def tick(self):
                self.device.tap(100, 200)

2. Add `"ads": {"enabled": false}` under "features" in config.json.
3. Restart. A checkbox appears automatically.
