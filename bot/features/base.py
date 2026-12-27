class Feature:
    name = "unnamed"      # must match the key in config.json
    interval = 1.0        # seconds between runs
    parent = None         # name of the feature this one sits under

    def __init__(self, device, settings, log):
        self.device, self.settings, self.log = device, settings, log
        self.enabled = settings.get("enabled", False)
        self.interval = settings.get("interval", self.interval)
        self.next_run = 0

    def start(self):
        """Called when the bot starts or the feature is switched on."""
        self.next_run = 0

    def tick(self):
        """Do one round of work. Override this."""
        raise NotImplementedError
