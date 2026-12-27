"""Finds every Feature class in this folder automatically."""
import importlib
import pkgutil

from .base import Feature


def load_features(device, config, log):
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
    return [cls(device, config["features"].get(cls.name, {}), log)
            for cls in Feature.__subclasses__()]
