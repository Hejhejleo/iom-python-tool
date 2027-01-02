// The list of everything the bot can do.
import { add, api, app, attempt, button, either, h, howOften, list, means, sentence, source, toast } from './ui.js';
import { guideCards, make } from './guide.js';
import { connect } from './connect.js';
import { askLabel, labelOf, labels } from './labels.js';
import { exportFile, importFile } from './share.js';

let logs = [];
let nowBox = null;
const open = new Set(); // names of cards that show what they do

/** One log. It follows the newest line, but stands still while you are scrolled up to read. */
function makeLog(detail, label, empty) {
  const KEEP = 500;
  const READING = 3000; // lines to keep while someone reads, so what they look at is not taken away
  const box = h(`div.log${detail ? '.details' : ''}`, { tabindex: 0, 'aria-label': label }, h('p.soft', null, empty));
  const newer = button('', () => { box.scrollTop = box.scrollHeight; look(); }, 'newer', { hidden: true });
  let last = 0;    // id of the newest line in the box
  let unread = 0;
  let follows = true;
  /** Takes old lines out at the top, without moving what is on the screen. */
  const trim = (most) => {
    const extra = box.childElementCount - most;
    if (extra <= 0) return;
    const before = box.scrollHeight;
    const at = box.scrollTop;
    [...box.children].slice(0, extra).forEach((line) => line.remove());
    if (!follows) box.scrollTop = at - (before - box.scrollHeight);
  };
  /** Is the newest line in view? */
  const look = () => {
    follows = box.scrollTop + box.clientHeight > box.scrollHeight - 30;
    if (follows) { unread = 0; newer.hidden = true; }
  };
  box.addEventListener('scroll', look);
  const draw = () => {
    const lines = app.lines.filter((line) => line.detail === detail && line.id > last);
    if (!lines.length) return;
    look(); // the browser tells about scrolling a bit late
    if (!last) box.replaceChildren();
    last = lines.at(-1).id;
    box.append(...lines.map((line) => h('div', null, h('time', null, line.time), line.text)));
    trim(follows ? KEEP : READING);
    if (follows) { box.scrollTop = box.scrollHeight; return; }
    unread += lines.length;
    newer.textContent = `↓ ${unread} new line${unread === 1 ? '' : 's'}`;
    newer.hidden = false;
  };
  return { el: h('div.log-place', null, box, newer), draw };
}

export function drawLog() {
  logs.filter((log) => log.el.isConnected).forEach((log) => log.draw());
}

/** The banner with the macro and the step it is at. */
export function drawNow() {
  if (!nowBox?.isConnected || !app.state) return;
  const { now, running, trial } = app.pulse;
  const busy = running || ['running', 'asking'].includes(trial?.state);
  const looks = JSON.stringify([now, busy, app.pulse.revision]);
  if (nowBox.dataset.looks === looks) return;
  nowBox.dataset.looks = looks;
  nowBox.classList.toggle('on', Boolean(now?.macro));
  if (!now?.macro) {
    nowBox.replaceChildren(h('span.soft', null, now?.text ?? (busy ? 'Looking for something to do' : 'Not running')));
    return;
  }
  nowBox.scrollTop = 0;
  nowBox.replaceChildren(h('div.row', null, h('b.grow', null, now.macro.join(' › ')),
    now.step && h('span.soft.small', null, `Step ${now.step} of ${now.of}`)),
  h('div.small', null, now.does ? sentence(now.does) : now.text));
}

async function remove(item) {
  const answer = await attempt(() => api('delete_macro', { name: item.name }));
  if (!answer) return;
  await app.refresh();
  toast(`${item.name} deleted. Its pictures are kept`, { action: 'Undo', run: async () => {
    await attempt(() => api('undo', { key: answer.undo }));
    await app.refresh();
  } });
}

async function duplicate(item) {
  const copy = await attempt(() => api('duplicate', { name: item.name }));
  if (!copy) return;
  await app.refresh();
  app.go('editor', { name: copy.name });
  toast(`This is the copy, called ${copy.name}. Change what is different`);
}

async function allOff() {
  const answer = await attempt(() => api('switch_all_off'));
  if (!answer) return;
  await app.refresh();
  toast('Everything is switched off', { action: 'Undo', run: async () => {
    await attempt(async () => { for (const name of answer.names) await api('switch', { name, on: true }); });
    await app.refresh();
  } });
}

