"""Settings. config.json is shared, config.local.json holds this machine's changes."""
import json
import os
import sys
from pathlib import Path

# In the .exe the code is packed away, and everything of the user is next to it.
PACKED = getattr(sys, "frozen", False)
ROOT = Path(sys.executable if PACKED else Path(__file__).parent).resolve().parent
FILE = ROOT / "config.json"
LOCAL = ROOT / "config.local.json"


class ConfigError(Exception):
    """Something the user wrote needs fixing. The message says what."""


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ConfigError(f"{path.name}, line {error.lineno}: {error.msg}") from None


def write_json(path, data):
    # Write next to the file, then swap, so a crash never leaves half a file.
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def merge(base, extra):
    result = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            value = merge(result[key], value)
        result[key] = value
    return result


def load():
    data = read_json(FILE)
    if LOCAL.exists():
        data = merge(data, read_json(LOCAL))
    for key in ("adb", "device"):
        data[key] = os.environ.get(f"OBELISK_{key.upper()}") or data.get(key, "auto")
    return data


def save_local(changes):
    """Remember a choice for this machine only."""
    write_json(LOCAL, merge(read_json(LOCAL) if LOCAL.exists() else {}, changes))
