"""Makes the downloads for a release, in dist/. See "Making a release" in AGENTS.md.

    python tools/release.py          the code, for people with Python
    python tools/release.py --exe    also a Windows program that needs no Python (needs PyInstaller)

Both come from the last commit, never from the folder itself: that has the owner's macros and pictures in it.
"""
import argparse
import importlib.metadata
import io
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import VERSION  # noqa: E402

BESIDE = ("config.json", "guides", "templates", "README.md", "LICENSE")  # next to the .exe, as people may look at them


def code(commit):
    """The files of a commit, as a zip."""
    return subprocess.run(["git", "archive", "--format=zip", "--prefix=obelisk-bot/", commit],
                          cwd=ROOT, check=True, capture_output=True).stdout


def licenses(folder):
    """Those of Python and the packages in the program, which have to come along with it."""
    folder.mkdir()
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", folder / "python.txt")
    for package in ("opencv-python", "numpy"):
        found = [f for f in importlib.metadata.files(package)
                 if ".dist-info" in f.parts[0] and f.name.upper().startswith("LICENSE")]
        if not found:
            raise SystemExit(f"{package} has no license file to put in")
        for file in found:
            shutil.copy2(file.locate(), folder / f"{package}-{file.name}")


def program(source, target, work):
    """Packs the code in source, with Python in it. A folder, not one file: it starts faster, and
    virus scanners trust it a bit more."""
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--console", "--name", "ObeliskBot",
                    "--add-data", f"{source / 'bot' / 'web'};bot/web", "--collect-submodules", "bot",
                    "--distpath", str(work / "out"), "--workpath", str(work / "build"), "--specpath", str(work),
                    str(source / "main.py")], cwd=source, check=True)
    folder = work / "out" / "ObeliskBot"
    for video in folder.rglob("opencv_videoio_ffmpeg*.dll"):
        video.unlink()  # big, and only for video files
    licenses(folder / "licenses")
    for name in BESIDE:
        if (source / name).is_dir():
            shutil.copytree(source / name, folder / name)
        elif (source / name).exists():
            shutil.copy2(source / name, folder / name)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as file:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                file.write(path, Path("obelisk-bot") / path.relative_to(folder))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exe", action="store_true")
    parser.add_argument("--commit", default="HEAD")
    options = parser.parse_args()
    (ROOT / "dist").mkdir(exist_ok=True)
    data = code(options.commit)
    made = [ROOT / "dist" / f"obelisk-bot-{VERSION}-python.zip"]
    made[0].write_bytes(data)
    if options.exe:
        made.append(ROOT / "dist" / f"obelisk-bot-{VERSION}-windows.zip")
        with tempfile.TemporaryDirectory() as work:
            zipfile.ZipFile(io.BytesIO(data)).extractall(work)
            program(Path(work) / "obelisk-bot", made[1], Path(work))
    for path in made:
        print(f"{path}  {path.stat().st_size / 1e6:.1f} MB")
