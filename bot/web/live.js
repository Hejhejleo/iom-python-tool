// Click it once: every click on the screenshot is pressed in the game, and becomes a step.
import { add, api, app, attempt, button, confirm, h, pic, scrollTo, sentence, title, toast } from './ui.js';
import { sectionPicker, tidy, valid } from './choose.js';
import { connect } from './connect.js';
import { freeItem } from './guide.js';
import { Phone, piece } from './phone.js';

const OFTEN = [[60, 'every minute'], [300, 'every 5 minutes'], [900, 'every 15 minutes'], [3600, 'every hour']];
const USUAL = 10; // the most taps in one run, when the macro does not say

/**
 * The macro for what was done. steps: [{id, kind: 'tap' or 'scroll', ref, appeared, after, optional}].
 * name(ref): the picture it stands for. appeared: it came up after the step with id "after".
 */
export function compose(steps, name) {
  const out = [];
  steps.forEach((step, i) => {
    const next = steps[i + 1];
    if (step.kind === 'scroll') {
      if (next?.kind === 'tap') out.push(...scrollTo(name(step.ref), name(next.ref)));
      return;
    }
    const tap = { tap: name(step.ref), wait: 0.5 };
    // The next thing came up because of this tap, so waiting for it is how the macro knows that it worked.
    if (next && next.appeared && next.after === step.id && !next.optional && next.ref !== step.ref) tap.then_see = name(next.ref);
    if (step.optional) tap.optional = true;
    out.push(tap);
  });
  // It can start at the first step, or at a later one if those before it may be missing.
  const must = steps.findIndex((step) => !step.optional);
  const first = [...new Set(steps.slice(0, must < 0 ? steps.length : must + 1).map((step) => name(step.ref)))];
  const most = out.reduce((sum, step) => sum + (step.repeat ?? 1), 0);
  return { when: first.length === 1 ? first[0] : first, steps: out, ...(most > USUAL && { max_taps: most }) };
}

