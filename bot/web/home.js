// The list of everything the bot can do.
import { add, api, app, attempt, button, dialog, either, h, howOften, list, means, sentence, source, toast } from './ui.js';

let logBox = null;
const open = new Set(); // names of cards that show what they do

export function drawLog() {
  if (!logBox?.isConnected) return;
  const atEnd = logBox.scrollTop + logBox.clientHeight > logBox.scrollHeight - 30;
  logBox.replaceChildren(...(app.lines.length
    ? app.lines.map((line) => h('div', null, h('time', null, line.time), line.text))
    : [h('p.soft', null, 'What the bot does shows up here.')]));
  if (atEnd) logBox.scrollTop = logBox.scrollHeight;
}

function newOne() {
  let kind = 'steps';
  return dialog((close) => {
    const name = h('input', { type: 'text', placeholder: 'for example daily_reward', style: 'width: 100%',
      onkeydown: (e) => { if (e.key === 'Enter') make(); } });
    const make = () => {
      const clean = name.value.trim().replace(/\s+/g, '_');
      if (!/^[\p{L}\p{N}_-]+$/u.test(clean)) return toast('Give it a name of letters and numbers', { error: true });
      if (app.state.items.some((i) => i.name === clean)) return toast(`${clean} already exists`, { error: true });
      close();
      return app.go('editor', { name: clean, kind });
    };
    const choice = (value, head, text) => h('button.choice', { type: 'button', 'aria-pressed': String(kind === value),
      onclick: (e) => {
        kind = value;
        for (const el of e.currentTarget.parentNode.children) el.setAttribute('aria-pressed', String(el === e.currentTarget));
      } }, h('h3', null, head), h('p.soft.small', null, text));
    return h('div.stack', null, h('h2', null, 'What should it do?'),
      h('div.choices', null,
        choice('steps', 'Press buttons', 'One thing after the other. For claiming rewards, opening a screen or closing a popup.'),
        choice('collect', 'Collect things', 'Keeps tapping everything of a kind. For ores, snowflakes and other event things.')),
      h('label.stack.tight', null, h('span', null, 'Name'), name),
      h('div.row', { style: 'justify-content: flex-end' }, button('Cancel', () => close()), button('Create', make, 'main')));
  });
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

function whatItDoes({ data, about }) {
  if (!data) return h('p', null, about);
  const parts = [];
  if (data.when) parts.push(h('p', null, 'Works while ', either(data.when), ' is showing.'));
  if (data.unless) parts.push(h('p', null, 'Does nothing while ', either(data.unless), ' is showing.'));
  if (data.steps) parts.push(h('ol', null, data.steps.map((step) => h('li', null, sentence(step)))));
  const { still, falling } = data.collect || {};
  if (still) parts.push(h('p', null, 'Taps things that stay still: ', either(still)));
  if (falling) parts.push(h('p', null, 'Taps falling things: ', either(falling)));
  return h('div.stack', null, parts);
}

function summary(item) {
  if (item.kind === 'code') return 'Built in, written in Python';
  const { data } = item;
  const often = howOften(data.every ?? 60);
  if (data.collect) return `Collects things, ${often}`;
  return `${data.steps.length} step${data.steps.length > 1 ? 's' : ''}, ${often}`;
}

/** A few of its pictures, to recognise it at a glance. */
function strip({ data }) {
  const names = data.collect ? [...list(data.collect.still), ...list(data.collect.falling)]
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
      more,
      item.data && button('Edit', () => app.go('editor', { name: item.name })),
      item.data && button('Delete', () => remove(item), 'quiet')),
    details);
}

function tree() {
  const { items } = app.state;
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
  const cards = h('div.stack');
  logBox = h('div.log', { tabindex: 0, 'aria-label': 'Log' });
  const welcome = h('div');
  const draw = () => {
    cards.replaceChildren(...tree());
    const done = async () => { await attempt(() => api('welcome_done')); await app.refresh(); };
    welcome.replaceChildren(...(app.state.welcome ? [h('div.card.stack', { style: 'border-color: var(--accent-fill)' },
      h('h2', null, 'New here? Let the bot learn your game'),
      h('p.soft', null, 'It can find the icons on your own screen, so it recognises them well. Do only the parts you want to use, such as the shop or the event. You can also skip this and add icons later.'),
      h('div.row', null, button('Add icons', async () => { await done(); app.go('icons'); }, 'main'), button('Not now', done, 'quiet')))] : []));
  };
  add(page, h('div.home', null,
    h('section.stack', null, welcome,
      h('div.row', null, h('div.grow', null, h('h1', null, 'What the bot does'),
        h('p.soft', null, 'Switch on what you want, then press Start.')), button('+ Add icons', () => app.go('icons')), button('+ New', newOne, 'main')),
      cards),
    h('aside.stack', null, h('div.card.stack', null, h('h2', null, 'Activity'), logBox),
      h('div.card.stack', null, h('h2', null, 'What does it recognise?'),
        h('p.soft.small', null, 'Takes one screenshot and shows which of your pictures are on it. Nothing gets tapped.'),
        button('Look at the game now', () => app.go('pictures', { look: true }))))));
  draw();
  drawLog();
  return { changed: draw, pulse: (old) => { if (String(old?.off) !== String(app.pulse.off)) draw(); } };
}
