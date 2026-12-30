"""Sends your work to GitHub, and publishes a new version if you want. Double-click publish.bat, or:

    python tools/publish.py

It shows what will happen and asks before anything leaves this computer. Then it watches GitHub until the new
version is really out. Did something go wrong? Start it again: it sees how far it came, and goes on from there.
See "Making a release" in AGENTS.md.
"""
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot import VERSION  # noqa: E402
from bot.update import order  # noqa: E402

PLACE = ROOT / "bot" / "__init__.py"
PAGE = "https://github.com/Hejhejleo/iom-python-tool"
API = "https://api.github.com/repos/Hejhejleo/iom-python-tool"
STARTS = 120     # seconds in which GitHub must start to build. Usually it takes a few
LONGEST = 2400   # and in which it must be done
PAUSE = 20       # between two looks. GitHub allows only 60 in an hour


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


def github(path):
    """What GitHub says, or None if there is no such thing."""
    request = urllib.request.Request(f"{API}/{path}", headers={"User-Agent": "obelisk-bot"})
    while True:
        try:
            with urllib.request.urlopen(request, timeout=20) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            if error.code not in (403, 429) or error.headers.get("X-RateLimit-Remaining") != "0":
                raise
            wait = max(0, int(error.headers["X-RateLimit-Reset"]) - time.time()) + 5
        print(f"GitHub answers only 60 questions an hour, and those are used up. Going on by itself in {wait / 60:.0f} minutes. "
              "You can also close this, and start it again later")
        time.sleep(wait)


def builds(version):
    """Every time GitHub built this version, the newest first."""
    found = github("actions/runs?event=push&per_page=50") or {}
    return [run for run in found.get("workflow_runs", []) if run["head_branch"] == f"v{version}"]


def stage(version):
    """How far a version came: "out", "building", "failed", "sent" (but no build), or "new"."""
    runs = builds(version)
    # One that was out and then deleted still counts. Whoever has it would never be offered the next one.
    if github(f"releases/tags/v{version}") or any(run["conclusion"] == "success" for run in runs):
        return "out"
    if runs:
        return "failed" if runs[0]["status"] == "completed" else "building"
    return "sent" if git("ls-remote", "origin", f"refs/tags/v{version}") else "new"


def look():
    """Stops if this is not the moment to send anything."""
    if git("branch", "--show-current") != "main":
        raise SystemExit("You are not on the main branch. Run: git switch main")
    print("Looking at GitHub...")
    git("fetch", "origin", "main")
    if git("rev-list", "HEAD..origin/main"):
        raise SystemExit("GitHub has newer work than this computer. Run: git pull   and then this again")


def new_version(now):
    """now: the stage of the version there is. As long as it is not out, its number can be used again."""
    while True:
        version = ask("Version", following(VERSION) if now == "out" else VERSION).removeprefix("v")
        if not order(version):
            print("It must look like 0.1.0-beta.3, or 0.1.0 for a full release")
        elif order(version) < order(VERSION):
            print(f"It must not be lower than {VERSION}")
        elif stage(version) == "out":
            print("That one was published before. Take a higher one, or nobody is offered it")
        else:
            return version


def tests_pass():
    print("\nRunning all tests. This takes about a minute...")
    return subprocess.run([sys.executable, "-m", "unittest", "discover", "tests"], cwd=ROOT).returncode == 0


def push(*what):
    # Not hidden, as git may want to ask who you are.
    if subprocess.run(["git", "push", "origin", *what], cwd=ROOT).returncode:
        raise SystemExit("\nIt is saved on this computer, but did not reach GitHub. "
                         "Check your internet, and start this again")


def send_tag(version):
    """The tag is what makes GitHub build. One that is there already does nothing, so that goes first."""
    tag = f"v{version}"
    if stage(version) in ("out", "building"):
        raise SystemExit(f"\nVersion {version} is on its way already. Start this again to see how far it is")
    if git("ls-remote", "origin", f"refs/tags/{tag}"):
        push("--delete", tag)
    git("tag", "--force", tag)
    push(f"refs/tags/{tag}")