function whatItDoes({ data, about }) {
  if (!data) return h('p', null, about);
  const parts = [];
  if (data.under) parts.push(h('p', null, `Runs inside ${data.under}.`));
  if (data.screen) parts.push(h('p', null, 'A menu. Macros inside it run while ', either(data.screen), ' is showing.'));
  if (data.when) parts.push(h('p', null, 'Works while ', either(data.when), ' is showing.'));
  if (data.unless) parts.push(h('p', null, 'Does nothing while ', either(data.unless), ' is showing.'));
  if (data.steps?.length) parts.push(h('ol', null, data.steps.map((step) => h('li', null, sentence(step)))));
  const { still, falling, flying } = data.collect || {};
  if (still) parts.push(h('p', null, 'Taps things that stay still: ', either(still)));
  if (falling) parts.push(h('p', null, 'Taps falling things: ', either(falling)));
  if (flying) parts.push(h('p', null, 'Taps things that fly across: ', either(flying)));
  return h('div.stack', null, parts);
}

function summary(item) {
  if (item.kind === 'code') return 'Built in, written in Python';
  const { data } = item;
  const often = howOften(data.every ?? 60);
  if (data.collect) return `Collects things, ${often}`;
  if (data.screen) return data.steps.length ? 'Menu, opened by the bot' : 'Menu, opened by you';
  return `${data.steps.length} step${data.steps.length > 1 ? 's' : ''}, ${often}`;
}

/** A few of its pictures, to recognise it at a glance. */
function strip({ data }) {
  const names = data.collect ? [...list(data.collect.still), ...list(data.collect.falling), ...list(data.collect.flying)]
    : data.steps.flatMap((step) => list(step.tap));
  const found = names.flatMap((n) => app.state.pictures.find((p) => means(n, p.name)) ?? []);
  return h('div.strip', { 'aria-hidden': 'true' }, [...new Set(found)].slice(0, 5).map((p) => h('img', { src: source(p), alt: '' })));
}

function card(item, child) {
  if (item.kind === 'broken') {
    return h('div.card', null, h('div.head', null, h('div.grow', null, h('h3', null, item.name),
      h('p.error.small', null, `Cannot be used: ${item.error}`)),
    button('Delete', () => remove(item), 'quiet danger')));
  }
  const parent = app.state.items.find((i) => i.name === item.parent);
  const tripped = item.enabled && app.pulse.off.includes(item.name);
  const details = h('div.says.small', { hidden: !open.has(item.name) }, whatItDoes(item));
  const more = button(open.has(item.name) ? 'Hide' : 'What it does', () => {
    if (!open.delete(item.name)) open.add(item.name);
    details.hidden = !open.has(item.name);
    more.textContent = details.hidden ? 'What it does' : 'Hide';
  }, 'quiet');
  let note = '';
  if (tripped) note = 'Switched itself off after problems. See the log';
  else if (item.enabled && item.parent && !parent) note = `Does not run: ${item.parent} is missing`;
  else if (item.enabled && parent && !parent.enabled) note = `Waits until ${item.parent} is switched on`;
  return h('div.card', { class: `${child ? 'child' : ''} ${item.enabled ? '' : 'faded'}` },
    h('div.head', null,
      h('input.switch', { type: 'checkbox', role: 'switch', checked: item.enabled && !tripped, 'aria-label': item.name,
        onchange: async (e) => {
          await attempt(() => api('switch', { name: item.name, on: e.target.checked }));
          await app.refresh();
        } }),
      h('div.grow', null, h('h3', null, item.name), h('p.soft.small', null, summary(item)),
        note && h('p.error.small', null, note)),
      item.data && strip(item),
      h('div.buttons', null, more,
      item.data?.screen && button('+ Add inside', () => make(item.name)),
      item.data && item.data.steps?.length !== 0 && button('Try it', () => app.go('trial', { name: item.name }), '', { title: 'Runs it once and shows every step' }),
      item.data && button(labelOf(item) || '+ Label', () => askLabel(item), 'quiet', { title: 'Puts it together with others, like in a folder' }),
      item.data && button('Edit', () => app.go('editor', { name: item.name })),
      item.data && button('Duplicate', () => duplicate(item), 'quiet', { title: 'Makes a copy, for something similar' }),
      item.data && button('Delete', () => remove(item), 'quiet'))),
    details);
}

