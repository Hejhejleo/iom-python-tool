DETECTORS = {}  # name -> function(img) giving True or False


def detector(function):
    """Makes a function usable in macros, as "@name_of_function"."""
    DETECTORS[f"@{function.__name__}"] = function
    return function


class Feature:
    """Something the bot does. For plain "see it, tap it" jobs, write a macro instead."""
    name = "unnamed"      # its name under "features" in config.json
    interval = 1.0        # seconds between runs
    parent = None         # name of the feature or macro this one sits under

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
