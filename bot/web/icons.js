// Letting the bot find icons: the "Add icons" page, and the suggestions in the editor.
import { add, api, app, attempt, button, dialog, h, title, toast } from './ui.js';
import { Phone, piece } from './phone.js';
import { freeName } from './choose.js';

const seconds = (group) => (group === 'event' ? 15 : 6); // things that fall take a while to show up
const SCREENS = [['main', 'Main screen'], ['shop', 'Shop'], ['event', 'Event']];
const pause = (ms) => new Promise((done) => { setTimeout(done, ms); });
export const tidy = (text) => text.trim().replace(/\s+/g, '_');

/** Asks the bot for the icons in the recording it has. */
async function search() {
  const answer = await api('find_icons');
  // The page hears about a new recording a moment later.
  for (let i = 0; i < 50 && app.pulse.shots.id !== answer.id; i += 1) await pause(100);
  return answer;
}

/** Tiles to choose icons from. chosen() gives what was picked. */
function tiles(answer, group, { known = false, look = () => {}, changed = () => {} } = {}) {
  const taken = new Set();
  const items = answer.icons.filter((icon) => known || !icon.known).map((icon) => {
    let base = icon.known ? title(icon.known) : '';
    if (!base) {
      const kind = icon.kind === 'falling' ? 'falling' : 'icon';
      for (let n = 1; !base || taken.has(base); n += 1) base = freeName(group(), `${kind}_${n}`).split('/')[1];
      taken.add(base);
    }
    return { icon, name: base, on: false, never: false };
  });
  const draw = (item) => {
    const { icon } = item;
    const often = icon.kind === 'falling' ? 'Falls' : icon.count > 1 ? `${icon.count} of these` : 'One of these';
    const pick = h('input', { type: 'checkbox', checked: item.on, 'aria-label': `Keep ${item.name}`,
      onchange: (e) => { item.on = e.target.checked; el.classList.toggle('on', item.on); changed(); } });
    const el = h('div.tile.pickable', { onpointerenter: () => look(icon) },
      h('label.frame', null, piece(icon.shot, icon.box, answer.id)),
      h('div.row', { style: 'gap: 6px' }, pick, icon.known ? h('b.grow', null, item.name)
        : h('input.grow', { type: 'text', value: item.name, 'aria-label': 'Name', onfocus: () => look(icon),
          onchange: (e) => { item.name = tidy(e.target.value); changed(); } })),
      h('span.small.soft', null, icon.known ? `${often}, you have it` : often),
      !icon.known && h('label.check.small', null, h('input', { type: 'checkbox',
        onchange: (e) => { item.never = e.target.checked; if (item.never && !item.on) pick.click(); } }), 'Never tap this'));
    el.querySelector('label.frame').addEventListener('click', () => pick.click());
    return el;
  };
  return { el: h('div.grid', null, items.map(draw)), count: items.length, chosen: () => items.filter((i) => i.on) };
}

/** Saves what was picked. Returns [{icon, name}], names in full. */
async function keep(answer, group, chosen) {
  const fresh = chosen.filter((i) => !i.icon.known);
  const { names } = fresh.length ? await api('save_icons', { recording: answer.id, icons: fresh.map((i) => ({
    name: `${i.never ? 'never' : group}/${i.name}`, shot: i.icon.shot, box: i.icon.box,
    anywhere: i.icon.kind === 'falling' || i.icon.count > 1 })) }) : { names: [] };
  await app.refresh();
  return [...fresh.map((i, n) => ({ icon: i.icon, never: i.never, name: names[n] })),
    ...chosen.filter((i) => i.icon.known).map((i) => ({ icon: i.icon, name: i.icon.known }))];
}

