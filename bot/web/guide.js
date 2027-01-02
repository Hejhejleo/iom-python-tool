// Making a macro by answering one question at a time. The questions are in guides/*.json.
import { add, api, app, attempt, button, confirm, dialog, h, howOften, list, pic, scrollTo, sentence, toast } from './ui.js';
import { Phone } from './phone.js';
import { freeName, keep, lastSection, library, usable } from './choose.js';
import { suggest } from './icons.js';

export const menus = () => app.state.items.filter((i) => i.data?.screen);

export function freeItem(base) {
  let name = base;
  for (let n = 2; app.state.items.some((i) => i.name === name); n += 1) name = `${base}_${n}`;
  return name;
}

/** The guides as big buttons. under: the menu it will go in. */
export function guideCards(under = null, chosen = () => {}) {
  return h('div.choices', null, h('button.choice.first', { type: 'button', onclick: () => { chosen(); app.go('live', { under }); } },
    h('h3', null, 'Click it once'), h('p.soft.small', null, 'Click through the game here, and every click becomes a step. The easiest way for anything with buttons.')),
  app.state.guides.map((guide) => h('button.choice', { type: 'button',
    onclick: () => { chosen(); app.go('guide', { guide, under }); } },
  h('h3', null, guide.title), h('p.soft.small', null, guide.about))));
}

/** Asks what to make. */
export function make(under = null) {
  return dialog((close) => {
    const empty = (kind) => () => { close(); app.go('editor', { name: freeItem(kind === 'steps' ? 'macro' : 'collector'), kind, under }); };
    return h('div.stack', null, h('div.row', null,
      h('h2.grow', null, under ? `What should it do inside ${under}?` : 'What should it do?'), button('Cancel', () => close())),
    guideCards(under, close),
    h('p.small.soft', null, 'Or without a guide: ', h('button.link', { type: 'button', onclick: empty('steps') }, 'press buttons'),
      ' or ', h('button.link', { type: 'button', onclick: empty('collect') }, 'collect things'), '.'));
  }, true);
}

/** Puts the answers in a guide's macro. What was skipped is left out. */
export function fill(guide, answers, under) {
  const put = (value) => {
    if (typeof value === 'string' && value.startsWith('$')) return answers[value.slice(1)];
    if (Array.isArray(value)) return value.flatMap((v) => put(v) ?? []);
    if (value && typeof value === 'object') {
      return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, put(v)])
        .filter(([, v]) => v !== undefined && !(Array.isArray(v) && !v.length)));
    }
    return value;
  };
  const { steps, ...data } = guide.macro;
  const filled = put(data);
  if (steps) {
    filled.steps = steps.flatMap((step) => {
      const { scroll_to: goal, while: place, ...rest } = put(step);
      if ('scroll_to' in step) return goal ? scrollTo(place, goal) : [];
      return ('if' in step && !rest.if) || ('tap' in step && !rest.tap) || ('wait_for' in step && !rest.wait_for) ? [] : [rest];
    });
  }
  if (under) filled.under = under;
  return filled;
}

