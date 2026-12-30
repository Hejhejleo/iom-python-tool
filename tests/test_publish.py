"""tools/publish.py, with a pretend GitHub: a folder to push to, and made-up answers."""
import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import publish


class GitHub:
    """Builds every new tag. starts: how many tags it misses first. ends: how each build ends."""

    def __init__(self, folder, misses=0, ends=()):
        self.folder, self.misses, self.ends = folder, misses, list(ends)
        self.runs, self.out, self.tags, self.sent = [], {}, {}, 0

    def tick(self):
        lines = subprocess.run(["git", "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/tags"],
                               cwd=self.folder, capture_output=True, text=True).stdout.split("\n")
        tags = dict(line.split() for line in lines if line)
        for run in self.runs:
            if run["status"] != "completed":
                run.update(status="completed", conclusion=self.ends.pop(0) if self.ends else "success")
                if run["conclusion"] == "success":
                    version = run["head_branch"][1:]
                    self.out[run["head_branch"]] = {"assets": [{"name": f"obelisk-bot-{version}-windows.zip"}]}
        for tag in set(tags) - set(self.tags):
            self.sent += 1
            if self.misses:
                self.misses -= 1
                continue
            self.runs.insert(0, {"id": self.sent, "head_branch": tag, "status": "queued", "conclusion": None, "html_url": "page"})
        self.tags = tags

    def __call__(self, path):
        self.tick()
        if path.startswith("releases/tags/"):
            return self.out.get(path.split("/")[-1])
        if path.endswith("/jobs"):
            return {"jobs": [{"steps": [{"name": "Run tests", "conclusion": "failure"}, {"name": "x", "conclusion": "success"}]}]}
        return {"workflow_runs": [dict(run) for run in self.runs]}


class PublishTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root, self.far = Path(temp.name) / "here", Path(temp.name) / "far.git"
        self.run_git("init", "-q", "--bare", "-b", "main", str(self.far), cwd=temp.name)
        self.run_git("clone", "-q", str(self.far), str(self.root), cwd=temp.name)
        for name, value in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.run_git("config", name, value)
        self.run_git("switch", "-q", "-c", "main")
        self.place = self.root / "bot" / "__init__.py"
        self.place.parent.mkdir()
        self.write("1.0.0-beta.2")
        self.run_git("add", ".")
        self.run_git("commit", "-qm", "first")
        self.run_git("push", "-q", "origin", "main")
        self.github = GitHub(self.far)
        self.github.out["v1.0.0-beta.2"] = {"assets": []}
        self.clock = 0

    def run_git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.root, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, version):
        self.place.write_text(f'VERSION = "{version}"\n')

    def sleep(self, seconds):
        self.clock += seconds

    def start(self, *answers, tests=True):
        """Runs it with these answers, and gives everything it said."""
        said, answers = io.StringIO(), iter(answers)
        version = self.place.read_text().split('"')[1]
        push, run = publish.push, subprocess.run

        def pushed(*what):
            push(*what)
            self.github.tick()  # GitHub sees every push, also of a tag that comes back at once
        with contextlib.ExitStack() as stack:
            for name, value in {"ROOT": self.root, "PLACE": self.place, "VERSION": version, "github": self.github,
                                "tests_pass": tests if callable(tests) else lambda: tests, "push": pushed}.items():
                stack.enter_context(mock.patch.object(publish, name, value))
            # Quiet, or it looks as if these tests push something real.
            stack.enter_context(mock.patch.object(publish.subprocess, "run", lambda *args, **more: run(
                *args, **{"capture_output": True, **more})))
            stack.enter_context(mock.patch.object(publish.time, "sleep", self.sleep))
            stack.enter_context(mock.patch.object(publish.time, "monotonic", lambda: self.clock))
            stack.enter_context(mock.patch("builtins.input", lambda _question: next(answers)))
            stack.enter_context(contextlib.redirect_stdout(said))
            try:
                publish.main()
            except SystemExit as error:
                print(error, file=said)
        self.assertEqual(list(answers), [])
        return said.getvalue()

    def tagged(self, version):
        """Is this version on GitHub, with the code that is here?"""
        return self.run_git("rev-parse", f"v{version}", cwd=self.far) == self.run_git("rev-parse", "HEAD")

    def test_publishes(self):
        self.assertIn("1.0.0-beta.3 is out", self.start("2", "", "", "yes"))
        self.assertIn("beta.3", self.place.read_text())
        self.assertTrue(self.tagged("1.0.0-beta.3"))
        self.assertIn("It is published", self.start(""))

    def test_sends_it_again_when_github_does_not_start(self):
        self.github.misses = 1
        said = self.start("2", "", "", "yes")
        self.assertIn("Sending it once more", said)
        self.assertIn("is out", said)

    def test_a_later_start_goes_on_when_github_never_started(self):
        self.github.misses = 2
        self.assertIn("NOT published", self.start("2", "", "", "yes"))
        said = self.start("2", "", "yes")  # nothing changed, so it asks for no words
        self.assertIn("never built it", said)
        self.assertIn("1.0.0-beta.3 is out", said)

    def test_the_same_version_again_after_a_failure(self):
        self.github.ends = ["failure"]
        said = self.start("2", "", "", "yes")
        self.assertIn("NOT published", said)
        self.assertIn("Run tests", said)
        (self.root / "fix").write_text("x")
        said = self.start("2", "", "the fix", "yes")
        self.assertIn("could NOT build", said)
        self.assertIn("1.0.0-beta.3 is out", said)
        self.assertTrue(self.tagged("1.0.0-beta.3"))  # with the fix in it

    def test_goes_on_watching_when_it_was_closed(self):
        self.run_git("tag", "v1.0.0-beta.3")
        self.run_git("push", "-q", "origin", "v1.0.0-beta.3")
        self.write("1.0.0-beta.3")
        self.github.tick()
        self.github.ends = ["success"]
        real, looks = self.github.tick, iter([lambda: None] * 3)
        self.github.tick = lambda: next(looks, real)()
        self.assertIn("1.0.0-beta.3 is out", self.start())

    def test_watches_along_when_started_twice(self):
        def other():
            self.run_git("tag", "v1.0.0-beta.3")
            self.run_git("push", "-q", "origin", "v1.0.0-beta.3")
            looks, real = iter(range(3)), self.github.tick
            real()
            self.github.tick = lambda: None if next(looks, None) is not None else real()
            return True
        said = self.start("2", "", "", "yes", tests=other)
        self.assertIn("on its way already", said)
        self.assertIn("1.0.0-beta.3 is out", said)
        self.assertEqual(self.github.sent, 1)

    def test_goes_on_when_the_push_failed(self):
        away = self.far.with_name("away.git")
        with mock.patch.object(publish, "push", side_effect=SystemExit("no internet")):
            self.assertIn("no internet", self.start("2", "", "", "yes"))
        self.assertFalse(away.exists())
        self.assertIn("1.0.0-beta.3 is out", self.start("2", "", "yes"))

    def test_never_uses_a_published_version_again(self):
        self.start("2", "", "", "yes")
        del self.github.out["v1.0.0-beta.3"]  # deleted on GitHub, but some people have it
        said = self.start("2", "1.0.0-beta.3", "1.0.0-beta.1", "nonsense", "", "", "no")
        for text in ("published before", "not be lower", "must look like", "Nothing was sent"):
            self.assertIn(text, said)
        self.assertIn("beta.3", self.place.read_text())

    def test_only_saves(self):
        (self.root / "new").write_text("x")
        self.assertIn("It is on GitHub", self.start("1", "words", "yes"))
        self.assertEqual(self.run_git("tag", cwd=self.far), "")
        self.assertIn("already", self.start("1"))

    def test_sends_nothing_when_a_test_fails(self):
        before = self.run_git("rev-parse", "main", cwd=self.far)
        self.assertIn("test failed", self.start("2", "", "", tests=False))
        self.assertIn("beta.2", self.place.read_text())
        self.assertEqual(self.run_git("rev-parse", "main", cwd=self.far), before)


class LimitTest(unittest.TestCase):
    def ask(self, *answers):
        with mock.patch.object(publish.urllib.request, "urlopen", side_effect=answers), \
                mock.patch.object(publish.time, "time", return_value=1000), \
                mock.patch.object(publish.time, "sleep") as sleep, contextlib.redirect_stdout(io.StringIO()):
            return publish.github("x"), [call.args[0] for call in sleep.call_args_list]

    def error(self, code, **headers):
        return publish.urllib.error.HTTPError("x", code, "no", {k.replace("_", "-"): v for k, v in headers.items()}, None)

    def test_waits_when_it_asked_too_often(self):
        full = self.error(403, X_RateLimit_Remaining="0", X_RateLimit_Reset="1600")
        self.assertEqual(self.ask(full, io.BytesIO(b'{"a": 1}')), ({"a": 1}, [605]))

    def test_other_errors(self):
        self.assertEqual(self.ask(self.error(404)), (None, []))
        with self.assertRaises(OSError):
            self.ask(self.error(403))


if __name__ == "__main__":
    unittest.main()