/** For the collector editor: icons from the recording. Resolves with {still, falling}. */
export async function suggest(group, have, area) {
  const answer = await search();
  const [left, top, right, bottom] = area || [0, 0, 1, 1];
  const { size } = answer;
  answer.icons = answer.icons.filter(({ box: [x, y, w, tall], known }) => !have.includes(known)
    && !known?.startsWith('never/') && x + w / 2 > left * size[0] && x + w / 2 < right * size[0]
    && y + tall / 2 > top * size[1] && y + tall / 2 < bottom * size[1]);
  return dialog((close) => {
    const grid = tiles(answer, () => group, { known: true });
    const use = async (event) => {
      const kept = await attempt(() => keep(answer, group, grid.chosen()), event.currentTarget);
      if (!kept) return;
      const names = (kind) => kept.filter((k) => !k.never && k.icon.kind === kind).map((k) => k.name);
      close({ still: names('still'), falling: names('falling') });
    };
    return h('div.stack', null, h('h2', null, 'What should it collect?'),
      h('p.soft', null, grid.count ? 'Tick the things to collect. The bot does not know what they are, so leave out enemies and scenery.'
        : 'Nothing new found here. Record a little longer, or draw a box yourself.'),
      grid.el, h('div.row', { style: 'justify-content: flex-end' }, button('Cancel', () => close()),
        button('Collect these', use, 'main', { disabled: !grid.count })));
  }, true);
}