def publish(version):
    for last in (False, True):
        if stage(version) == "building":  # it only started late, or this was started twice
            print(f"\nVersion {version} is on its way already")
            watch(version)
            return
        known = {run["id"] for run in builds(version)}
        send_tag(version)
        print("\nWaiting for GitHub to start...")
        end = time.monotonic() + STARTS
        while time.monotonic() < end:
            time.sleep(PAUSE)
            if any(run["id"] not in known for run in builds(version)):
                watch(version)
                return
        if not last:
            print("GitHub did not start. Sending it once more")
    raise SystemExit(f"\nGitHub still did not start, so version {version} is NOT published. Your work is safe there.\n"
                     f"See if GitHub has trouble: https://www.githubstatus.com\nThen start this again and choose 2")


def watch(version):
    """Waits until GitHub is done, and says how it went."""
    print(f"GitHub is testing and building it. This takes about 5 minutes.\n{PAGE}/actions\n"
          "You can close this. Start it again to see how far it is")
    end = time.monotonic() + LONGEST
    while (run := builds(version)[0])["status"] != "completed":
        if time.monotonic() > end:
            raise SystemExit("\nThis takes too long. Look at the page above, and start this again later")
        time.sleep(PAUSE * 2)
    if run["conclusion"] != "success":
        jobs = (github(f"actions/runs/{run['id']}/jobs") or {}).get("jobs", [])
        steps = [step["name"] for job in jobs for step in job["steps"] if step["conclusion"] == "failure"]
        raise SystemExit(f"\nIt did not work, so version {version} is NOT published. Nobody is offered it.\n"
                         f"What went wrong: {', '.join(steps) or run['conclusion']}\nMore about it: {run['html_url']}\n"
                         "Fix it, and start this again. You can use the same version")
    files = [file["name"] for file in (github(f"releases/tags/v{version}") or {}).get("assets", [])]
    if f"obelisk-bot-{version}-windows.zip" not in files:
        raise SystemExit(f"\nGitHub is done, but the download is missing. Look at {PAGE}/releases")
    print(f"\nVersion {version} is out! Everyone with the .exe is offered it from now on.\n{PAGE}/releases/tag/v{version}")


def main():
    look()
    changes = git("status", "--short", "--untracked-files=all")
    waiting = git("log", "--oneline", "origin/main..HEAD")
    now = stage(VERSION)
    print(f"\nThis is version {VERSION}. " + {
        "out": "It is published.", "new": "It is not published yet.",
        "building": "GitHub is building it now.",
        "failed": "GitHub could NOT build it, so it is not published. Choose 2 to try it again.",
        "sent": "It was sent, but GitHub never built it. Choose 2 to send it again."}[now])
    if now == "building":
        watch(VERSION)
        return
    print(f"\nChanged files (?? is new, M is changed, D is deleted):\n{changes}" if changes else "\nNo changed files.")
    if waiting:
        print(f"\nSaved before, but not on GitHub yet:\n{waiting}")
    print("\n1  Save on GitHub. Nobody gets an update\n2  Save and publish a new version. Everyone with the .exe is offered it")
    choice = ask("\n1 or 2? Press Enter to stop")
    if choice not in ("1", "2"):
        raise SystemExit("Stopped. Nothing was changed")
    if choice == "1" and not changes and not waiting:
        raise SystemExit("Everything is on GitHub already")
    version = new_version(now) if choice == "2" else None
    writes = changes or version and version != VERSION  # or there is only something to send again
    text = ask("What changed, in a few words", f"Version {version}" if version else "") if writes else ""
    if writes and not text:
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
    if git("log", "--oneline", "origin/main..HEAD"):
        push("main")
        time.sleep(5)  # GitHub must know the code before it gets a version of it
    if version:
        publish(version)
    else:
        print(f"\nDone. It is on GitHub:\n{PAGE}")


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nStopped")
    except OSError as error:
        raise SystemExit(f"\nCould not ask GitHub how it is going: {getattr(error, 'reason', error)}.\n"
                         f"Start this again in a while, or look at {PAGE}/actions")
