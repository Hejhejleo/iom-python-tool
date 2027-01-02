# For agents working on this repo

A bot for the mobile game Idle Obelisk Miner. It looks at screenshots over adb, finds small pictures in
them, and taps. Users make their own macros in a window, by clicking on screenshots. `README.md` is the
user manual and describes the file formats: read it first.

## What matters here
1. **Users extend it, without code.** The event changes every month. Before you add code for one screen,
   ore or button, check whether a guide (`guides/*.json`) or a general tool in the window covers it.
2. **It never taps the wrong thing.** A tap can spend gems. See the safety rules below.
3. **It starts empty.** Do not ship macros or pictures. `macros/` and `templates/` hold the user's own
   work, are not in git, and may be the only copy: do not change or delete them.
4. **Any device.** Windows is the main target, with emulators or a phone, in any screen size. Do not
   assume pixel sizes (use `vision.game_scale`) or how one account looks.
5. **Simple to use.** Plain, short words in the window, one clear next step, and errors that say what to do.

## Run and test
    python -m pip install -r requirements.txt       # Python 3.10 or newer, only opencv-python and numpy
    python -m unittest discover tests               # all tests, about a minute
    python -m unittest tests.test_bot.MacroTest     # one group
    python -m tests.pretend                         # the window, on a pretend phone and game

**Use the pretend game for anything in the window.** Open the address it prints. It uses a temporary
folder, plays through the game while you record, and prints what each tap hits. `SPENDS GEMS` there is a
bug. `--popups` shows popups. `--devices none`, `two`, `unauthorized` or `no-adb` try Connect. It is only a drawing, so finding and clicking
icons should also be checked on real screenshots, if the user has some.

The page has no build step, so reload to see a change. Restart after changing Python. Syntax check:
`node --check --input-type=module < bot/web/guide.js`.

`python main.py` reaches a real device if there is one. Ask the user before you tap on it.

## Where things are
| | |
|---|---|
| `bot/connection.py`, `device.py` | finding adb and the device; screenshots, taps |
| `bot/vision.py` | pictures (`Template`) and finding them (`find`) |
| `bot/shapes.py` | finds pictures with see-through parts, fast |
| `bot/macros.py` | `Macro`: steps, menus (`screen`, `under`), and the checks before a tap |
| `bot/collect.py` | `Collector`: a macro that keeps tapping ores and falling things |
| `bot/engine.py` | `Session`: one run, all macros in turn on one thread |
| `bot/log.py` | `Detail`: a line for **Details** in the window. All other lines are for **Activity** |
| `bot/rehearse.py` | tries a macro on a recording. Must agree with what `macros.py` really does |
| `bot/trial.py` | **Try it**: one real round of a macro, with an event for everything it does. Only listens in on `macros.py` |
| `bot/live.py` | **Click it once**: presses what the user clicks, with the checks of a macro, and remembers it. `bot/web/live.js` makes the steps of it (`compose`) |
| `bot/panels.py` | finds boxes such as popups, whatever is in them: a picture with `"kind": "box"` |
| `bot/pointer.py`, `finder.py` | the box around a click, its `outline`; finding icons in a recording |
| `bot/sizer.py` | finds a picture from a file in a screenshot, at any size |
| `bot/share.py` | export and import: what a macro needs, and checking a file that may come from anyone |
| `bot/studio.py` | `Studio`: everything the window can ask for |
| `bot/update.py` | finds a newer release, and lets the .exe replace itself |
| `bot/server.py` | the local web server, and its key |
| `bot/web/` | the page, plain JavaScript modules. `app.js` starts it, `ui.js` has the helpers |
| `bot/web/choose.js` | saving a picture (screen, name), and choosing one there is |
| `bot/web/labels.js` | the label of a macro, which groups the first page. Only for show |
| `bot/web/files.js` | pictures from files, and asking if the size found is right |
| `bot/web/share.js` | the windows of Export and Import |
| `bot/web/guide.js` | asks a guide's questions and fills in its macro (`fill`) |
| `guides/` | the guides themselves |
| `bot/features/` | for behaviour a macro cannot do, in Python. Empty now |

**Page and Python:** every public method of `Studio` is a request, `api('save_macro', {...})` in
JavaScript. So a public method is reachable from the page: start helpers with `_`. Raise `ConfigError`
for mistakes a user can fix, the page shows its text. News goes the other way over `/events`: `pulse()`
has the small things that change all the time, and a higher `revision` makes the page read `state()` again.