export function livePage(page, { under = null } = {}) {
  const steps = [];
  const pieces = new Map();   // number -> {shot, box, mask, screen}
  const places = new Map();   // screen -> what stays there while its list scrolls
  const groups = new Map();   // screen -> the part of the game it is
  const names = new Map();    // number -> the name the user typed
  const screenOf = [];        // which screen each screenshot shows, as far as known
  let recording = null;       // the number of the screenshots, null while it starts
  let problem = null;
  let busy = '';
  let naming = false;
  let saved = false;
  let name = freeItem('macro');
  let every = 300;
  let turnOn = true;
  let count = 0;              // ids of steps

  const phone = new Phone({ plain: true, empty: ['Looking at the game...', 'This takes a moment.'] });
  const side = h('div.side.stack');
  const number = (ref) => (ref.startsWith('#') ? +ref.slice(1) : null);
  const last = () => steps.at(-1);
  const now = () => screenOf.at(-1) ?? 0;

  const small = (ref) => {
    const n = number(ref);
    if (n === null) return pic(ref);
    const { shot, box, mask } = pieces.get(n);
    return h('span.thumb', null, piece(shot, box, recording, mask));
  };

  /** Does something in the game, one thing at a time. */
  async function doing(text, action) {
    if (busy) return undefined;
    busy = text;
    phone.endPick();
    draw();
    const answer = await attempt(action);
    busy = '';
    listen();
    draw();
    return answer;
  }

  function listen() {
    if (phone.count) phone.show(phone.count - 1);
    if (naming || recording === null) { phone.endPick(); return; }
    phone.pick('Click what the bot should press next', press, [], { stay: true, next: 'Press it',
      hit: (index) => {
        if (index === phone.count - 1) return false;
        phone.show(phone.count - 1);
        toast('That was an older picture. This is how the game looks now');
        return true;
      } });
  }

  function took(answer, shot, box, mask) {
    if (answer.piece === null) {
      if (!groups.has(answer.screen)) groups.set(answer.screen, answer.name.split('/')[0]); // it knows where it is by that
      return answer.name;
    }
    if (!pieces.has(answer.piece)) pieces.set(answer.piece, { shot, box, mask, screen: answer.screen });
    return `#${answer.piece}`;
  }

  async function press(shot, box, mask) {
    const answer = await doing('Pressing it, and looking what happens...', () =>
      api('live_press', { shot, box, mask, anywhere: last()?.kind === 'scroll' }));
    if (!answer) return;
    const ref = took(answer, shot, box, mask);
    steps.push({ id: count += 1, kind: 'tap', ref, appeared: answer.appeared, after: last()?.id, optional: false, from: answer.screen, to: answer.to });
    screenOf[shot] = answer.screen;
    screenOf[answer.shot] = answer.to;
    draw();
  }

  async function scroll(up) {
    const screen = now();
    if (!places.has(screen)) {
      phone.pick('First click something here that stays in place when the list scrolls, such as the title', async (shot, box, mask) => {
        const answer = await doing('Looking...', () => api('live_stays', { shot, box, mask }));
        if (!answer) return;
        places.set(screen, { ref: took(answer, shot, box, mask), appeared: answer.appeared });
        scroll(up);
      }, [button('Cancel', listen)], { stay: true, next: 'This stays' });
      return;
    }
    const { ref, appeared } = places.get(screen);
    const answer = await doing('Scrolling...', () => api('live_scroll', { up, ...(number(ref) === null ? { name: ref } : { piece: number(ref) }) }));
    if (!answer) return;
    screenOf[answer.shot] = screen;
    if (!answer.still) { places.delete(screen); toast('That scrolled along. Next time, pick something that stays', { error: true }); return; }
    if (!answer.moved) toast('Nothing moved. It may be at the end of the list');
    if (last()?.kind !== 'scroll') steps.push({ id: count += 1, kind: 'scroll', ref, appeared, after: last()?.id, optional: false, from: screen, to: screen });
    draw();
  }

  /** The new pictures that are used, in the order they came up. */
  const fresh = () => [...new Set(steps.filter((s, i) => s.kind === 'tap' || steps[i + 1]?.kind === 'tap').map((s) => number(s.ref)).filter((n) => n !== null))];

  /** A first guess, from what it did: opening something, going back, or neither. */
  function guess(n) {
    const step = steps.find((s) => s.ref === `#${n}`);
    if (step.kind === 'scroll') return 'title';
    if (step.to === step.from) return 'button';
    const to = groups.get(step.to);
    return step.to < step.from ? 'close button' : to && to !== groups.get(step.from) ? `open ${title(to)}` : 'open button';
  }

  /** The names for all new pictures, none twice. */
  function named() {
    const taken = new Set(app.state.pictures.map((p) => p.name));
    const result = new Map();
    for (const n of fresh()) {
      const own = pieces.get(n);
      const base = `${groups.get(own.screen) ?? '?'}/${tidy(names.get(n) ?? guess(n))}`;
      let full = own.name ?? base;
      if (!own.name && !names.has(n)) for (let i = 2; taken.has(full); i += 1) full = `${base}_${i}`;
      taken.add(full);
      result.set(n, full);
    }
    return result;
  }

  async function save(event, next) {
    const done = await attempt(async () => {
      const all = named();
      for (const [n, full] of all) {
        if (full.startsWith('?')) throw new Error('Choose which screen it is first, for each screen');
        if (!valid(title(full).replaceAll(' ', '_'))) throw new Error('Use only letters and numbers in the names');
        if (!names.has(n)) names.set(n, title(full)); // what is on the page is what it is called
      }
      const clean = tidy(name);
      const data = { every, ...(under && { under }), ...compose(steps, (ref) => (number(ref) === null ? ref : all.get(number(ref)))) };
      if (app.state.items.some((i) => i.name === clean)) throw new Error(`There already is one called ${clean}`);
      if (!valid(clean)) throw new Error('Use only letters and numbers in the name of the macro');
      await api('live_save', { names: Object.fromEntries(all) });
      for (const [n, full] of all) pieces.get(n).name = full;
      await api('save_macro', { name: clean, data });
      saved = true;
      if (turnOn) await api('switch', { name: clean, on: true });
      await app.refresh();
      return clean;
    }, event.currentTarget);
    if (!done) return;
    if (next) app.go(next, { name: done });
    else { app.go('home'); toast(turnOn ? 'Saved and switched on. Press Start to run it' : 'Saved'); }
  }

  const remove = (step) => button('×', () => {
    const i = steps.indexOf(step);
    steps.splice(i, 1);
    draw();
  }, 'quiet icon', { 'aria-label': 'Take this step out', disabled: Boolean(busy), title: 'Only takes it out of the macro. It does not undo it in the game' });

  const list = () => h('div.stack', { style: 'gap: 8px' }, steps.map((step, i) => h('div.step', null, h('div.line', null,
    h('span.number', null, i + 1),
    h('div.say', { style: 'cursor: default' }, step.kind === 'scroll' ? ['Scroll to the next one, while ', small(step.ref), ' shows'] : ['Press ', small(step.ref)]),
    step.kind === 'tap' && h('label.check.small', { title: 'For things that are not always there. Without this, the macro stops when it is missing' },
      h('input', { type: 'checkbox', checked: step.optional, onchange: (e) => { step.optional = e.target.checked; } }), 'Only if it is there'),
    remove(step)))));

  const clicking = () => [
    h('div.card.stack', null, h('h2', null, steps.length ? 'And then?' : 'Click what to press first'),
      h('p', null, 'Do on the right what the bot should do later. Click a button, check the box, and choose ', h('b', null, 'Press it'), '. The bot really presses it in the game.'),
      !steps.length && h('p.small.soft', null, 'Start on the screen where the macro should start. It can only start where your first button shows.'),
      h('div.row.wrap', null, button('Scroll down', () => scroll(false), '', { disabled: Boolean(busy) }), button('Scroll up', () => scroll(true), '', { disabled: Boolean(busy) }),
        button('Look again', async () => { await doing('Looking...', () => api('live_look')); }, '', { disabled: Boolean(busy), title: 'If the game changed by itself, or you did something in it' })),
      busy && h('p.soft', { role: 'status' }, busy)),
    steps.length > 0 && h('h2', null, 'So far'), steps.length > 0 && list(),
    steps.some((s) => s.kind === 'tap') && h('div.row', { style: 'justify-content: flex-end' }, button('That is all', () => { naming = true; listen(); draw(); }, 'main', { disabled: Boolean(busy) }))];

  const finishing = () => {
    const all = named();
    const screens = [...new Set([...all.keys()].map((n) => pieces.get(n).screen))];
    const macro = compose(steps, (ref) => (number(ref) === null ? ref : all.get(number(ref))));
    const inside = [...all].filter(([n]) => !pieces.get(n).name);
    return [
      ...screens.filter((s) => inside.some(([n]) => pieces.get(n).screen === s)).map((screen, i) => h('div.card.stack', null,
        h('div.row', null, h('h2.grow', null, screens.length > 1 ? `Which screen is this? (${i + 1} of ${screens.length})` : 'Which screen is this?'),
          button('Show it', () => phone.show(pieces.get(inside.find(([n]) => pieces.get(n).screen === screen)[0]).shot), 'quiet')),
        sectionPicker(groups.get(screen) ?? null, (value) => { groups.set(screen, value); draw(); }),
        inside.filter(([n]) => pieces.get(n).screen === screen).map(([n, full]) => h('label.row', null, small(`#${n}`),
          h('input.grow', { type: 'text', value: title(full), 'aria-label': 'What is it?', onfocus: (e) => e.target.select(),
            onchange: (e) => { if (e.target.value.trim()) names.set(n, e.target.value); else names.delete(n); draw(); } }))))),
      h('div.card.stack', null, h('h2', null, 'The macro'),
        h('div.field', null, h('span', null, 'Name'), h('input', { type: 'text', value: name, onchange: (e) => { name = e.target.value; } })),
        h('div.field', null, h('span', null, 'How often'), h('select', { value: String(every), onchange: (e) => { every = +e.target.value; } },
          OFTEN.map(([value, text]) => h('option', { value: String(value), selected: value === every }, text)))),
        under && h('p', null, `Only inside ${under}.`),
        h('details', null, h('summary.soft', null, `What it does, in ${macro.steps.length} steps`), h('div.stack.tight', { style: 'margin-top: 8px' }, macro.steps.map((step, i) => h('div.row', { style: 'align-items: baseline' },
          h('span.number', null, i + 1), h('div.grow', null, inside.length ? plain(step) : sentence(step)))))),
        h('label.check', null, h('input', { type: 'checkbox', checked: turnOn, onchange: (e) => { turnOn = e.target.checked; } }), 'Switch it on'),
        h('div.row.wrap', null, button('‹ Back', () => { naming = false; listen(); draw(); }, 'quiet'), h('span.grow'),
          button('Save and try it', (e) => save(e, 'trial'), '', { title: 'Runs it once in the game, and shows every step' }), button('Save', (e) => save(e), 'main'))),
    ];
  };

  /** A step in words, as its pictures are not saved yet. */
  const plain = (step) => {
    const say = (value) => title(value ?? '');
    if (step.swipe) return `Scroll ${step.swipe[3] > step.swipe[1] ? 'up' : 'down'} until ${say(step.unless)} shows`;
    return `Press ${say(step.tap)}${step.optional ? ', if it is there' : ''}${step.then_see ? `. Then ${say(step.then_see)} must appear` : ''}`;
  };

  function draw() {
    const top = side.scrollTop;
    side.replaceChildren();
    add(side, [h('div.row.bar', null, button('× Stop', () => app.go('home'), 'quiet'), h('h1.grow', null, 'Click it once')),
      ...(problem ? [h('div.card.stack', null, h('h2', null, 'It could not start'), h('p.error', { role: 'alert' }, problem),
        h('div.row', null, button('Connect', async () => { await connect(); start(); }), button('Try again', start, 'main')))]
        : recording === null ? [h('div.card', null, h('p.soft', { role: 'status' }, 'Looking at the game...'))]
          : naming ? finishing() : clicking())]);
    side.scrollTop = top;
  }

  async function start() {
    problem = null;
    draw();
    try {
      const answer = await api('live_start');
      recording = answer.id;
      if (!answer.game) toast('The game is not in front. Open it, and press Look again', { error: true });
    } catch (error) { problem = error.message; }
    listen();
    draw();
  }

  add(page, h('div.editor', null, side, phone.el));
  start();
  return {
    pulse: (old) => {
      phone.pulse(old);
      const { shots } = app.pulse;
      if (old?.shots.id === shots.id && old?.shots.count === shots.count) return;
      if (shots.count) phone.show(shots.count - 1);
      if (!busy && !phone.drawn) listen();
    },
    unsaved: () => !saved && steps.length > 0,
    leave: async () => saved || !steps.length || confirm('Stop here?', 'What you clicked together is not saved.', 'Stop', true),
  };
}
