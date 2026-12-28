"""Tries a macro or collector on recorded screenshots. Nothing is tapped.

Results are plain dictionaries with positions in screenshot pixels, for the window to draw.
"""
from .macros import names


def boxes(hits):
    return [[h.x - h.w // 2, h.y - h.h // 2, h.w, h.h] for h in hits]


def result(step, ok, text, shot=None, **marks):
    return {"step": step, "ok": ok, "text": text, "shot": shot, **marks}


def rehearse(macro, shots):
    """One result per step, up to the first one that would stop the macro."""
    at = next((i for i in range(len(shots)) if macro.right_screen(shots[i])), None)
    if at is None:
        return [result(None, False, "It would not start: its screen is in none of the pictures")]
    results = [result(None, True, f"Starts at picture {at + 1}", at)]
    usual_log, macro.log = macro.log, lambda _text: None  # it would repeat itself per picture
    try:
        for number, step in enumerate(macro.steps):
            if "tap" in step:
                at, outcome = _tap(macro, step, shots, at)
            elif "swipe" in step:
                at, outcome = _swipe(macro, step, shots, at)
            else:
                at, outcome = _wait(macro, step, shots, at)
            outcome["step"] = number
            results.append(outcome)
            if not outcome["ok"]:
                break
    finally:
        macro.log = usual_log
    return results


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
    return found, result(None, True, f"Shows up in picture {found + 1}", found)


def _swipe(macro, step, shots, start):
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
    return found, result(None, True, f"Scrolls until picture {found + 1}", start, arrow=arrow)


def _tap(macro, step, shots, start):
    problem, applied = None, False
    for index in range(start, len(shots)):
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
                problem = problem or result(None, False, why, index, bad=boxes(hits))
            continue
        x, y = macro.point(hit, step)
        blocker = macro.forbidden(macro.no_go(img), x, y, hit.w, hit.h)
        if not (0 <= x < img.shape[1] and 0 <= y < img.shape[0]):
            blocker = "the edge of the screen"
        if blocker:
            problem = problem or result(None, False, f"Will not tap, {blocker} is in the way",
                                        index, bad=boxes([hit]))
            continue
        marks = {"good": boxes([hit]), "point": [x, y]}
        for key, visible, text in (("then_see", True, "what must appear after it never does"),
                                   ("then_gone", False, "what must go away after it never does")):
            if key in step and _later(macro, shots, index, step[key], visible) is None:
                return index, result(None, False, f"Taps in picture {index + 1}, but {text}",
                                     index, **marks)
        return index, result(None, True, f"Taps in picture {index + 1}", index, **marks)
    optional = bool(step.get("optional"))
    if problem:
        return start, {**problem, "ok": optional}
    if optional or not applied:
        return start, result(None, True, "Skipped, not there")
    return start, result(None, False, "Not found in any later picture")


def preview(collector, times, shots):
    """What a collector would tap, one result per screenshot."""
    results = []
    collector.start()
    for index, now in enumerate(times):
        img = shots[index]
        if not collector.right_screen(img):
            collector.previous = []
            results.append(result(None, False, "Another screen, does nothing", index))
            continue
        no_go = collector.no_go(img)
        ores = collector.still_ones(img)
        good = [h for h in ores if not collector.forbidden(no_go, h.x, h.y, h.w, h.h)]
        falling = [f for f in collector.falling_ones(img, now)
                   if not collector.forbidden(no_go, f[0], f[1], 0, 0)]
        results.append(result(
            None, True, f"{len(good)} staying still, {len(falling)} falling", index,
            good=boxes(good), bad=boxes([h for h in ores if h not in good]),
            falling=[[x, y, int(x + side / 2), int(y + fall / 2)]
                     for x, y, side, fall in falling]))
    return results
