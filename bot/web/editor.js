// Making and changing a macro or a collector.
import { add, api, app, attempt, button, confirm, dialog, either, h, howFar, list, pic, scrollTo, sentence, setFar, toast } from './ui.js';
import { choose, lastSection } from './choose.js';
import { suggest } from './icons.js';
import { Phone } from './phone.js';
import { labelOf, labelPicker } from './labels.js';

/** New taps pause this long after them, in seconds. Old macros that do not say so have 1. */
const PAUSE = 0.5;
const quick = (step) => (step.tap ? { wait: PAUSE, ...step } : step);

const put = (target, key, value) => {
  if (value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length)) delete target[key];
  else target[key] = value;
};

export function editor(page, options) {
  const item = app.state.items.find((i) => i.name === options.name);
  const old = item ? item.name : null;
  const data = item ? structuredClone(item.data)
    : options.kind === 'collect' ? { every: 0.1, collect: {} } : { every: 60, steps: [] };
  const collects = Boolean(data.collect);
  if (!item && options.under) data.under = options.under;
  let name = options.name;
  let saved = JSON.stringify([name, data]);
  for (const kind of ['still', 'falling']) { // brought along from Add icons
    if (options.add?.[kind]?.length) data.collect[kind] = options.add[kind];
  }
  if (options.add?.steps) data.steps = options.add.steps.map((tap) => quick({ tap }));
  if (data.steps?.length && !data.when && !data.under && !item) data.when = data.steps[0].tap;
  let results = null; // of the last Test
  let chosen = null;  // number of the open step

  const side = h('div.side.stack');
  const phone = new Phone({
    marks: (index) => {
      const mine = (results || []).filter((r) => r.shot === index && (collects || r.step !== null));
      const one = collects ? mine[0] : mine.find((r) => r.step === chosen) || mine.at(-1);
      return { area: collects ? data.collect.area : null, ...one };
    },
    moved: () => { if (collects && results) drawResult(); },
  });
  const resultLine = h('p.small');
  const drawResult = () => {
    const one = results?.find((r) => r.shot === phone.index);
    resultLine.textContent = one ? `Picture ${phone.index + 1}: ${one.text}` : '';
  };
  const insideMenu = () => Boolean(app.state.items.find((i) => i.name === data.under)?.data?.screen);
  const unsaved = () => JSON.stringify([name, data]) !== saved;
  const edited = () => { results = null; draw(); phone.paint(); };
  /** The part of the game its pictures are kept under, until the user says something else. */
  const group = () => {
    const screen = list(data.when)[0] ?? list(app.state.items.find((i) => i.name === data.under)?.data?.screen)[0];
    return screen && !screen.startsWith('@') ? screen.split('/')[0] : lastSection();
  };

  /** Pictures the first step waits for or taps, that do not start the macro although others of them do. */
  const missing = () => {
    const first = data.steps?.[0];
    const wanted = first?.if || first?.unless ? [] : list(first?.wait_for ?? first?.tap);
    const starts = list(data.when);
    return starts.length && starts.every((n) => wanted.includes(n)) ? wanted.filter((n) => !starts.includes(n)) : [];
  };

  /** Shows the pictures in target[key], and lets the user add and remove them. */
  function slot(target, key, ask, options) {
    const names = list(target[key]);
    const set = (value) => { put(target, key, value.length === 1 ? value[0] : value); edited(); };
    return h('div.row.wrap', { style: 'gap: 6px' },
      names.map((n) => h('span.row', { style: 'gap: 0' }, pic(n),
        button('×', () => set(names.filter((other) => other !== n)), 'quiet icon', { 'aria-label': `Remove ${n}` }))),
      button(names.length ? '+ Another' : '+ Pick', () => choose(phone, ask,
        () => ({ group: group(), ...options }), (n) => { if (!names.includes(n)) set([...names, n]); }), names.length ? 'quiet' : ''));
  }

  const field = (label, control, help) => h('div.field', null, h('span', null, label), control,
    help && h('span.soft.small', null, help));
  const number = (target, key, usual, more = {}) => {
    let changed = false;
    const el = h('input', { type: 'number', min: 0, step: 'any', value: target[key] ?? usual,
      onchange: () => {
        const value = parseFloat(el.value);
        put(target, key, Number.isFinite(value) && value >= 0 ? value : undefined);
        changed = true;
      },
      // Drawing it all again takes this field away, and with it the arrow or button that is being pressed.
      onblur: (e) => { if (!side.contains(e.relatedTarget)) setTimeout(() => { if (changed && el.isConnected) edited(); }); },
      ...more });
    return el;
  };
  /** A number of seconds. Its arrows go 3, 2, 1, 0.9, 0.8 and back the same way. */
  const seconds = (target, key, usual) => {
    let last = target[key] ?? usual;
    const el = number(target, key, usual, { step: last > 1 ? 1 : 0.1 });
    el.addEventListener('input', (e) => {
      if (!e.inputType && last === 1 && +el.value > 1) el.value = 2; // an arrow, not typing: 1.1 would be next
      last = +el.value;
      el.step = last > 1 ? 1 : 0.1;
    });
    return el;
  };
  const tick = (label, on, change) => h('label.check', null,
    h('input', { type: 'checkbox', checked: on, onchange: (e) => { change(e.target.checked); edited(); } }), label);

  // Steps

  const itemOf = (wanted) => app.state.items.find((i) => i.name === wanted);
  /** Does it get to this macro again, by running others? Then it would never end. */
  const circles = (one, seen = []) => one === old || (!seen.includes(one)
    && (itemOf(one)?.data?.steps ?? []).some((step) => step.run && circles(step.run, [...seen, one])));
  /** The macros that can be a step in this one. */
  const runnable = () => app.state.items.filter((i) => i.data?.steps?.length && !circles(i.name))
    .sort((a, b) => labelOf(a).localeCompare(labelOf(b)));

  function runOther() {
    const others = runnable();
    if (!others.length) { toast('There is no other macro yet. Make and save a small one first, such as one that opens the shop', { error: true }); return; }
    dialog((close) => h('div.stack', null, h('h2', null, 'Which one?'),
      h('p.soft', null, 'It does all its steps, then this one goes on. It does not need to be switched on.'),
      h('div.choices', null, others.map(({ name: other, data: { steps: its, when, label } }) => h('button.choice', { type: 'button', onclick: () => { close(); insert({ run: other }); } },
        h('h3', null, other), label && h('p.soft.small', null, label), h('p.soft.small', null, `${its.length} ${its.length === 1 ? 'step' : 'steps'}`, when && [', starts at ', either(when)])))),
      h('div.row', { style: 'justify-content: flex-end' }, button('Cancel', () => close()))));
  }

  function insert(...steps) {
    const at = chosen === null ? data.steps.length : chosen + 1;
    // Whatever it starts with shows that it is on the right screen.
    if (!data.when && !data.under && at === 0) put(data, 'when', steps[0].if ?? steps[0].tap ?? itemOf(steps[0].run)?.data.when);
    data.steps.splice(at, 0, ...steps.map(quick));
    chosen = at + steps.length - 1;
    edited();
  }

  function addStep() {
    const tap = () => choose(phone, 'Click the button to tap', () => ({ group: group(), base: 'button' }),
      (n) => insert({ tap: n }));
    const wait = () => choose(phone, 'Click what to wait for', () => ({ group: group(), base: 'label' }),
      (n) => insert({ wait_for: n, timeout: 10 }));
    const scroll = () => choose(phone, '1 of 2: click something that stays in place while you scroll, such as a title',
      () => ({ group: group(), base: 'title' }), (place) => {
        choose(phone, '2 of 2: move the slider until you see what to scroll to, then click it', () => ({ group: group(), base: 'label', anywhere: true }), (goal) => {
          insert(...scrollTo(place, goal));
        });
      });
    dialog((close) => {
      const choice = (head, text, run) => h('button.choice', { type: 'button', onclick: () => { close(); run(); } },
        h('h3', null, head), h('p.soft.small', null, text));
      return h('div.stack', null, h('h2', null, 'Add a step'), h('div.choices', null,
        choice('Tap a button', 'Presses something it sees.', tap),
        choice('Wait for one of these', 'Goes on as soon as one of your pictures shows up.', wait),
        choice('Scroll to something', 'Scrolls a list until it finds it.', scroll),
        choice('Run another macro', 'Does all the steps of one you made, then goes on here.', runOther),
        choice('Pause', 'Waits a few seconds.', () => insert({ wait: 2 }))),
      h('div.row', { style: 'justify-content: flex-end' }, button('Cancel', () => close())));
    });
  }

  function stepOptions(step) {
    const parts = [];
    if (step.tap) {
      parts.push(field('What to tap', slot(step, 'tap', 'Click the button to tap', { base: 'button' }),
        'With more than one, whichever is there gets tapped.'),
      field('At most', h('div.row', null, number(step, 'repeat', 1, { min: 1, step: 1 }), 'times'),
        step.then_see ? 'It taps again only if what must appear did not.' : 'It taps again as long as the button is there.'),
      field('Then must appear', slot(step, 'then_see', 'Click what appears after the tap', { base: 'label' }),
        'If it does not, the macro stops there instead of tapping on.'),
      field('Never confuse with', slot(step, 'not_like', 'Click the look-alike', { base: 'look_alike', many: true })),
      field('Wait after it', h('div.row', null, seconds(step, 'wait', 1), 'seconds')),
      tick('Go on if it is not there', Boolean(step.optional), (on) => put(step, 'optional', on || null)),
      tick('Any colour will do', step.colour === false, (on) => put(step, 'colour', on ? false : null)));
    } else if (step.wait_for) {
      const next = data.steps[data.steps.indexOf(step) + 1];
      const tapped = String(list(next?.tap)) === String(list(step.wait_for));
      parts.push(field('Wait for one of', slot(step, 'wait_for', 'Click what to wait for', { base: 'label' }),
        'It goes on as soon as one of them shows. Add as many as you like.'),
      field('And then', tapped ? h('span', null, 'Taps the one that showed up, in the next step')
        : h('div.row', null, h('span', null, 'Goes on to the next step'),
          button('Tap it first', () => {
            data.steps.splice(data.steps.indexOf(step) + 1, 0, quick({ tap: structuredClone(step.wait_for) }));
            edited();
          }, '', { title: 'Adds a step that taps the one that showed up' }))),
        field('At most', h('div.row', null, seconds(step, 'timeout', 5), 'seconds')),
        tick('Go on if it does not show up', Boolean(step.optional), (on) => put(step, 'optional', on || null)));
    } else if (step.swipe) {
      parts.push(field('Until this shows', slot(step, 'unless', 'Click what to scroll to', { base: 'label', anywhere: true })),
        howFar(step) && field('How far', h('select', { value: howFar(step), onchange: (e) => { setFar(step, e.target.value); edited(); } },
          h('option', { value: 'short' }, 'Short, a small bit'), h('option', { value: 'long' }, 'Middle, a third of the screen'),
          h('option', { value: 'longest' }, 'Long, half the screen'))),
        field('Hold at the end', h('div.row', null, number(step, 'hold', 0, { max: 8, step: 0.5 }), 'seconds'),
          'The list goes faster the longer it holds. Does it skip past what it looks for? Then hold shorter.'),
        field('At most', h('div.row', null, number(step, 'repeat', 1, { min: 1, step: 1 }), 'swipes')));
    } else if (step.run) {
      const others = [...new Set([step.run, ...runnable().map((i) => i.name)])];
      parts.push(field('Which macro', h('div.row', null, h('select', { value: step.run, onchange: (e) => { step.run = e.target.value; edited(); } },
        others.map((n) => h('option', { value: n, selected: n === step.run }, n))),
      itemOf(step.run) && button('Open it', () => app.go('editor', { name: step.run }), 'quiet')), 'It does not need to be switched on.'),
      field('Wait for its screen', h('div.row', null, 'at most', seconds(step, 'timeout', 5), 'seconds')),
      tick('Go on if it cannot start', Boolean(step.optional), (on) => put(step, 'optional', on || null)));
    } else parts.push(field('Pause', h('div.row', null, seconds(step, 'wait', 1), 'seconds')));
    if (step.tap || step.wait_for || step.swipe || step.run) {
      parts.push(field('Only if this shows', slot(step, 'if', 'Click what must be showing', { base: 'label' }),
        step.swipe ? 'Keeps it from scrolling on another screen.' : null));
    }
    if (step.tap || step.wait_for || step.run) {
      parts.push(field('Not if this shows', slot(step, 'unless', 'Click what must not be showing', { base: 'label' })));
    }
    return h('div.options.stack', null, parts);
  }

  function stepCard(step, i) {
    const outcome = results?.find((r) => r.step === i);
    const move = (by) => {
      data.steps.splice(i + by, 0, ...data.steps.splice(i, 1));
      chosen = i + by;
      edited();
    };
    return h(`div.step${chosen === i ? '.open' : ''}`, null,
      h('div.line', null,
        h(`span.number${outcome ? (outcome.ok ? '.ok' : '.no') : ''}`, null, i + 1),
        h('button.say', { type: 'button', 'aria-expanded': String(chosen === i), onclick: () => {
          chosen = chosen === i ? null : i;
          if (outcome && Number.isInteger(outcome.shot)) phone.show(outcome.shot);
          draw();
        } }, sentence(step)),
        button('↑', () => move(-1), 'quiet icon', { disabled: i === 0, 'aria-label': 'Move up' }),
        button('↓', () => move(1), 'quiet icon', { disabled: i === data.steps.length - 1, 'aria-label': 'Move down' }),
        button('×', () => {
          const [gone] = data.steps.splice(i, 1);
          chosen = null;
          edited();
          toast('Step removed', { action: 'Undo', run: () => { data.steps.splice(i, 0, gone); edited(); } });
        }, 'quiet icon', { 'aria-label': 'Remove step' })),
      outcome && h('div.outcome', null, h(`span${outcome.ok ? '.soft' : '.error'}`, null, outcome.text),
        Number.isInteger(outcome.shot) && h('button', { type: 'button', onclick: () => { chosen = i; phone.show(outcome.shot); draw(); } }, 'Show')),
      chosen === i && stepOptions(step));
  }

  const steps = () => {
    const first = results?.find((r) => r.step === null);
    return h('div.stack', null, h('h2', null, 'Steps'),
      first && h(`p.small${first.ok ? '.soft' : '.error'}`, null, first.text),
      data.steps.length ? data.steps.map(stepCard) : h('div.card.empty', null, 'No steps yet. Add the first button to press.'),
      h('div', null, button('+ Add a step', addStep)));
  };

  const collecting = () => {
    const { collect } = data;
    return h('div.stack', null, h('h2', null, 'What to collect'),
      h('div.card.stack', null,
        field('Where it may tap', h('div.row', null, h('span', null, collect.area ? 'Drawn, shown in blue' : 'Not drawn yet'),
          button(collect.area ? 'Draw again' : 'Draw', () => phone.pick('Draw a box around where it may tap. Leave out buttons and menus',
            (shot, [x, y, w, height]) => {
              const { naturalWidth, naturalHeight } = phone.img;
              collect.area = [x / naturalWidth, y / naturalHeight, (x + w) / naturalWidth, (y + height) / naturalHeight]
                .map((n) => Math.round(n * 1000) / 1000);
              phone.endPick();
              edited();
            }, [], { exact: true }), 'quiet'))),
        field('Things to collect', h('div', null, button('Find them for me', async (e) => {
          if (!phone.count) { toast('Record first'); return; }
          const el = e.currentTarget;
          el.textContent = 'Looking...';
          const more = await attempt(() => suggest(group(), [...list(collect.still), ...list(collect.falling)], collect.area), el);
          el.textContent = 'Find them for me';
          if (!more) return;
          for (const kind of ['still', 'falling']) put(collect, kind, [...new Set([...list(collect[kind]), ...more[kind]])]);
          edited();
        })), 'Shows what the bot found in the recording. Or add them yourself:'),
        field('Things that stay still', slot(collect, 'still', 'Click one of them', { base: 'ore', many: true, anywhere: true }),
          'Ores and the like. A gold version needs its own picture.'),
        field('Things that fall', slot(collect, 'falling', 'Click one of them', { base: 'falling', many: true, anywhere: true }),
          'Snowflakes and the like. They may spin.'),
        field('Things that fly across', slot(collect, 'flying', 'Click one of them', { base: 'flying', many: true, anywhere: true }),
          'Stars and the like. They may spin, and go any way.')),
      resultLine);
  };

  // The whole page

  async function test(event) {
    const el = event.currentTarget;
    el.textContent = 'Testing...';
    const answer = await attempt(() => api('test', { name, data }), el);
    el.textContent = 'Test';
    if (!answer) return;
    ({ results } = answer);
    if (collects) {
      const best = results.reduce((a, b) => ((b.good?.length ?? 0) + (b.falling?.length ?? 0) * 3
        > (a.good?.length ?? 0) + (a.falling?.length ?? 0) * 3 ? b : a));
      phone.show(best.shot);
      const right = results.filter((r) => r.ok).length;
      toast(right ? `On the right screen in ${right} of ${results.length} pictures. Go through them to see what it would tap`
        : 'Its screen is in none of the pictures. Open it in the game and record again');
    } else {
      const last = results.at(-1);
      chosen = null;
      if (Number.isInteger(last.shot)) phone.show(last.shot);
      toast(last.ok ? 'It gets to the end' : 'It would stop, see the step in red');
    }
    draw();
    drawResult();
    phone.paint();
  }

  async function save(event, then = 'home') {
    const done = await attempt(async () => {
      await api('save_macro', { name, data, old });
      return true;
    }, event.currentTarget);
    if (!done) return;
    saved = JSON.stringify([name, data]);
    await app.refresh();
    if (then === 'home') toast(old ? 'Saved' : 'Saved. Switch it on when you want to use it');
    app.go(then, { name });
  }

  let more = false; // the rarely needed settings are open
  function draw() {
    const top = side.scrollTop;
    side.replaceChildren();
    const others = app.state.items.filter((i) => i.name !== old && (i.data?.screen || i.name === data.under)).map((i) => i.name);
    add(side, [
      h('div.row.bar', null, button('‹ Back', () => app.go('home'), 'quiet'), h('h1.grow', null, name || 'No name'),
        button('Test', test, '', { title: 'Tries it on the recording. Nothing gets tapped' }),
        button('Save and try it', (e) => save(e, 'trial'), '', { title: 'Then runs it once in the game, step by step' }), button('Save', (e) => save(e), 'main')),
      h('div.card.stack', null,
        field('Name', h('input', { type: 'text', value: name, onchange: (e) => { name = e.target.value.trim().replace(/\s+/g, '_'); draw(); } })),
        field('Label', labelPicker(data.label ?? '', (text) => put(data, 'label', text)), 'Shows it together with others, like in a folder.'),
        field('Its screen', slot(data, 'when', 'Click something only this screen has, such as its title', { base: 'title' }),
          insideMenu() ? `Not needed. It only runs while ${data.under} is open.` : list(data.when).length > 1 ? 'It starts when any one of these is showing.' : 'It only works while this is showing.'),
        missing().length > 0 && h('div.error.stack', { style: 'gap: 8px' },
          h('p', null, 'Step 1 also looks for ', either(missing()), ', but the macro does not start when only that is showing.'),
          h('div', null, button('Start on any of them', () => { put(data, 'when', [...list(data.when), ...missing()]); edited(); }))),
        field('How often', h('div.row', null, 'every', seconds(data, 'every', 60), 'seconds')),
        (others.length > 0 || data.under) && field('Runs inside', h('select', { value: data.under ?? '', onchange: (e) => { put(data, 'under', e.target.value); edited(); } },
          h('option', { value: '' }, 'Anywhere'), others.map((n) => h('option', { value: n }, n)))),
        (data.unless || !collects) && h('details', { open: more || Boolean(data.unless || data.screen), ontoggle: (e) => { more = e.target.open; } },
          h('summary.small.soft', null, 'More'), h('div.stack', { style: 'margin-top: 12px' },
            field('Not while this shows', slot(data, 'unless', 'Click what must not be showing', { base: 'label' })),
            !collects && field('Makes a menu', slot(data, 'screen', 'Click something that only shows inside the menu', { base: 'title' }),
              'What shows once this menu is open. Then you can put other macros inside it.')))),
      collects ? collecting() : steps(),
    ]);
    side.scrollTop = top;
  }

  draw();
  add(page, h('div.editor', null, side, phone.el));
  return {
    changed: draw,
    pulse: (before) => {
      if (before?.shots.id !== app.pulse.shots.id) { results = null; draw(); }
      phone.pulse(before);
    },
    unsaved,
    leave: async () => !unsaved() || confirm('Leave without saving?', 'Your changes to this will be lost. Pictures you made are kept.', 'Leave', true),
  };
}
