"""Finds adb, and the emulator or phone, on Windows, macOS and Linux."""
import glob
import io
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import ROOT, ConfigError

ADB_PLACES = {
    "win32": [
        r"?:\Program Files\Netease\MuMu*\shell\adb.exe",
        r"?:\Program Files\Netease\MuMu*\nx_main\adb.exe",
        r"?:\Program Files\Netease\MuMu*\nx_device\*\shell\adb.exe",
        r"?:\Program Files\BlueStacks_nxt\HD-Adb.exe",
        r"?:\LDPlayer\LDPlayer*\adb.exe",
        r"?:\Program Files*\Nox\bin\nox_adb.exe",
        r"?:\Program Files\Microvirt\MEmu\adb.exe",
        r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe",
    ],
    "darwin": [
        "~/Library/Android/sdk/platform-tools/adb",
        "/opt/homebrew/bin/adb",
        "/Applications/MuMuPlayer*.app/Contents/**/adb",
    ],
    "linux": ["~/Android/Sdk/platform-tools/adb"],
}
# Where emulators usually listen: MuMu, BlueStacks and LDPlayer, Nox, MEmu.
PORTS = (16384, 16416, 16448, 16480, 7555, 5555, 5557, 5559, 5565, 5575, 62001, 62025, 21503)


# Google does not let others pass adb on, so everyone gets it there. The name of the file, and about how many MB.
GOOGLE = "https://dl.google.com/android/repository/platform-tools-latest-{}.zip"
DOWNLOADS = {"win32": ("windows", 8), "darwin": ("darwin", 17), "linux": ("linux", 10)}
BIGGEST = 100_000_000  # bytes, far more than it is
OWN = ROOT / "platform-tools"  # where get_adb puts it

NO_ADB = ("No emulator found on this computer, and no adb, the program that talks to phones. "
          "Install an emulator such as MuMu or BlueStacks, or Android platform-tools for a phone")


NO_TAPS = ("The phone does not let the bot tap. In its Developer options: on a Xiaomi, Redmi or POCO, switch on "
           "USB debugging (Security settings). On a OnePlus, Oppo or Realme, switch on Disable permission "
           "monitoring. Then restart the phone and press Connect again")


def explain(text):
    """An error of adb in as few words as possible. Android adds where in its own code it happened."""
    if "INJECT_EVENTS" in text:
        return NO_TAPS
    lines = [line.strip() for line in text.splitlines()]
    return " ".join(line for line in lines if line and not line.startswith("at "))


def call(adb, *args, timeout=15):
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        return subprocess.run([adb, *args], capture_output=True, check=True,
                              timeout=timeout, **flags).stdout
    except subprocess.CalledProcessError as error:
        text = explain((error.stderr or error.stdout or b"").decode(errors="ignore"))
        raise RuntimeError(text if text == NO_TAPS else f"adb: {text or error}") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError("adb did not answer in time") from None


def all_adb(setting="auto"):
    """Every adb on this computer, the one from the settings first."""
    found = [setting] if setting != "auto" and shutil.which(setting) else []
    if shutil.which("adb"):
        found.append(shutil.which("adb"))
    drives = [f"{d}:" for d in "CDEFGH" if os.path.exists(f"{d}:\\")] if sys.platform == "win32" else []
    for place in ADB_PLACES.get(sys.platform, []):
        place = os.path.expandvars(str(Path(place).expanduser()))
        for full in [d + place[2:] for d in drives] if place.startswith("?:") else [place]:
            found += [m for m in sorted(glob.glob(full, recursive=True)) if os.path.isfile(m)]
    # The bot's own comes last: an emulator works best with the adb it brings along.
    found += [str(p) for p in (OWN / "adb.exe", OWN / "adb") if p.is_file()]
    return list(dict.fromkeys(found))


