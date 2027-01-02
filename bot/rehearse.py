"""Tries a macro or collector on recorded screenshots. Nothing is tapped.

Results are plain dictionaries with positions in screenshot pixels, for the window to draw.
"""
from concurrent.futures import ThreadPoolExecutor

from .macros import names

TOGETHER = 4  # screenshots looked at side by side, more would take a lot of memory


def boxes(hits):
    return [[h.x - h.w // 2, h.y - h.h // 2, h.w, h.h] for h in hits]


def result(step, ok, text, shot=None, **marks):
    return {"step": step, "ok": ok, "text": text, "shot": shot, **marks}


def rehearse(macro, shots):
    """One result per step, up to the first one that would stop the macro.

    ends: it stops there without a problem, as there is nothing to do.
    """
    at = next((i for i in range(len(shots)) if macro.right_screen(shots[i])), None)
    if at is None:
        return [result(None, False, "It would not start: its screen is in none of the pictures")]
    return [result(None, True, f"Starts at picture {at + 1}", at), *_steps(macro, shots, at)[1]]


def _steps(macro, shots, at):
    """Where it is after all its steps, and one result per step."""
    results = []
    usual_log, macro.log = macro.log, lambda _text: None  # it would repeat itself per picture
    try:
        for number, step in enumerate(macro.steps):
            if "tap" in step:
                following = next((s for s in macro.steps[number + 1:] if "tap" in s), None)
                at, outcome = _tap(macro, step, shots, at, following)
            elif "swipe" in step:
                at, outcome = _swipe(macro, step, shots, at)
            elif "run" in step:
                at, outcome = _run(macro, step, shots, at)
            else:
                at, outcome = _wait(macro, step, shots, at)
            outcome["step"] = number
            results.append(outcome)
            if not outcome["ok"]:
                break
    finally:
        macro.log = usual_log
    return at, results


def _run(macro, step, shots, start):
    other = macro.called[step["run"]]
    if not macro.applies(step, shots[start]):
        return start, result(None, True, "Skipped, not needed here", start)
    at = None
    for index in range(start, len(shots)):
        if other.right_screen(shots[index]):
            at = index
            break
        if other.unless and other.sees(shots[index], other.unless):
            return index, result(None, True, f"Goes on without {other.name}, it is not needed", index)
    if at is None:
        return start, result(None, bool(step.get("optional")),
                             f"{other.name} cannot start in any later picture", ends=True)
    end, inside = _steps(other, shots, at)
    last = inside[-1]
    marks = {k: v for k, v in last.items() if k in ("good", "bad", "point", "arrow")}
    shown = end if last["shot"] is None else last["shot"]
    place = f"step {len(inside)} of {other.name}: {last['text']}"
    if last["ok"]:
        return end, result(None, True, f"Runs {other.name} to its end, picture {end + 1}", shown, **marks)
    if last.get("ends"):  # nothing to do there is no problem, as in macros.py
        return end, result(None, True, f"Ends early at {place}. Then it goes on", shown, **marks)
    return end, result(None, False, f"Stops at {place}", shown, **marks)


def _later(macro, shots, start, wanted, visible=True):
    return next((i for i in range(start, len(shots))
                 if macro.sees(shots[i], wanted) == visible), None)


def _wait(macro, step, shots, start):
    if "wait_for" not in step:
        return start, result(None, True, f"Pauses {step['wait']} s")
    if not macro.applies(step, shots[start]):
        return start, result(None, True, "Skipped, not needed here", start)
    found = _later(macro, shots, start, step["wait_for"])
    if found is None:
        return start, result(None, bool(step.get("optional")), "Never shows up in the pictures")
    seen = [n for n in macro.showing(shots[found], step["wait_for"]) if not n.startswith("@")]
    return found, result(None, True, f"Shows up in picture {found + 1}", found,
                         good=boxes(macro.hits(shots[found], seen)))


def _swipe(macro, step, shots, start):
    if "if" in step:  # right after a tap, its screen may still be opening
        opened = _later(macro, shots, start, step["if"])
        start = start if opened is None else opened
    img = shots[start]
    if not macro.applies(step, img):
        return start, result(None, True, "No scrolling needed", start)
    height, width = img.shape[:2]
    x1, y1, x2, y2 = step["swipe"]
    arrow = [int(x1 * width), int(y1 * height), int(x2 * width), int(y2 * height)]
    if "unless" not in step:
        return start, result(None, True, "Swipes", start, arrow=arrow)
    found = _later(macro, shots, start, step["unless"])
    if found is None:
        return start, result(None, True, "Scrolls, but what it looks for is in no later picture",
                             start, arrow=arrow)
    if "if" in step and not macro.sees(shots[found], step["if"]):
        return start, result(None, False, "What must stay in place while scrolling is gone in "
                             f"picture {found + 1}. Pick something else for it", found)
    return found, result(None, True, f"Scrolls until picture {found + 1}", start, arrow=arrow)


def _tap(macro, step, shots, start, following=None):
    problem, applied, last = None, False, len(shots) - 1
    if step.get("optional") and following:
        # The bot does not wait for it, so it must be there before the next step can go on.
        last = next((i for i in range(start, len(shots)) if macro.applies(following, shots[i])
                     and macro.hits(shots[i], names(following["tap"]), following)), last)
    for index in range(start, last + 1):
        img = shots[index]
        if not macro.applies(step, img):
            continue
        applied = True
        hits = macro.hits(img, names(step["tap"]), step)
        hit = macro.target(img, step)
        if hit is None:
            if hits:
                why = (f"{len(hits)} places look like it, so it will not guess" if len(hits) > 1
                       else "It looks more like something it must not tap")
                problem = problem or result(None, False, why, index, bad=boxes(hits), ends=True)
            continue
        x, y = macro.point(hit, step)
        blocker = macro.blocked(img, hit, x, y)
        if not (0 <= x < img.shape[1] and 0 <= y < img.shape[0]):
            blocker = "the edge of the screen"
        if blocker:
            problem = problem or result(None, False, f"Will not tap, {blocker} is in the way",
                                        index, bad=boxes([hit]))
            continue
        marks = {"good": boxes([hit]), "point": [x, y]}
        after = index  # where the next step goes on
        for key, visible, text in (("then_see", True, "what must appear after it never does"),
                                   ("then_gone", False, "what must go away after it never does")):
            if key in step:
                changed = _later(macro, shots, index, step[key], visible)
                if changed is None:
                    return index, result(None, False, f"Taps in picture {index + 1}, but {text}",
                                         index, **marks)
                after = max(after, changed)
        return after, result(None, True, f"Taps in picture {index + 1}", index, **marks)
    optional = bool(step.get("optional"))
    if problem:
        return start, {**problem, "ok": optional}
    if optional or not applied:
        return start, result(None, True, "Skipped, not there")
    return start, result(None, False, "Not found in any later picture", ends=True)


def preview(collector, times, shots):
    """What a collector would tap, one result per screenshot."""
    def look(index):
        img = shots[index]
        if not collector.right_screen(img):
            return img, None, None
        return img, collector.no_go(img), collector.still_ones(img)

    def looks():
        with ThreadPoolExecutor(TOGETHER) as pool:
            for first in range(0, len(times), TOGETHER):
                yield from pool.map(look, range(first, min(first + TOGETHER, len(times))))

    results = []
    collector.start()
    for index, (now, (img, no_go, ores)) in enumerate(zip(times, looks())):
        if ores is None:
            collector.forget()
            results.append(result(None, False, "Another screen, does nothing", index))
            continue
        good = [h for h in ores if not collector.forbidden(no_go, h.x, h.y, h.w, h.h)]
        moving = collector.falling_ones(img, now) + collector.flying_ones(img, now)
        falling = [f for f in moving
                   if not collector.forbidden(no_go, f[0], f[1], 0, 0)]
        results.append(result(
            None, True, f"{len(good)} staying still, {len(falling)} moving", index,
            good=boxes(good), bad=boxes([h for h in ores if h not in good]),
            falling=[[x, y, int(x + side / 2), int(y + fall / 2)]
                     for x, y, side, fall in falling]))
    return results
