"""Sends your work to GitHub, and publishes a new version if you want. Double-click publish.bat, or:

    python tools/publish.py

It shows what will happen and asks before anything leaves this computer. See "Making a release" in AGENTS.md.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import VERSION  # noqa: E402
from bot.update import order  # noqa: E402

PLACE = ROOT / "bot" / "__init__.py"
PAGE = "https://github.com/Hejhejleo/iom-python-tool"


def git(*args, check=True):
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and done.returncode:
        raise SystemExit(f"git {args[0]} did not work:\n{done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.rstrip()


def following(version):
    """The next version: one beta further, or one further in the last number."""
    start, last = re.fullmatch(r"(.*?)(\d+)", version).groups()
    return f"{start}{int(last) + 1}"


def ask(question, usual=""):
    return input(f"{question}{f' [{usual}]' if usual else ''}: ").strip() or usual


def look():
    """Stops if this is not the moment to send anything."""
    if git("branch", "--show-current") != "main":
        raise SystemExit("You are not on the main branch. Run: git switch main")
    print("Looking at GitHub...")
    git("fetch", "origin", "main", "--tags")
    if git("rev-list", "HEAD..origin/main"):
        raise SystemExit("GitHub has newer work than this computer. Run: git pull   and then this again")


def new_version():
    # This one may not be out yet, such as after a test that failed on GitHub.
    out = git("tag", "--list", f"v{VERSION}")
    while True:
        version = ask("Version", following(VERSION) if out else VERSION).removeprefix("v")
        if not order(version):
            print("It must look like 0.1.0-beta.3, or 0.1.0 for a full release")
        elif order(version) < order(VERSION):
            print(f"It must not be lower than {VERSION}")
        elif git("tag", "--list", f"v{version}"):
            print("That one was published before. Take a higher one, or nobody is offered it")
        else:
            return version


def tests_pass():
    print("\nRunning all tests. This takes about a minute...")
    return subprocess.run([sys.executable, "-m", "unittest", "discover", "tests"], cwd=ROOT).returncode == 0


def send(version):
    """Pushes main and the tag: both or neither, so a version on GitHub always has its code."""
    names = ["main"]
    if version:
        git("tag", f"v{version}")
        names.append(f"v{version}")
    # Not hidden, as git may want to ask who you are.
    if subprocess.run(["git", "push", "--atomic", "origin", *names], cwd=ROOT).returncode:
        raise SystemExit(f"\nIt is saved on this computer, but did not reach GitHub. To try again, run:\n"
                         f"git push --atomic origin {' '.join(names)}")


def main():
    look()
    changes = git("status", "--short", "--untracked-files=all")
    waiting = git("log", "--oneline", "origin/main..HEAD")
    print(f"\nThis is version {VERSION}.")
    print(f"\nChanged files (?? is new, M is changed, D is deleted):\n{changes}" if changes else "\nNo changed files.")
    if waiting:
        print(f"\nSaved before, but not on GitHub yet:\n{waiting}")
    print("\n1  Save on GitHub. Nobody gets an update\n2  Save and publish a new version. Everyone with the .exe is offered it")
    choice = ask("\n1 or 2? Press Enter to stop")
    if choice not in ("1", "2"):
        raise SystemExit("Stopped. Nothing was changed")
    if choice == "1" and not changes and not waiting:
        raise SystemExit("Everything is on GitHub already")
    version = new_version() if choice == "2" else None
    text = ask("What changed, in a few words", f"Version {version}" if version else "") if changes or version else ""
    if (changes or version) and not text:
        raise SystemExit("It needs a few words. Nothing was changed")
    before = PLACE.read_bytes()
    saved = False
    try:
        if version:
            PLACE.write_bytes(before.replace(f'"{VERSION}"'.encode(), f'"{version}"'.encode(), 1))
        if not tests_pass():
            raise SystemExit("\nA test failed, so nothing was sent. Fix that first")
        what = f"PUBLISH version {version} for everyone" if version else "save this on GitHub"
        if ask(f"\nAll tests passed. Type yes to {what}").lower() != "yes":
            raise SystemExit("Stopped. Nothing was sent")
        if git("status", "--short"):
            git("add", "--all")
            git("commit", "-m", text)
        saved = True
    finally:
        if not saved:
            PLACE.write_bytes(before)
    send(version)
    print(f"\nDone. GitHub now tests, builds and publishes it, in some minutes. Follow it here:\n{PAGE}/actions"
          if version else f"\nDone. It is on GitHub:\n{PAGE}")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nStopped")