/** The macros per label, each with a heading that opens and closes it. Without labels it is one plain list. */
function groups() {
  const { items } = app.state;
  const all = labels();
  if (!all.length) return tree(items);
  // What is inside a menu stays with that menu, unless it has a label of its own.
  const place = (item, seen = []) => {
    const parent = !labelOf(item) && !seen.includes(item) && items.find((i) => i.name === item.parent);
    return parent ? place(parent, [...seen, item]) : labelOf(item);
  };
  return [...all, ''].flatMap((label) => {
    const mine = items.filter((i) => place(i) === label);
    if (!mine.length) return [];
    const closed = app.state.closed_labels.includes(label);
    const on = mine.filter((i) => i.enabled).length;
    return [h('section.stack', null, h('button.fold', { type: 'button', 'aria-expanded': String(!closed), title: closed ? 'Open' : 'Close',
      onclick: () => attempt(async () => { await api('fold_label', { label, closed: !closed }); await app.refresh(); }) },
    h('span.arrow', { 'aria-hidden': 'true' }, closed ? '▸' : '▾'), h('h2', null, label || 'No label'),
    h('span.soft.small', null, `${mine.length}${on ? `, ${on} switched on` : ''}`)), !closed && tree(mine))];
  });
}

function tree(items) {
  const names = new Set(items.map((i) => i.name));
  const drawn = [];
  const seen = new Set();
  const show = (item, depth) => {
    if (seen.has(item.name)) return;
    seen.add(item.name);
    drawn.push(card(item, depth));
    items.filter((i) => i.parent === item.name).forEach((i) => show(i, depth + 1));
  };
  items.filter((i) => !names.has(i.parent)).forEach((i) => show(i, 0));
  items.forEach((i) => show(i, 0)); // only left over when two sit under each other
  return drawn;
}

export function home(page) {
  logs = [makeLog(false, 'Log', 'What the bot does shows up here.'), makeLog(true, 'Details', 'Every tap shows up here.')];
  nowBox = h('div.now');
  const top = h('section.stack');
  const draw = () => {
    if (!app.state.items.length && !app.pulse.device) {
      top.replaceChildren(h('div', null, h('h1', null, 'Welcome'), h('p.soft', null, 'Two steps, and the bot can do something for you.')),
        h('div.card.stack', { style: 'padding: 22px' }, h('h2', null, '1. Connect your phone or emulator'),
          h('p.soft', null, 'Start the emulator, or plug in the phone, and open the game. The bot finds it by itself.'),
          h('div.row', null, button('Connect', connect, 'main'))),
        h('div.card.stack.faded', { style: 'padding: 22px' }, h('h2', null, '2. Choose what it should do'),
          h('p.soft', null, 'This comes next. It asks you a few questions, and you click the answers in the game\'s own pictures.')));
      return;
    }
    if (!app.state.items.length) { // nothing yet, so start with the guides
      top.replaceChildren(h('div', null, h('h1', null, 'What should the bot do?'),
        h('p.soft', null, 'Pick one. It asks you a few questions, and you click the answers in the game\'s own pictures.')),
      guideCards(), h('div.row', null, h('span.soft', null, 'Do you have a file with macros?'), button('Import', importFile)));
      return;
    }
    top.replaceChildren(h('div.row.wrap', null, h('div.grow', null, h('h1', null, 'What the bot does'),
      h('p.soft', null, 'Switch on what you want, then press Start.')), 
    app.state.items.some((i) => i.enabled) && button('Switch all off', allOff, 'quiet'),
    button('Import', importFile, 'quiet', { title: 'Adds macros and pictures from a file' }),
    button('Export', exportFile, 'quiet', { title: 'Puts macros and their pictures in a file' }), button('+ New', () => make(), 'main')), ...groups());
  };
  add(page, h('div.home', null, top,
    h('aside.stack', null, h('div.card.stack', null, h('h2', null, 'Activity'), nowBox, logs[0].el),
      h('div.card.stack', null, h('div', null, h('h2', null, 'Details'),
        h('p.soft.small', null, 'Every tap and how alike it was, to find out why something went wrong.')), logs[1].el),
      h('div.card.stack', null, h('h2', null, 'What does it recognise?'),
        h('p.soft.small', null, 'Takes one screenshot and shows which of your pictures are on it. Nothing gets tapped.'),
        button('Look at the game now', () => app.go('pictures', { look: true }))))));
  draw();
  drawLog();
  drawNow();
  return { changed: draw, pulse: (old) => { if (String(old?.off) !== String(app.pulse.off) || old?.device?.serial !== app.pulse.device?.serial) draw(); } };
}
