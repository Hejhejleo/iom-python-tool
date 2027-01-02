"""Export and import: macros with everything they need, in one zip file.

Inside are the same files as in the bot's own folder: macros/*.json and templates/*/*.png with their
.json. A file may come from someone else, so nothing in it is trusted: only names and values the bot
could have written itself are taken, and it is never unpacked to a path that the file chooses.
"""
import io
import json
import re
import zipfile
import zlib
from fnmatch import fnmatchcase

from . import macros, vision
from .config import ConfigError, read_json

INSIDE = re.compile(r"macros/([\w-]+)\.json|templates/([\w-]+/[\w-]+)\.(png|json)")
MOST_FILES, MOST_BYTES, WIDEST = 5000, 60_000_000, 4000
DAMAGED = "This file is damaged, or not made by Export"


def pictures_in(data):
    """The names of pictures in a macro. They may have a *."""
    parts = [data.get(key) for key in ("when", "unless", "screen")]
    parts += [step.get(key) for step in data.get("steps") or [] for key in macros.PICTURE_KEYS]
    parts += [(data.get("collect") or {}).get(key) for key in ("still", "falling", "flying")]
    return {name for part in parts for name in macros.names(part) if not name.startswith("@")}


def needed(names, files):
    """These macros, those they run, and the menus they are inside. files: {name: data} of all."""
    found, waiting = [], list(names)
    while waiting:
        name = waiting.pop(0)
        if name in found or name not in files:
            continue
        found.append(name)
        data = files[name]
        waiting += [step["run"] for step in data.get("steps") or [] if "run" in step]
        waiting += [data["under"]] if data.get("under") else []
    return found


def inside(names, files):
    """The macros in the menus that these macros open, and in the menus in there."""
    found, menus = [], set(names)
    while more := [n for n, data in files.items() if data.get("under") in menus and n not in found]:
        found += more
        menus = set(more)
    return [name for name in found if name not in names]


def contents(names, files):
    """What goes in an export: (macros, pictures, names of what is missing). names: None for everything."""
    every = [f"{p.parent.name}/{p.stem}" for p in sorted(vision.TEMPLATES.glob("*/*.png"))]
    chosen = needed(files if names is None else names, files)
    wanted = {name for macro in chosen for name in pictures_in(files[macro])}
    # Never-tap pictures always go along, as they are what keeps a macro from tapping the wrong thing.
    pictures = [p for p in every if names is None or p.startswith("never/")
                or any(fnmatchcase(p, name) for name in wanted)]
    missing = [name for name in wanted if not any(fnmatchcase(p, name) for p in every)]
    missing += [other for macro in chosen for other in
                [step.get("run") for step in files[macro].get("steps") or []] + [files[macro].get("under")]
                if other and other not in files]
    return chosen, pictures, sorted(set(missing))


def pack(chosen, pictures, files):
    """The zip file, as bytes."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for name in chosen:  # without its switch, that is for everyone to decide
            data = {k: v for k, v in files[name].items() if k != "enabled"}
            package.writestr(f"macros/{name}.json", json.dumps(data, indent=2) + "\n")
        for name in pictures:
            path = vision.TEMPLATES / f"{name}.png"
            package.writestr(f"templates/{name}.png", path.read_bytes())
            if path.with_suffix(".json").exists():
                package.writestr(f"templates/{name}.json", path.with_suffix(".json").read_bytes())
    return out.getvalue()


def unpack(data):
    """Reads a zip file: ({macro: data}, {picture: (png, info)}). Saves nothing."""
    found, images, infos = {}, {}, {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            entries = package.infolist()
            if len(entries) > MOST_FILES or sum(e.file_size for e in entries) > MOST_BYTES:
                raise ConfigError("This file is too big")
            for entry in entries:
                name = INSIDE.fullmatch(entry.filename)
                if not name:
                    continue
                macro, picture, kind = name.groups()
                content = package.read(entry)
                if kind == "png":
                    images[picture] = content
                    continue
                content = json.loads(content.decode("utf-8"))
                if not isinstance(content, dict):
                    raise ConfigError(DAMAGED)
                if macro:
                    check_macro(content)
                    found[macro] = content
                else:
                    infos[picture] = content
    except (zipfile.BadZipFile, zlib.error, ValueError, NotImplementedError, RuntimeError, EOFError):
        raise ConfigError(DAMAGED) from None
    if not found and not images:
        raise ConfigError("There are no macros or pictures in this file. Choose one made by Export")
    for names in (found, images):
        if len({name.lower() for name in names}) < len(names):  # one file on Windows
            raise ConfigError(DAMAGED)
    if "never" in found:
        raise ConfigError(DAMAGED)
    for name, png in images.items():
        check_picture(name, png, infos.get(name, {}))
    return found, {name: (png, infos.get(name, {})) for name, png in images.items()}


def check_macro(data):
    """Only its outline. Macro itself checks the rest, once it is saved."""
    steps, fine = data.get("steps") or [], isinstance(data.get("collect", {}), dict)
    if not (fine and isinstance(steps, list) and all(isinstance(step, dict) for step in steps)
            and all(isinstance(name, str) for name in
                    [data.get("under") or "", *(step.get("run", "") for step in steps)])):
        raise ConfigError(DAMAGED)


def check_picture(name, png, info):
    def numbers(value, count, low, high):
        return (isinstance(value, list) and len(value) == count
                and all(number(n, low, high) for n in value))

    def number(value, low, high):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high

    size = [int.from_bytes(png[at:at + 4], "big") for at in (16, 20)]
    fine = {"screen": lambda v: numbers(v, 2, 1, 100_000), "area": lambda v: numbers(v, 4, 0, 1),
            "threshold": lambda v: number(v, 0, 1), "offset": lambda v: numbers(v, 2, -10_000, 10_000),
            "colour": lambda v: isinstance(v, bool) or number(v, 0, 255), "blocks": lambda v: v == "screen",
            "size": lambda v: v in ("unknown", "borrowed"), "kind": lambda v: v == "box"}
    if (not png.startswith(b"\x89PNG\r\n\x1a\n") or not all(0 < n <= WIDEST for n in size)
            or not all(key in fine and fine[key](value) for key, value in info.items())):
        raise ConfigError(f"{DAMAGED}: {name}")


def same_macro(one, other):
    """Do they do the same? The switch and the label do not count."""
    def core(data):
        return {k: v for k, v in data.items() if k not in ("enabled", "label")}
    return core(one) == core(other)


def compare_picture(name, png, info):
    """new, same or different, next to the picture of the user with this name."""
    path = vision.TEMPLATES / f"{name}.png"
    if not path.exists():
        return "new"
    side = path.with_suffix(".json")
    mine = read_json(side) if side.exists() else {}
    return "same" if path.read_bytes() == png and mine == info else "different"