def get_adb():
    """Downloads adb from Google, into the folder of the bot."""
    if sys.platform not in DOWNLOADS:
        raise ConfigError("Google has no adb for this kind of computer")
    url = GOOGLE.format(DOWNLOADS[sys.platform][0])
    # Unpacked next to its place, then moved there, so there is never half of it.
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".adb-") as work:
        try:
            with urllib.request.urlopen(url, timeout=30) as answer:
                data = answer.read(BIGGEST + 1)
        except OSError as error:
            raise ConfigError(f"Could not download adb: {getattr(error, 'reason', error)}. "
                              "Check your internet, and try again") from None
        new = Path(work) / OWN.name
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as file:
                if len(data) > BIGGEST or sum(i.file_size for i in file.infolist()) > 5 * BIGGEST:
                    raise ConfigError("What came was far too big for adb, so it was thrown away")
                file.extractall(work, [n for n in file.namelist() if n.startswith("platform-tools/")])
        except zipfile.BadZipFile:
            raise ConfigError("The download was damaged. Try again") from None
        adb = new / ("adb.exe" if sys.platform == "win32" else "adb")
        if not adb.is_file():
            raise ConfigError("There was no adb in the download. Try again later")
        adb.chmod(0o755)
        call(str(adb), "version")
        shutil.rmtree(OWN, ignore_errors=True)
        os.replace(new, OWN)


def find_adb(setting="auto"):
    found = all_adb(setting)
    if not found:
        raise ConfigError(NO_ADB)
    return found[0]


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


def one_each(adb, serials):
    """Every device once. One emulator can listen on several ports."""
    serials = drop_doubles(serials)
    if len(serials) < 2:
        return serials
    kept, seen = [], set()
    for serial in serials:
        # This number is new each time a device starts, and the same on all its ports.
        boot = ask(adb, serial, "cat", "/proc/sys/kernel/random/boot_id")
        if not boot or boot not in seen:
            kept.append(serial)
        seen.add(boot)
    return kept


def find_device(adb, game, setting="auto"):
    if setting != "auto":
        if ":" in setting:
            call(adb, "connect", setting)
        state = listed(adb).get(setting)
        if state != "device":
            raise ConfigError(f"{setting} is {state or 'not connected'}. "
                              "Press Connect to look for others")
        return setting

    devices = listed(adb)
    if "device" not in devices.values():
        devices = connect_emulators(adb, devices)
    ready = one_each(adb, [s for s, state in devices.items() if state == "device"])
    if not ready:
        if "unauthorized" in devices.values():
            raise ConfigError("Accept the USB debugging prompt on the phone, then try again")
        raise ConfigError("No emulator or phone found. Press Connect for help")
    if len(ready) > 1:
        ready = [s for s in ready if has_game(adb, s, game)] or ready
    if len(ready) > 1:
        raise ConfigError(f'Found several devices: {", ".join(ready)}. '
                          'Press Connect to choose one')
    return ready[0]


def connect_emulators(adb, devices):
    """Connects to every emulator that is listening but not in the list yet."""
    with ThreadPoolExecutor(len(PORTS)) as pool:
        open_ports = [p for p, is_open in zip(PORTS, pool.map(listening, PORTS)) if is_open]
    for port in open_ports:
        if f"127.0.0.1:{port}" not in devices:
            try:
                call(adb, "connect", f"127.0.0.1:{port}", timeout=5)
            except RuntimeError:  # something else uses that port
                pass
    return listed(adb)


def ask(adb, serial, *command):
    """A short answer from a device, or nothing."""
    try:
        return call(adb, "-s", serial, "shell", *command, timeout=5).decode(errors="ignore").strip()
    except RuntimeError:
        return ""


def describe(adb, serial):
    if serial.startswith(("emulator-", "127.0.0.1:")):
        return f"Emulator {re.split('[-:]', serial)[-1]}"
    return ask(adb, serial, "getprop", "ro.product.model") or serial


def look_everywhere(adb, game):
    """All devices adb can reach: the ones that work, and the state of the ones that do not."""
    devices = connect_emulators(adb, listed(adb))
    ready = [{"serial": serial, "name": describe(adb, serial), "game": has_game(adb, serial, game)}
             for serial in one_each(adb, [s for s, state in devices.items() if state == "device"])]
    return ready, {s: state for s, state in devices.items() if state != "device"}


def has_game(adb, serial, game):
    try:
        return b"package:" in call(adb, "-s", serial, "shell", "pm", "path", game)
    except RuntimeError:  # pm fails when the app is missing
        return False
