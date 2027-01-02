# Obelisk Bot (beta)

Taps for you in the mobile game Idle Obelisk Miner. You make your own macros in a window, by clicking on screenshots
of your game: claim the freebies, stay in the event, collect ores, or anything else you can point at. No code needed.

It looks at the screen of an Android emulator or phone, finds the pictures you chose, and taps them. It does not change
the game or read its memory. Runs on Windows, and should on macOS and Linux.

**Before you use it**
- This is a hobby project, not made or approved by the makers of the game. Bots can be against the rules of a game, and
  could cost you your account. Using it is your own risk.
- It really taps. It has checks to keep it from spending gems, but no check is perfect: see
  [what keeps it from tapping the wrong thing](#what-keeps-it-from-tapping-the-wrong-thing), and use **Try it** on each
  new macro first.
- It is a beta. Things can break or change. Use **Export** now and then to keep your macros safe.

## Install
You need an Android emulator such as MuMu, BlueStacks or LDPlayer. The bot uses the `adb` program that comes with it.
You can also use a real phone, see [Use a real phone](#use-a-real-phone).

**Windows**
1. Get `obelisk-bot-…-windows.zip` from the [newest release](https://github.com/Hejhejleo/iom-python-tool/releases).
2. Unpack all of it, to a folder you will keep, such as one in Documents. It does not work from inside the ZIP.
3. Double-click `ObeliskBot.exe`. Windows may warn, as it does not know this program. If you trust it, press **More info**,
   then **Run anyway**. If you would rather not, use the Python one below, where you can read all the code.

**Windows, with Python:** get [Python](https://www.python.org/downloads/) 3.10 or newer, and `obelisk-bot-…-python.zip` from
the same page, or use `git clone`. Then double-click `start.bat`. The first time it installs what it needs, in this
folder only.

**macOS and Linux:** the same Python and ZIP. Then, in the folder of the bot:

    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python main.py

**A newer version:** `ObeliskBot.exe` looks on GitHub when it opens, and says so when there is one. Press **Update** and it
replaces itself. Tick **Always update by itself**, and it does so without asking when it opens. To change that later, press
the small word **beta** at the top. Your macros, pictures and settings stay. Did you change `config.json` or a guide by hand? Your old one is then
in the folder `before-update`. With Python, unpack the new ZIP over the old folder, or use `git pull`. Up to 0.1.0-beta.2 the
.exe cannot do this yet, so also unpack the ZIP by hand there.

There are more commands. On Windows, `.\start.bat run` or `.\ObeliskBot.exe run` does the same as these, and so on:

    python main.py          # the window
    python main.py run      # no window, Ctrl+C stops
    python main.py check    # what does it recognise right now? also writes screen.png

Working on the code, or an AI agent? See [AGENTS.md](AGENTS.md).

## Getting started
1. Start the emulator, or plug in the phone with USB debugging on, and open the game.
2. Press **Connect**. The bot finds the device. If there are several it asks which one, and if there is
   none it says what to check.
3. Choose what it should do, such as *Claim the freebies*, *Open the event and stay in it* or *Collect
   ores, falling things and stars*. It asks a few questions, and you click the answers in the game's own
   pictures.
4. Press **Try it** to see it work once, step by step.
5. Press **Start**.

The bot starts empty. Everything it knows comes from your own screen, so it fits your device. What you
make stays on your computer, in `macros/` and `templates/`, and is not in git.

The window is a page that only this computer can open. With Edge or Chrome it gets a window of its
own, otherwise it opens in your browser. Closing it stops the bot.

While it runs, **Activity** shows the macro and the step it is at, and below that what it did and what stopped it.
**Details** has every tap and how alike the picture was, to find out why something went wrong.
Scroll up in a log to read, and it stands still. A button there takes you back to the newest line.

**Start really taps**, everything that is switched on. So try each new macro once first.

## Click it once
The easiest way to make a macro. Press **+ New**, then **Click it once**. Your game shows on the right.
1. Click what the bot should press. Check the box around it, and choose **Press it**. The bot presses it in the game, and
   shows what the game looks like then. Every press is a step.
2. Is it further down in a list? **Scroll down**. The first time you also click something that stays in place, such as the
   title, so that the bot knows where it is.
3. **Only if it is there** is for things that are not always there. Without it, the macro stops when one is missing.
4. Press **That is all**. Say which screen each picture is on, change the names if you like, and save.

It fills in the rest: after each press the macro waits for what came up next. It presses only what a macro could press too,
so nothing on or near a never-tap picture. **It really presses**, so do not click what you do not want to happen.

## Use a real phone
An emulator is the easiest: no settings to change, and your phone stays free. But a phone works too, and has your
progress in the game already. Nothing gets installed on it, and it does not need root.

**1. Turn on developer mode**, once. In the phone's **Settings**, find the line below and tap it 7 times, until it says you are a
developer. It may ask for your PIN. After that there is a new menu, **Developer options**.

| Phone | Tap this 7 times | Developer options is then in |
|---|---|---|
| Samsung | About phone › Software information › **Build number** | Settings, at the very bottom |
| Google Pixel | About phone › **Build number** | System |
| Xiaomi, Redmi, POCO | About phone › **OS version** or **MIUI version** | Additional settings |
| OnePlus, Oppo, Realme | About device › Version › **Build number** | System, or Additional settings |

Other phones, or not there? Search for *build number* in Settings.

**2. Switch on USB debugging** in **Developer options**.
- Samsung, and it is grey? **Auto Blocker** stops it, under **Security and privacy**. It protects your phone, so switch it back
  on when you are done with the bot.
- Xiaomi, Redmi and POCO: also switch on **USB debugging (Security settings)**, or the bot cannot tap. The phone may want a Mi
  account and a SIM card for that.
- OnePlus, Oppo and Realme: if the bot cannot tap, also switch on **Disable permission monitoring**.
- Did you change one of the last two? Restart the phone.

**3. Plug it in** with a cable that can send files, and unlock it. If it asks what to use USB for, pick **Transferring files**.
You do not need USB tethering.

**4. Open the game, and press Connect** in the bot. The phone asks **Allow USB debugging?** Press **Allow**. No question? Pull
out the cable and put it back.

The bot needs `adb`, the program that talks to phones. Emulators bring it along. If there is none on your computer, the bot
shows **Get adb**: it downloads Android platform-tools from Google, into the folder of the bot. You can also
[get it yourself](https://developer.android.com/tools/releases/platform-tools) and put its folder in your PATH.

- Not found? Try another cable. On Windows, some phones need a USB driver from their maker.
- Keep the screen on while the bot runs. **Stay awake** in the Developer options does that.
- USB debugging lets a computer do a lot with your phone. Only allow computers you trust, and switch it off when you do
  not need it.

## Try it
**Try it** runs one macro one time in the game, and tells about every step: what it saw, how alike it was,
where it tapped, and why it stopped. Click a line to see the screenshot of that moment, with a red dot
where it tapped or an arrow where it scrolled. A red box is what came closest when it found nothing.

- **Ask me before every tap** shows the next tap first, and waits for your yes.
- A collector has no end, so it runs for 10 seconds.
- The screenshots stay on the right when you press **Edit**, so you can pick a better picture from them.
  They take the place of your last recording.

## How it works
- A **picture** is a small piece of a screenshot. It is how the bot recognises things.
- A **macro** says in which order to tap which pictures. A **collector** keeps tapping everything
  that looks like its pictures. Both are in the list on the first page, with a switch.
- A **menu** is a macro that opens a menu of the game. Macros **inside** it only run while that menu is
  open. Press **+ Add inside** on it to make one.
- **What it does** shows any of them in words and pictures. **Edit** changes it.

### Labels
Many macros? Press **+ Label** on one, and type a label or click one you have. Macros with the same label are shown
together, like in a folder. Click its name to close or open it. A macro has one label at most, and it changes nothing
about what the macro does. Macros inside a menu stay with that menu, unless you give them a label too.

### Copies, and all off
**Duplicate** makes a copy of a macro, to change into something similar. It uses the same pictures and is switched off.
**Switch all off** at the top switches off everything at once. Press **Undo** to get it back as it was.

## Export and import
**Export**, at the top of the first page, puts macros in one `.zip` file: to keep safe, for another computer, or for someone
else. Tick one macro, several, a whole label, or **Everything**. What they need comes along by itself: their pictures,
the macros they run, the menu they are inside, and your never-tap pictures. If you tick a macro that opens a menu, the
macros inside that menu come along too. There is a tick to leave them out.

**Import** shows what is in such a file before it adds anything.
- Nothing of yours changes unless you choose it. Is there another macro with the same name? Then you can keep both. For a
  picture you see both, next to each other.
- New macros come switched off. **Undo** takes everything out again.
- A macro that cannot work here is left out, and it says why.
- Pictures from another device may not match well on yours. **Find on the screen now** on the Pictures page shows
  which ones do. Replace the others.
- A file from someone else can tap anything in your game that it has a picture of. So look at **What it does** first, and use
  **Try it** with **Ask me before every tap**.

The address of your device and your switches are not in the file.

## Add icons
The bot can look for icons by itself, one screen of the game at a time: **Pictures**, then **+ Add icons**.
You do not need this for the guides, which collect the pictures they need.
1. Choose which screen it is, and open it in the game.
2. Press **Find icons**. The bot watches for a few seconds and shows what it found. It taps nothing.
3. Tick what you want to keep, and say what it is, such as *gold ore*. Tick **Never tap this** for buttons that cost
   something. Pictures you have already are not shown again, so this also shows what is new.
4. Go on to a collector or macro with them, or do another screen.

It looks for things that stand out and stay in place, that there are several of, or that fall. It
does not know what they are, so enemies and scenery show up too.

**Something missing?** Click it in the screenshot, for example a button with text or a picture in
it. The bot works out the box around it. Is the box wrong?
- **Smaller** and **Bigger** go through other guesses, such as only the picture in a button.
- Drag a side or corner, drag the middle to move it, or click again on a better spot.
- Arrow keys move it a little. With Shift they change its size.
- Or draw the box yourself.

**Not a box?** Press **Cut out its shape**. The bot finds the outline, and what is pink does not count.
Drag over it to **Take away** more, or to **Add back**. What is behind the thing then no longer
matters, which is good for ores, baubles and anything else on scenery that changes.

**Box or shape** does the same for an icon it found. **Click them myself** skips the search.

## Pictures from files
Icons you have as an image, for example from the game's wiki, can be used too: **Pictures**, then **+ From files**.
1. Choose the files, drop them there, or copy a picture and press Ctrl+V. Best is only the thing itself, on a
   see-through background.
2. They are **not ready yet**: the game draws them bigger, and how much depends on your device. Until then the bot does
   not see them. Open the screen in the game where they show, and press **Find their size**. Nothing gets tapped.
3. The bot shows your file next to what it found. Tick what is the same thing. From then on it uses the real one from
   your game, as with any other picture.

It does not find things that are turned, such as falling ones, greyed out, or partly covered.

**Too rare to wait for?** Click the picture, then **Same size as...**, and choose something you have already that is
about as big in the game, such as the normal snowflake for a rainbow one. Then it is ready without having been on your
screen. It is less sure than a picture from your own game, so replace it once you have seen the real one.

## Make something without a guide
Press **+ New**, and choose *press buttons* or *collect things* at the bottom. Then:
1. Press **Record**, do it once by hand in the game, and stop the recording.
2. **Its screen**: click something only that screen has, such as its title.
3. Press buttons: **+ Add a step** for each button. Click a step for more, such as what must appear
   after it.
   Collect things: draw where it may tap, then click one of each kind of ore (stays still) and
   snowflake (falls). **Find them for me** suggests them from your recording. Gold versions need
   their own picture.
4. **Test** tries it on your recording and shows where it would tap. Nothing gets tapped.
5. **Save**, then switch it on.

### Build bigger ones from small ones
Make small macros for things you do often, such as opening the shop or closing a window. In another macro, press
**+ Add a step**, then **Run another macro**. It does all steps of that one, then goes on with its own.
- The small one does not need to be switched on. Its switch and *how often* are only for when it runs by itself.
- It keeps its own screen, limits and checks. Is its screen not there? Then the big one ends, or goes on if you tick that.
- Has it nothing to do? Then the big one goes on. Does something go wrong in it? Then the big one stops too.
- Change the small one, and every macro that runs it follows. Things that *collect* cannot be a step.

If you change something while the bot runs, it asks whether to use the new version.

## Pictures
Pictures are kept per screen of the game, and named after what they show: *Shop › claim button* is
`templates/shop/claim_button.png`. The guides name most of them by themselves. When you pick something
the bot has already, it offers that one, and everywhere you need a picture you can choose
**one you have** too.

The **Pictures** page has all sections on the left, each with a few of its pictures. Click one to see only that, or
**All pictures**. Searching looks in all of them. Point at a picture to see what uses it. Drag pictures to change their
order, or to a section on the left to put them there. Drag a section to change its place.
(The order is in `templates/order.json`.) Click one to rename, move it to another screen, replace or delete it,
or to change how exactly it must match, and press **Save**. Renaming also changes the macros that use it. Deleting can
be undone until you close the window. After that it is still in the folder `.trash`.

**Find on the screen now** shows which ones the bot recognises at this moment. Something is not
found? Replace its picture. Good pictures never change: no numbers, timers or moving background.

**Popups** often have something else in them each time, such as another card or level. For those, choose
**Any box like this** when you save the picture, and draw a box around the whole popup. Then only its shape, size
and place count, not its text or colours. It needs a plain background. The bot taps an empty spot in it, so it does
not press a button there, and nothing at all if there is something in it that it must never tap. The guide *Close popups
by themselves* does all this. To do something else when a screen or popup opens, use such a picture
as the start of any macro.

**Never tap this** is for things such as prices and "buy" buttons. Macros and collectors do not tap
on them or right next to them.

## Add something, by hand
A macro is a file in `macros/`.

    {
      "enabled": true,
      "every": 120,
      "when": "shop/title",
      "steps": [
        {"tap": "shop/claim", "not_like": "shop/buy", "then_gone": "shop/claim"},
        {"tap": "shop/close"}
      ]
    }

`shop/claim` is `templates/shop/claim.png`. See-through parts of the png do not count. Names may use `*`, or be a list: any of them will do.
Names starting with `@` are checks written in Python.

| Macro | |
|---|---|
| `every` | seconds between runs |
| `label` | shows it together with others that have the same one |
| `when`, `unless` | only start if this is / is not on screen |
| `under` | the menu it is inside. Only runs while that is on, and open |
| `screen` | makes it a menu: what shows while it is open. `steps` may be empty |
| `threshold` | how alike images must be, 0 to 1 (0.9) |
| `max_taps` | most taps and swipes in one run (10) |

| Step | |
|---|---|
| `tap` | tap this image. Not there? The macro ends |
| `wait_for` | wait until this image is there, or one of these: `["shop/a", "shop/b"]`. At most `timeout` seconds (5) |
| `swipe` | `[x1, y1, x2, y2]`, each 0 to 1. Needs `when` or `if`. With `repeat` and `unless` it scrolls until something is found |
| `run` | do all steps of another macro, by its name. Waits at most `timeout` seconds (5) for its screen |
| `wait` | seconds to wait, alone or after a tap (1). The window writes 0.5 for new taps |
| `if`, `unless` | skip the step if this is not / is on screen |
| `optional` | go on if the image is not there |
| `repeat` | tap or swipe up to this many times. With `then_see`, it taps again only if that did not appear |
| `offset` | `[x, y]` pixels next to the image. Can also be in the image's .json |
| `not_like` | do not tap if this look-alike fits better |
| `pick` | `"best"` taps the best of several. Normally it taps none of them |
| `then_see`, `then_gone` | what must change after the tap, within `timeout` seconds (5) |
| `threshold`, `colour` | matching for this step. `"colour": false` ignores colours |
| `steady` | `false` taps things that move |
| `ms` | how long a swipe takes (400). **How far** in the window sets it together with `swipe` |
| `hold` | seconds the finger stays down at the end of a swipe, 0 to 8 (0). Lists in the game go faster the longer it does |

`note` can hold a comment anywhere.

A collector has `collect` instead of `steps`. The window writes most of it, the rest is for fine-tuning:

| Collect | |
|---|---|
| `area` | `[left, top, right, bottom]`, each 0 to 1 |
| `still`, `falling`, `flying` | the images. Falling things come down, flying ones cross the screen any way, such as stars. Both may spin |
| `still_threshold`, `falling_threshold`, `flying_threshold` | how alike, 0 to 1 (0.75, 0.5 and 0.5) |
| `fall_speed` | slowest and fastest, in pixels per second on a 900 wide screen ([70, 230]) |
| `fly_speed` | the same for flying things, in any direction ([50, 1500]) |
| `taps_per_look` | ores tapped per screenshot (4) |

## What keeps it from tapping the wrong thing
Macros have no blind taps. The image must be in the place where it was captured, with the right
shape and colours, only once, and still there in a second screenshot. The game must be the open app.

Never-tap pictures are in `templates/never`. One can also stop all taps while it is showing, which
is useful for "Are you sure?" popups: click it on the Pictures page.

A macro that fails 3 times in a row switches itself off until the next Start.

Collectors tap only inside their area, on their screen, and respect the never-tap pictures. They tap from
one screenshot, so they skip the second look.

## Settings
`config.json` is shared. `config.local.json` is only for this machine, is not in git, and wins:

    {"adb": "C:\\path\\to\\adb.exe", "device": "127.0.0.1:16416"}

Add `"updates": false` if it should not look for newer versions. It sends nothing about you or your game.

`OBELISK_ADB` and `OBELISK_DEVICE` do the same as environment variables. `display` is only needed
when the emulator has several and the right one is not found.

## Other screen sizes
Images remember the screen size they were captured on and are resized to fit. On a very different
screen, capture them again.

## Found a problem?
Tell it in [Issues](https://github.com/Hejhejleo/iom-python-tool/issues). Say what you did and what happened, and add:
- the version, which shows when you point at **beta** at the top of the window
- your emulator or phone, and Windows, macOS or Linux
- the lines from **Activity** and **Details** around the problem

Anyone can read it. So check that screenshots do not show your name in the game or other personal things.

## Add a guide
A guide is a file in `guides/`, and shows up under **+ New**. `ask` holds the questions and `macro` what
comes out, where `$name` is the answer to the question with that `key`.

| Question | |
|---|---|
| `ask`, `help` | the question, and a hint |
| `skip` | text of the button to skip it. Steps that need the answer are left out |
| `kind` | `many` pictures, an `area`, or `never` to tap. Otherwise one picture |
| `anywhere` | it can be anywhere on the screen, such as in a list that scrolls |
| `screen` | not asked for macros inside a menu |
| `like` | `"box"` for popups: any box like the one that is drawn, whatever is in it |
| `find` | offers **Find them for me** |
| `save_as` | the picture's name, such as `shop/claim_button`. Without it the user is asked |
| `name` | without `save_as`: what to suggest, `button`, `title` or `label` |

The step `{"scroll_to": "$goal", "while": "$place"}` scrolls up and then down until `goal` shows.

## Harder things
Write a class in `bot/features/`, based on `Feature` in `base.py`. It shows up by itself. A function marked
`@detector` can be used in macros as `@its_name`.

    python -m unittest discover tests

## License
Copyright (C) 2026 Hejhejleo. Free software under the [GNU General Public License, version 3](LICENSE): you may use, change
and share it, and if you share a changed version, its code must be open under the same license. It comes with no
warranty. The Windows program also has Python, OpenCV and NumPy in it, and their licenses are in its `licenses` folder.