/** The page: one screen of the game at a time. */
export function icons(page) {
  let group = '';
  let answer = null;
  let grid = null;
  let busy = '';
  let spot = null;
  let left = false;
  const phone = new Phone({
    empty: ['Nothing scanned yet', 'Open the screen you want in the game, then press Find icons.'],
    marks: (index) => {
      if (!answer || answer.id !== app.pulse.shots.id) return {};
      if (spot?.shot === index) {
        const [x, y, w, tall] = spot.box;
        return { good: [spot.box], point: [x + w / 2, y + tall / 2] };
      }
      return { good: answer.icons.filter((i) => i.shot === index).map((i) => i.box) };
    },
  });
  const side = h('div.side.stack');
  const look = (icon) => { spot = icon; phone.show(icon.shot); };
  const valid = () => /^[\p{L}\p{N}_-]+$/u.test(group) && group !== 'never';
  const say = (text) => { busy = text; draw(); };

  async function run(scan) {
    if (!valid()) { toast('First choose which screen this is', { error: true }); return; }
    answer = grid = spot = null;
    await attempt(async () => {
      if (scan) {
        await api('record');
        for (let i = seconds(group); i > 0 && !left; i -= 1) { say(`Watching the screen, ${i}...`); await pause(1000); }
        await api('stop_recording');
        if (left) return;
      }
      say('Looking for icons...');
      const found = await search();
      grid = tiles(found, () => group, { look, changed: () => drawEnd() });
      answer = found;
      phone.paint();
    });
    if (!left) say('');
  }

  const end = h('div.row.wrap');
  const drawEnd = () => {
    const chosen = grid?.chosen() ?? [];
    end.replaceChildren(button(chosen.length ? `Keep ${chosen.length}` : 'Keep', save, 'main', { disabled: !chosen.length }),
      h('span.soft.small.grow', null, chosen.length ? '' : 'Tick the icons you want. Names are optional.'));
  };

  async function save(event) {
    const kept = await attempt(() => keep(answer, group, grid.chosen()), event.currentTarget);
    if (!kept) return;
    const some = kept.filter((k) => !k.never);
    const many = some.filter((k) => k.icon.kind === 'falling' || k.icon.count > 1);
    answer = grid = spot = null;
    draw();
    const next = await dialog((close) => h('div.stack', null,
      h('h2', null, `${kept.length} ${kept.length === 1 ? 'icon' : 'icons'} added`),
      h('p.soft', null, 'What do you want to do now?'),
      h('div.choices', null,
        many.length > 0 && h('button.choice', { type: 'button', onclick: () => close('collect') }, h('h3', null, 'Collect them'),
          h('p.soft.small', null, 'Keep tapping the ones that fall or that there are several of.')),
        some.length > 0 && h('button.choice', { type: 'button', onclick: () => close('steps') }, h('h3', null, 'Press them in order'),
          h('p.soft.small', null, 'Make a macro. You pick which button comes first.')),
        h('button.choice', { type: 'button', onclick: () => close() }, h('h3', null, 'Add another screen'),
          h('p.soft.small', null, 'Go on with a different part of the game.')),
        h('button.choice', { type: 'button', onclick: () => close('home') }, h('h3', null, 'That is all'),
          h('p.soft.small', null, 'You can always add more later.')))));
    if (next === 'home') app.go('home');
    else if (next === 'steps') app.go('editor', { name: freeItem(`${group}_macro`), kind: 'steps' });
    else if (next === 'collect') {
      const names = (kind) => many.filter((k) => k.icon.kind === kind).map((k) => k.name);
      app.go('editor', { name: freeItem(`${group}_things`), kind: 'collect', add: { still: names('still'), falling: names('falling') } });
    } else { group = ''; draw(); }
  }

  const freeItem = (base) => {
    let name = base;
    for (let n = 2; app.state.items.some((i) => i.name === name); n += 1) name = `${base}_${n}`;
    return name;
  };

  function draw() {
    const count = (name) => app.state.pictures.filter((p) => p.name.startsWith(`${name}/`)).length;
    const choose = (name) => { group = name; draw(); };
    const other = !SCREENS.some(([name]) => name === group);
    side.replaceChildren(
      h('div.row', null, button('‹ Back', () => app.go('pictures'), 'quiet'), h('h1.grow', null, 'Add icons')),
      h('p.soft', null, 'Pick one screen of the game. The bot looks at it, finds the icons, and you keep the ones you want. Do only the screens you need.'),
      h('div.card.stack', null, h('h2', null, '1. Which screen?'),
        h('div.row.wrap', null, SCREENS.map(([name, text]) => h('button.choice.chip', { type: 'button', 'aria-pressed': String(group === name),
          onclick: () => choose(name) }, text, count(name) > 0 && h('span.soft.small', null, ` ${count(name)} saved`))),
        h('input', { type: 'text', class: "grow", placeholder: "or another, such as fishing", value: other ? group : '', 'aria-label': 'Another screen',
          onchange: (e) => choose(tidy(e.target.value)) }))),
      h('div.card.stack', null, h('h2', null, '2. Open it in the game'),
        h('p.soft.small', null, `Then let the bot watch for ${seconds(group)} seconds. Nothing gets tapped. For things that fall now and then, press Record on the right and take as long as you like.`),
        h('div.row.wrap', null, button(busy || 'Find icons', () => run(true), 'main', { disabled: Boolean(busy) || app.pulse.recording }),
          phone.count > 0 && !busy && !answer && button('Use the pictures on the right', () => run(false)))),
      ...(answer ? [h('div.stack', null, h('h2', null, '3. Keep what you want'),
        h('p.soft.small', null, grid.count ? `${grid.count} new. Point at one to see where it is. Does a button cost something? Tick "Never tap this".` : 'Nothing new here. The bot knows everything it found.'),
        grid.el, answer.icons.some((i) => i.known) && h('p.soft.small', null,
          `You already have: ${[...new Set(answer.icons.map((i) => i.known).filter(Boolean))].map(title).join(', ')}`)),
      h('div.bar.bottom', null, end)] : []));
    drawEnd();
  }

  draw();
  add(page, h('div.editor', null, side, phone.el));
  return {
    pulse: (old) => {
      if (old?.shots.id !== app.pulse.shots.id && answer && answer.id !== app.pulse.shots.id) { answer = grid = spot = null; draw(); }
      phone.pulse(old);
      if (old?.recording !== app.pulse.recording && !busy) draw();
    },
    leave: async () => { left = true; return true; },
  };
}