export function guidePage(page, options) {
  const { guide } = options;
  let under = options.under;
  let name = freeItem(guide.name);
  const answers = {};     // key -> [picture names], or the area
  const mine = new Set(); // pictures made here. They go away again if this is not finished
  let at = 0;
  let saved = false;
  let results = null;
  let trying = false;     // the test at the end is running
  let turnOn = true;
  let busy = '';          // what the bot is doing with the last click
  const phone = new Phone({
    empty: ['No recording yet', guide.record],
    marks: (index) => {
      const own = results?.filter((r) => r.shot === index) ?? [];
      return { area: answers.area, ...(own.find((r) => !r.ok) || own.at(-1)) };
    },
  });
  const side = h('div.side.stack');

  const inMenu = () => Boolean(under && menus().some((m) => m.name === under));
  const screens = () => [
    ...(menus().length && !options.under ? [{ kind: 'where' }] : []), { kind: 'record' },
    ...guide.ask.filter((q) => !(q.screen && inMenu())), { kind: 'finish' }];
  const now = () => screens()[at];
  const go = (by) => { at += by; results = null; phone.setZoom(1); if (now().kind === 'finish') test(); else show(); };

  async function forget(names) {
    for (const n of names.filter((x) => mine.delete(x))) await attempt(() => api('delete_picture', { name: n }));
    await app.refresh();
  }

  /** Takes a picture as the answer. made: it is new, so it goes away again if this is not finished. */
  async function answered(q, picture, made) {
    const many = q.kind === 'never' || q.kind === 'many';
    if (made) mine.add(picture);
    const old = many ? [] : (answers[q.key] ?? []).filter((n) => n !== picture);
    answers[q.key] = many ? [...new Set([...(answers[q.key] ?? []), picture])] : [picture];
    await forget(old);
    if (!many) go(1); else { phone.setZoom(1); show(); }
  }

  /** The screen where this guide's other pictures are, as a first guess. */
  const part = () => Object.entries(answers).filter(([key]) => key !== 'area').flatMap(([, names]) => names)
    .filter((n) => !n.startsWith('never/')).at(-1)?.split('/')[0] ?? lastSection();

  async function picked(q, shot, box, mask) {
    const never = q.kind === 'never';
    const many = never || q.kind === 'many';
    const anywhere = many || Boolean(q.anywhere);
    if (busy) return;
    if (!q.save_as && !never) { // only the user knows what this is
      const had = new Set(app.state.pictures.map((p) => p.name));
      const base = q.kind === 'many' ? (['falling', 'flying'].includes(q.key) ? q.key : 'ore') : q.name || 'button';
      const picture = await keep(shot, box, { group: part(), base, many, anywhere, like: q.like ?? null }, mask);
      if (picture) await answered(q, picture, !had.has(picture));
      return;
    }
    busy = 'Saving the picture...';
    show();
    const answer = await attempt(async () => {
      const { places, same } = await api('inspect', { shot, box, anywhere, quick: true, mask });
      if (places.length > 1 && !many) {
        throw new Error(`${places.length} places on this screen look like that. Make the box bigger, or click something more special`);
      }
      if (same && !never) return { picture: same, made: mine.has(same) };
      const picture = freeName(...(never ? ['never', q.key] : q.save_as.split('/')));
      await api('save_picture', { name: picture, shot, box, anywhere, mask });
      await app.refresh();
      return { picture, made: true };
    });
    busy = '';
    if (answer) await answered(q, answer.picture, answer.made); else { phone.setZoom(1); show(); }
  }

  function ask(q) {
    phone.pick(q.like === 'box' ? 'Draw a box around it here' : 'Click it here', (shot, box, mask) => picked(q, shot, box, mask), [], { stay: true, cut: q.key === 'flying' });
  }

  const nav = (...more) => h('div.row.wrap', null, at > 0 && button('‹ Back', () => go(-1), 'quiet'), ...more);

  function question(q) {
    if (busy) {
      phone.endPick();
      return [h('h2', null, q.ask), h('p.soft', { role: 'status' }, busy)];
    }
    const given = answers[q.key];
    const many = q.kind === 'many' || q.kind === 'never';
    if (q.kind === 'area') {
      phone.pick('Draw the box here', (shot, [x, y, w, height]) => {
        const { naturalWidth, naturalHeight } = phone.img;
        answers.area = [x / naturalWidth, y / naturalHeight, (x + w) / naturalWidth, (y + height) / naturalHeight]
          .map((n) => Math.round(n * 1000) / 1000);
        go(1);
      }, [], { exact: true, stay: true });
    } else ask(q);
    const find = async (event) => {
      event.preventDefault();
      const had = new Set(app.state.pictures.map((p) => p.name));
      busy = 'Looking for them...';
      show();
      const more = await attempt(() => suggest(part(), [...list(answers.still), ...list(answers.falling)], answers.area));
      busy = '';
      if (!more) { show(); return; }
      for (const kind of ['still', 'falling']) {
        more[kind].filter((n) => !had.has(n)).forEach((n) => mine.add(n));
        answers[kind] = [...new Set([...list(answers[kind]), ...more[kind]])];
      }
      show();
    };
    return [h('h2', null, q.ask), q.help && h('p.soft', null, q.help),
      q.kind !== 'area' && phone.count > 1 && h('p.small.soft', null, 'Not in the picture on the right? Move the slider above it.'),
      q.kind !== 'area' && given?.length > 0 && h('div.row.wrap', { style: 'gap: 6px' }, given.map((n) => h('span.row', { style: 'gap: 0' }, pic(n),
        button('×', async () => { answers[q.key] = given.filter((x) => x !== n); await forget([n]); show(); }, 'quiet icon', { 'aria-label': `Remove ${n}` })))),
      many && given?.length > 0 && h('p.small.soft', null, 'Click the next one, or go on.'),
      nav(q.find && button('Find them for me', find),
        q.kind !== 'area' && q.kind !== 'never' && usable().length > 0 && button('Use one I have', async () => {
          const picture = await library({ ask: q.ask, first: q.save_as?.split('/')[0] ?? part() });
          if (picture) await answered(q, picture, mine.has(picture));
        }),
        given?.length ? button('Next', () => go(1), 'main') : q.skip && button(q.skip, () => go(1)))];
  }

  const data = () => fill(guide, Object.fromEntries(Object.entries(answers).filter(([, v]) => v.length)
    .map(([k, v]) => [k, k !== 'area' && v.length === 1 ? v[0] : v])), under);

  async function test() {
    trying = true;
    show();
    const answer = await attempt(() => api('test', { name, data: data() }));
    trying = false;
    results = answer?.results ?? null;
    if (results && data().collect) {
      const best = results.reduce((a, b) => ((b.good?.length ?? 0) > (a.good?.length ?? 0) ? b : a));
      phone.show(best.shot);
    } else {
      const shot = (results?.find((r) => !r.ok) || results?.findLast((r) => Number.isInteger(r.shot)))?.shot;
      if (Number.isInteger(shot)) phone.show(shot);
    }
    if (now().kind === 'finish') show();
  }

  async function save(event, next) {
    const done = await attempt(async () => {
      const clean = name.trim().replace(/\s+/g, '_');
      await api('save_macro', { name: clean, data: data() });
      saved = true;
      if (turnOn) await api('switch', { name: clean, on: true });
      await app.refresh();
      return clean;
    }, event.currentTarget);
    if (!done) return;
    if (next) app.go(next, { name: done });
    else { app.go('home'); toast(turnOn ? 'Saved and switched on. Press Start to run it' : 'Saved'); }
  }

  function finish() {
    phone.endPick();
    const macro = data();
    const bad = results?.find((r) => !r.ok);
    const right = results?.filter((r) => r.ok).length;
    const outcome = (i) => results?.find((r) => r.step === i);
    const nothing = macro.collect && !macro.collect.still && !macro.collect.falling && !macro.collect.flying;
    return [h('h2', null, nothing ? 'Nothing to collect yet' : 'Done. This is what it does'),
      nothing && h('p.error', null, 'Go back and click at least one thing to collect.'),
      under && h('p', null, `Only inside ${under}.`),
      macro.steps?.length > 0 && h('div.stack.tight', null, macro.steps.map((step, i) => h('div.row', { style: 'align-items: baseline' },
        h(`span.number${outcome(i) ? (outcome(i).ok ? '.ok' : '.no') : ''}`, null, i + 1),
        h('div.grow', null, sentence(step), outcome(i) && h(`p.small${outcome(i).ok ? '.soft' : '.error'}`, null, outcome(i).text))))),
      macro.steps?.length === 0 && h('p', null, 'You open it yourself. Macros inside it run while it is open.'),
      macro.collect && !nothing && h('p', null, 'It keeps tapping these: ', [...list(macro.collect.still), ...list(macro.collect.falling), ...list(macro.collect.flying)].map((n) => [pic(n), ' '])),
      results && macro.collect && h(`p.small${right ? '.soft' : '.error'}`, null, right
        ? `Tried on your recording: on the right screen in ${right} of ${results.length} pictures. Move the slider to see what it would tap.`
        : 'Its screen is in none of the pictures. Go back and pick something else for it.'),
      bad && !macro.collect && h('p.small.error', null, bad.step === null ? bad.text : 'It would stop at the red step. Go back to fix that picture, or save it and change more.'),
      trying && h('p.small.soft', { role: 'status' }, 'Trying it on your recording...'),
      h('div.field', null, h('span', null, 'Name'), h('input', { type: 'text', value: name, onchange: (e) => { name = e.target.value; } })),
      h('p.small.soft', null, `It looks ${howOften(macro.every)}. You can change that later.`),
      h('label.check', null, h('input', { type: 'checkbox', checked: turnOn, onchange: (e) => { turnOn = e.target.checked; } }), 'Switch it on'),
      nav(button('Change more', (e) => save(e, 'editor'), '', { disabled: nothing }),
        button('Save and try it', (e) => save(e, 'trial'), '', { disabled: nothing, title: 'Runs it once in the game, and shows every step' }), button('Save', (e) => save(e), 'main', { disabled: nothing }))];
  }

  function show() {
    const q = now();
    const all = screens();
    let content;
    if (q.kind === 'where') {
      phone.endPick();
      content = [h('h2', null, 'Where should it run?'), h('p.soft', null, 'Inside a menu, it only does something while that menu is open.'),
        h('div.choices', null, [null, ...menus().map((m) => m.name)].map((m) => h('button.choice', { type: 'button', 'aria-pressed': String((under ?? null) === m),
          onclick: () => { under = m; go(1); } }, h('h3', null, m ? `Inside ${m}` : 'Anywhere')))), nav()];
    } else if (q.kind === 'record') {
      phone.endPick();
      content = [h('h2', null, 'Show it once'), h('p', null, guide.record),
        h('p.soft.small', null, app.pulse.recording ? 'Recording now. Nothing gets tapped by the bot.' : phone.count ? 'There is a recording on the right. Use it, or press Record again.' : 'The Record button is on the right.'),
        nav(button('Next', () => go(1), 'main', { disabled: !phone.count || app.pulse.recording }))];
    } else if (q.kind === 'finish') content = finish();
    else content = question(q);
    side.replaceChildren();
    add(side, [h('div.row', null, button('× Stop', () => app.go('home'), 'quiet'), h('h1.grow', null, guide.title)),
      h('div.progress', { role: 'progressbar', 'aria-valuemin': 1, 'aria-valuemax': all.length, 'aria-valuenow': at + 1 },
        all.map((_, i) => h(`span${i <= at ? '.on' : ''}`))),
      h('div.card.stack', { style: 'padding: 22px' }, content)]);
    phone.paint();
  }

  show();
  add(page, h('div.editor', null, side, phone.el));
  return {
    pulse: (old) => {
      phone.pulse(old);
      if (old?.recording !== app.pulse.recording || old?.shots.id !== app.pulse.shots.id) {
        results = null;
        if (['record', 'finish'].includes(now().kind)) show();
      }
    },
    unsaved: () => !saved && mine.size > 0,
    leave: async () => {
      if (saved || !mine.size) return true;
      if (!(await confirm('Stop here?', 'The pictures you picked for this go away again.', 'Stop', true))) return false;
      await forget([...mine]);
      return true;
    },
  };
}