**Settings:** `config.json` is shared, `config.local.json` is this computer's and wins. Switches go in
the local one.

## Safety rules to keep
- **Start** and **Try it** really tap. There is no practice mode, the owner did not want it. So the checks
  below are all there is: do not weaken them.
- No blind taps: a macro taps only a picture it sees, once, in its place, in two screenshots in a row.
  Swipes need a screen too. Only collectors tap from one screenshot, and stay inside their area.
- Pictures in `templates/never` block taps on and near them. `gem_price` is shipped for this reason.
- The game must be the app in front. Limits on taps per run and on failures in a row stay.
- An import is not trusted (`share.unpack`), overwrites nothing without a choice, and comes switched off.
- When unsure, the bot does nothing and says why in the log.
- The window listens on 127.0.0.1 only, and needs its key.

## Making a release
The owner double-clicks `publish.bat` (`tools/publish.py`), which does all of this after asking, and watches GitHub until it is
out. After any failure, start it again: it goes on from there, with the same version. By hand:
1. Change `VERSION` in `bot/__init__.py`, run all tests, commit and push. Only when the owner asks.
   A version that is not good yet also reaches the people who ticked **Always update by itself**, without a question.
2. Push the tag `v<version>`, after and not together with the code: the first time, GitHub did not start for both at once. `.github/workflows/release.yml` then runs the tests, makes both downloads and publishes them.
   **Every .exe out there offers it at once**, so tag only what is ready. A version with a `-` is a pre-release.
3. By hand: `python tools/release.py --exe` makes the downloads in `dist/`. It needs PyInstaller.
   Never zip the folder itself: it has the owner's macros, pictures and device in it.

`bot/update.py` depends on the names in a release: `obelisk-bot-<version>-windows.zip`, with `obelisk-bot/ObeliskBot.exe` and
`_internal` in it, and on `ObeliskBot.exe update`. The old .exe out there cannot be changed any more, so keep those as they are.

## Changing things
- **A new kind of step:** `STEP_KEYS` and `_step` and `words` in `macros.py`, `rehearse.py`, `trial.py`, `sentence` in `ui.js`,
  the editor, the README table, and a test.
- **A new key with pictures in a step:** also `PICTURE_KEYS` in `macros.py`, or an export leaves them out.
- **A new setting of a picture:** `KEYS` in `vision.py`, and `check_picture` in `share.py`.
- **A new guide:** a file in `guides/`, see "Add a guide" in the README. A test checks that its answers
  and questions match. Try it on the pretend game.
- **A new page:** a function in `bot/web/`, listed in `PAGES` in `app.js`.
- Fix a bug with a test that fails first. Match the style: small functions, comments that say why.
- Update the README when users see a difference, and this file when agents would.

## Good to know
- What is in a `"kind": "box"` is not known, so a tap on it goes to an empty spot (`Hit.empty`), never to its middle.
- `device.now` is what the banner in the window shows. A macro that looks and finds nothing to do must not log
  anything important, as many look every few seconds: a step is logged from the first tap on (`Macro._announce`).
- Pictures survive only about 5% difference in size. That is why users make their own.
- A picture is `<screen of the game>/<what it is>`, such as `shop/claim_button`. Never name one after
  the macro or its role in it. A see-through part of the png is its mask (`Template.mask`).
- A picture from a file has `"size": "unknown"` (`Template.ready`) and must match nothing, until the user
  agrees with what `sizer.py` found. Then the pixels from the game take its place. For rare things the size can
  come from another picture instead (`Studio.use_size`, `"size": "borrowed"`), by area, as one may be turned.
- A `run` step builds the other macro inside this one (`Macro.called`), with its own checks and tap limit. In circles
  is refused. In Try it, `Followed` passes its events on under the step that runs it.
- Spinning things (`collect.Spinning`) are found by the pixels inside their shape, at every 10 degrees. Falling ones count after two
  looks, if they go down. Flying ones may go any way, so they need three looks on a line.
- `under` does two things: the parent must be switched on and, if it has a `screen`, be open.
- The game ignores instant taps, so a tap is an 80 ms swipe that stays put.
- adb is not in the downloads: Google does not let others pass it on. `connection.get_adb` gets it, only when the user presses the button.
- In the .exe (`config.PACKED`), `config.ROOT` is the folder of the .exe. The code and `bot/web` are packed away in `_internal`.
- On Windows, `adb` programs of different emulators can stop each other's server.
- This repo is public: no screenshots of someone's account, device addresses, or personal details.
