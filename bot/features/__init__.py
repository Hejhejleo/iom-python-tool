"""Finds every Feature class in this folder automatically."""
import importlib
import pkgutil

from .base import Feature

for _module in pkgutil.iter_modules(__path__):
    importlib.import_module(f"{__name__}.{_module.name}")


def load_features(device, config, log):
    return [cls(device, config["features"].get(cls.name, {}), log)
            for cls in Feature.__subclasses__() if cls.__module__.startswith(__name__)]
