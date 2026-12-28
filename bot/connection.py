"""Finds adb, and the emulator or phone, on Windows, macOS and Linux."""
import glob
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from .config import ConfigError

ADB_PLACES = {
    "win32": [
        r"%ProgramFiles%\Netease\MuMu*\shell\adb.exe",
        r"%ProgramFiles%\Netease\MuMu*\nx_main\adb.exe",
        r"%ProgramFiles%\BlueStacks_nxt\HD-Adb.exe",
        r"C:\LDPlayer\LDPlayer*\adb.exe",
        r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe",
    ],
    "darwin": [
        "~/Library/Android/sdk/platform-tools/adb",
        "/opt/homebrew/bin/adb",
        "/Applications/MuMuPlayer*.app/Contents/**/adb",
    ],
    "linux": ["~/Android/Sdk/platform-tools/adb"],
}
# Where emulators usually listen: MuMu, BlueStacks and LDPlayer, Nox.
PORTS = (16384, 16416, 16448, 7555, 5555, 62001)


def call(adb, *args, timeout=15):
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        return subprocess.run([adb, *args], capture_output=True, check=True,
                              timeout=timeout, **flags).stdout
    except subprocess.CalledProcessError as error:
        text = (error.stderr or error.stdout).decode(errors="ignore").strip()
        raise RuntimeError(f"adb: {text or error}") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError("adb did not answer in time") from None


def find_adb(setting="auto"):
    if setting != "auto":
        if shutil.which(setting):
            return setting
        raise ConfigError(f'adb not found at {setting}. Set "adb" to "auto", or fix the path')
    if shutil.which("adb"):
        return shutil.which("adb")
    for place in ADB_PLACES.get(sys.platform, []):
        place = os.path.expandvars(str(Path(place).expanduser()))
        for match in sorted(glob.glob(place, recursive=True)):
            if os.path.isfile(match):
                return match
    raise ConfigError('adb not found. Install an emulator or Android platform-tools, '
                      'or set "adb" in config.local.json')


def listed(adb):
    lines = call(adb, "devices").decode(errors="ignore").splitlines()[1:]
    return dict(line.split("\t", 1) for line in lines if "\t" in line)


def listening(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def drop_doubles(serials):
    """emulator-5554 and 127.0.0.1:5555 are the same emulator."""
    doubles = {f"127.0.0.1:{int(s[9:]) + 1}" for s in serials if re.fullmatch(r"emulator-\d+", s)}
    return [s for s in serials if s not in doubles]


def find_device(adb, game, setting="auto"):
    if setting != "auto":
        if ":" in setting:
            call(adb, "connect", setting)
        state = listed(adb).get(setting)
        if state != "device":
            raise ConfigError(f"device {setting} is {state or 'not connected'}")
        return setting

    devices = listed(adb)
    if "device" not in devices.values():
        for port in PORTS:
            if listening(port):
                call(adb, "connect", f"127.0.0.1:{port}")
        devices = listed(adb)
    ready = drop_doubles([s for s, state in devices.items() if state == "device"])
    if not ready:
        if "unauthorized" in devices.values():
            raise ConfigError("accept the USB debugging prompt on the phone, then try again")
        raise ConfigError("no emulator or phone found. Is it running, with adb/USB debugging on?")
    if len(ready) > 1:
        ready = [s for s in ready if has_game(adb, s, game)] or ready
    if len(ready) > 1:
        raise ConfigError(f'several devices found: {", ".join(ready)}. '
                          'Set "device" in config.local.json to one of them')
    return ready[0]


def has_game(adb, serial, game):
    try:
        return b"package:" in call(adb, "-s", serial, "shell", "pm", "path", game)
    except RuntimeError:  # pm fails when the app is missing
        return False
