"""Finds a newer release on GitHub, and puts it in place of the .exe. Never by itself: the user presses a button.

A program cannot be replaced while it runs. So the new one is unpacked in .update, started from there as
"ObeliskBot.exe update", and the old one closes. The new one then copies itself over the old one and starts that.
Everything the user made stays: macros, pictures, config.local.json and other files are not in a release.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

from . import VERSION, config
from .config import ConfigError

RELEASES = "https://api.github.com/repos/Hejhejleo/iom-python-tool/releases"
FILES = "https://github.com/Hejhejleo/iom-python-tool/releases/download/"
BIGGEST = 300_000_000  # bytes, far more than it is
NEW = config.ROOT / ".update"
PROGRAM, INSIDE = "ObeliskBot.exe", "_internal"
OLD = ".old"             # added to the names of the old program until the new one is complete
KEPT = "before-update"   # what people may have changed by hand goes here before it is replaced


def order(version):
    """To compare versions: 0.1.0-beta.2 is before 0.1.0-beta.10, which is before 0.1.0. None if it is not one."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:-beta\.(\d+))?", str(version))
    if not found:
        return None
    *numbers, beta = found.groups()
    return (*map(int, numbers), float("inf") if beta is None else int(beta))


def _get(url, most, timeout=30):
    request = urllib.request.Request(url, headers={"User-Agent": "obelisk-bot"})  # GitHub wants some name
    with urllib.request.urlopen(request, timeout=timeout) as answer:
        data = answer.read(most + 1)
    if len(data) > most:
        raise ConfigError("What came was far too big, so it was thrown away")
    return data


def newest():
    """The newest release if it is newer than this one, as {version, page, file, digest, size}, or None."""
    best = None
    for release in json.loads(_get(RELEASES, 5_000_000, 10)):
        version = str(release["tag_name"]).removeprefix("v")
        if release["draft"] or not order(version) or order(version) <= order(best["version"] if best else VERSION):
            continue
        for asset in release["assets"]:
            if asset["name"] == f"obelisk-bot-{version}-windows.zip":
                best = {"version": version, "page": release["html_url"], "file": asset["browser_download_url"],
                        "digest": asset.get("digest"), "size": asset["size"]}
    return best


def fetch(release):
    """Downloads a release, checks it, and unpacks it. Gives the new program, ready to start."""
    if not release["file"].startswith(FILES) or not str(release["digest"]).startswith("sha256:"):
        raise ConfigError("This release cannot be checked. Get it from its page instead")
    try:
        data = _get(release["file"], BIGGEST)
    except OSError as error:
        raise ConfigError(f"Could not download it: {getattr(error, 'reason', error)}. "
                          "Check your internet, and try again") from None
    if hashlib.sha256(data).hexdigest() != release["digest"].removeprefix("sha256:"):
        raise ConfigError("The download was damaged. Try again")
    try:
        shutil.rmtree(NEW, ignore_errors=True)
        with zipfile.ZipFile(io.BytesIO(data)) as file:
            if sum(i.file_size for i in file.infolist()) > 5 * BIGGEST:
                raise ConfigError("What came was far too big, so it was thrown away")
            file.extractall(NEW)
    except zipfile.BadZipFile:
        raise ConfigError("The download was damaged. Try again") from None
    except OSError as error:
        raise ConfigError(f"Could not write in the folder of the bot: {error.strerror}") from None
    program = NEW / "obelisk-bot" / PROGRAM
    if not program.is_file() or not (program.parent / INSIDE).is_dir():
        raise ConfigError("There was no program in the download. Get it from its page instead")
    return program


def start(program, *args):
    """Starts a program of its own, in its own window, that goes on when this one closes."""
    # Without this it would think that it is a part of this program, and use its files.
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen([str(program), *args], cwd=Path(program).parent, env=env, close_fds=True,
                     creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


def _patient(action, seconds):
    """The old program needs a moment to close, and virus scanners keep new files open for a while."""
    end = time.monotonic() + seconds
    while True:
        try:
            return action()
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.3)


def _closed(program):
    with open(program, "r+b"):  # Windows refuses this while it runs
        pass


def _remove(path):
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def replace(new, home, patience=60):
    """Puts the program in new in the place of the one in home. If that fails, the old one is back."""
    new, home = Path(new), Path(home)
    _patient(lambda: _closed(home / PROGRAM), patience)
    parts = (INSIDE, PROGRAM)
    for name in parts:  # left from an update that was cut off
        _remove(home / (name + ".new"))
        if (home / name).exists():
            _remove(home / (name + OLD))
    moved = []
    try:
        # All of it is copied first, so that the swap itself is only a few renames.
        shutil.copytree(new / INSIDE, home / (INSIDE + ".new"))
        shutil.copy2(new / PROGRAM, home / (PROGRAM + ".new"))
        for name in parts:
            _patient(lambda: os.replace(home / name, home / (name + OLD)), patience / 4)
            moved.append(name)
            _patient(lambda: os.replace(home / (name + ".new"), home / name), patience / 4)
    except OSError:
        for name in moved:
            _remove(home / name)
            os.replace(home / (name + OLD), home / name)
        for name in parts:
            _remove(home / (name + ".new"))
        raise
    for path in sorted(new.rglob("*")):
        part = path.relative_to(new)
        if path.is_file() and part.parts[0] not in parts:
            _put(path, home / part, home / KEPT / part)
    for name in parts:
        _remove(home / (name + OLD))


def _put(path, place, kept):
    if place.exists():
        # A picture of the user is never replaced, not even one that came with the bot.
        if "templates" in place.parts[-3:-1] or place.read_bytes() == path.read_bytes():
            return
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(place, kept)
    place.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, place)


def finish():
    """What the new program does, from its place in .update."""
    if not config.PACKED or config.ROOT.parent.name != NEW.name:
        raise ConfigError("This is only for updates. Start the bot without it")
    home = config.ROOT.parent.parent
    print(f"Updating to {VERSION}. A new window opens in a moment...")
    try:
        replace(config.ROOT, home)
    except OSError as error:
        if (home / PROGRAM).exists():
            start(home / PROGRAM)
        raise ConfigError(f"The update did not work, so you still have the old version: {error}") from None
    start(home / PROGRAM)


def tidy():
    """Throws away what an update left behind, as soon as the program in there has closed."""
    for _ in range(20 if possible() else 0):
        shutil.rmtree(NEW, ignore_errors=True)
        if not NEW.exists():
            return
        time.sleep(1)


def possible():
    return config.PACKED and sys.platform == "win32"
