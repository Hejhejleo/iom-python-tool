// All pictures: what they are for, how well they work, and changing them.
import { add, api, app, attempt, button, confirm, dialog, h, picture, section, source, title, toast, uses } from './ui.js';
import { keep, sectionPicker, tidy } from './choose.js';
import { Phone } from './phone.js';

let look = null; // the last answer to "what is on the screen now": {id, found}

const usable = (p) => p.name.startsWith('never/') || uses(p.name).length > 0;

function about(p) {
  if (p.error) return h('span.small.error', null, 'Cannot be used');
  const seen = look?.id === app.pulse.shots.id && look.found.find((f) => f.name === p.name);
  if (seen) {
    return seen.boxes.length ? h('span.small', { style: 'color: var(--good)' }, `On the screen, ${Math.round(seen.score * 100)}% alike`)
      : h('span.small.soft', null, seen.score === null ? 'Too big for this screen' : `Not on the screen, ${Math.max(0, Math.round(seen.score * 100))}% at best`);
  }
  if (p.name.startsWith('never/')) return h('span.small.soft', null, 'Never tapped');
  const macros = [...new Set(uses(p.name).map((u) => u.macro))];
  return h('span.small.soft', null, macros.length ? `Used by ${macros.join(', ')}` : 'Not used');
}

/** Opens the phone's screen to draw one box. Resolves with a saved picture's name. */
function capture(text, options) {
  return dialog((close) => {
    const phone = new Phone();
    phone.el.style.cssText = 'height: min(76vh, 900px); border: 0';
    phone.pick(text, async (shot, box, mask) => {
      const name = await keep(shot, box, options, mask);
      if (name) close(name);
    }, [], { stay: true });
    watching.add(phone);
    return h('div.stack', null, h('div.row', null, h('h2.grow', null, text), button('Close', () => close())), phone.el);
  }, true).finally(() => watching.clear());
}
const watching = new Set();

function details(name) {
  const p = picture(name);
  const never = name.startsWith('never/');
  const set = (values) => attempt(async () => { await api('set_picture', { name, values }); await app.refresh(); });
  return dialog((close) => {
    const used = uses(name);
    const [group, short] = name.split('/');
    let part = group;
    const rename = h('input', { type: 'text', value: short, 'aria-label': 'Name' });
    const strict = h('span.soft.small', null, `${Math.round((p.info.threshold ?? 0.9) * 100)}%`);
    const [right, down] = p.info.offset || [0, 0];
    const beside = [right, down].map((value, i) => h('input', { type: 'number', value, 'aria-label': i ? 'Pixels down' : 'Pixels to the right',
      onchange: () => {
        const values = beside.map((b) => Math.round(+b.value) || 0);
        set({ offset: values.some(Boolean) ? values : null });
      } }));
    const field = (label, control, help) => h('div.field', null, h('span', null, label), control, help && h('span.soft.small', null, help));
    return h('div.stack', null,
      h('div.row', null, h('h2.grow', null, `${section(name)} › ${title(name)}`), button('Close', () => close(), 'quiet')),
      h('div.frame.big', null, h('img', { src: source(p), alt: '' })),
      p.error && h('p.error', null, p.error),
      h('div', null, h('h3', null, 'What it is for'),
        never ? h('p', null, 'The bot never taps this or right next to it, in anything it does.')
          : used.length ? used.map((u) => h('p.row', { style: 'gap: 6px' },
            h('button.pic', { type: 'button', style: 'padding-left: 8px', onclick: () => { close(); app.go('editor', { name: u.macro }); } }, u.macro), u.role))
            : h('p.soft', null, 'Nothing uses it, so it can go.')),
      !never && field('Which screen', sectionPicker(group, (value) => { part = value; }), 'Then press Rename.'),
      field('Name', h('div.row', null, rename, button('Rename', async (e) => {
        const wanted = `${part}/${tidy(rename.value)}`;
        if (wanted === name) return;
        const done = await attempt(async () => { await api('rename_picture', { name, new: wanted }); await app.refresh(); return true; }, e.currentTarget);
        if (done) { close(); toast('Renamed, everywhere it is used'); }
      })), 'Macros that use it follow along.'),
      field('How alike it must be', h('div.row', null, h('input.grow', { type: 'range', min: 60, max: 99, value: Math.round((p.info.threshold ?? 0.9) * 100),
        'aria-label': 'How alike it must be',
        oninput: (e) => { strict.textContent = `${e.target.value}%`; }, onchange: (e) => set({ threshold: e.target.value / 100 }) }), strict),
      'Lower finds it more easily, but may mistake other things for it. Things to collect have their own setting.'),
      !never && field('Tap beside it', h('div.row', null, beside[0], 'right', beside[1], 'down'), 'For a label under a button, for example. 0 and 0 taps the middle.'),
      h('label.check', null, h('input', { type: 'checkbox', checked: p.info.colour === false, onchange: (e) => set({ colour: e.target.checked ? false : null }) }), 'Any colour will do'),
      p.info.area && h('label.check', null, h('input', { type: 'checkbox', onchange: (e) => set({ area: e.target.checked ? null : p.info.area }) }), 'It can be anywhere on the screen, not only near where it was picked'),
      never && h('label.check', null, h('input', { type: 'checkbox', checked: p.info.blocks === 'screen',
        onchange: (e) => set({ blocks: e.target.checked ? 'screen' : null }) }), 'Tap nothing at all while this is showing'),
      !p.info.screen && h('p.small.soft', null, 'This is an old picture that does not know its screen size. Replace it if it is not found on your device.'),
      h('div.row', null, button('Replace', async () => {
        close();
        if (await capture(`Click the new ${title(name)}`, { group, base: short, replace: name, many: !used.some((u) => u.role.includes('taps')), anywhere: !p.info.area })) toast('Replaced');
      }), h('span.grow'), button('Delete', async () => {
        if (used.length && !(await confirm(`Delete ${title(name)}?`,
          `${[...new Set(used.map((u) => u.macro))].join(', ')} still uses it and may stop working without it.`, 'Delete anyway', true))) return;
        if (never && !(await confirm('Delete this protection?', 'The bot may tap this from now on.', 'Delete', true))) return;
        const answer = await attempt(() => api('delete_picture', { name }));
        if (!answer) return;
        close();
        await app.refresh();
        toast('Picture deleted', { action: 'Undo', run: async () => { await attempt(() => api('undo', { key: answer.undo })); await app.refresh(); } });
      }, 'danger')));
  });
}

export function pictures(page, options) {
  let text = '';
  let only = 'all';
  const groups = h('div.stack', { style: 'gap: 24px' });

  const draw = () => {
    const shown = app.state.pictures.filter((p) => p.name.replaceAll('_', ' ').includes(text)
      && (only === 'all' || (only === 'unused' && !usable(p))
        || (only === 'seen' && look?.found.some((f) => f.name === p.name && f.boxes.length))));
    const names = [...new Set(shown.map((p) => p.name.split('/')[0]))].sort((a, b) => (b === 'never') - (a === 'never') || a.localeCompare(b));
    groups.replaceChildren(...(names.length ? names.map((group) => h('section.stack', null,
      h('div', null, h('h2', null, section(group)),
        group === 'never' && h('p.soft.small', null, 'The bot does not tap these or right next to them. Good for prices and "buy" buttons.')),
      h('div.grid', null, shown.filter((p) => p.name.startsWith(`${group}/`)).map((p) => h('button.tile', { type: 'button', onclick: () => details(p.name) },
        h('div.frame', null, h('img', { src: source(p), alt: '', loading: 'lazy' })), h('b', null, title(p.name)), about(p))))))
      : [h('div.card.empty', null, 'No pictures here.')]));
  };

  const filter = h('div.segments', { role: 'group', 'aria-label': 'Show' });
  const setFilter = (value) => {
    only = value;
    filter.replaceChildren(...[['all', 'All'], ['unused', 'Not used'], ...(look ? [['seen', 'On the screen']] : [])]
      .map(([key, label]) => h('button', { type: 'button', 'aria-pressed': String(only === key), onclick: () => setFilter(key) }, label)));
    draw();
  };
  const lookNow = (el) => attempt(async () => {
    const answer = await api('look');
    look = { id: null, found: answer.found };
    // The number of this screenshot arrives with the next news from the bot.
    for (let i = 0; i < 20 && app.pulse.shots.id === before; i += 1) await new Promise((done) => { setTimeout(done, 100); });
    look.id = before = app.pulse.shots.id;
    setFilter('all');
    const count = look.found.filter((f) => f.boxes.length).length;
    toast(`${count} of ${look.found.length} pictures are on the screen${answer.game ? '' : '. The game is not in front'}`);
  }, el);
  let before = app.pulse.shots.id;

  setFilter('all');
  const lookButton = button('Find on the screen now', () => { before = app.pulse.shots.id; lookNow(lookButton); });
  add(page, h('div.pictures.stack', { style: 'gap: 20px' },
    h('div.row.wrap', null, h('div.grow', { style: 'min-width: 300px' }, h('h1', null, 'Pictures'),
      h('p.soft', null, 'The bot recognises things in the game by these. It only taps what looks like one of them.')),
    lookButton, button('+ Add icons', () => app.go('icons'), 'main'), button('+ Never tap this', async () => {
      if (await capture('Click something it must never tap', { group: 'never', base: 'no_go', many: true, anywhere: true })) toast('It will never tap that');
    })),
    h('div.row.wrap', null, filter, h('input', { type: 'search', placeholder: 'Search pictures', 'aria-label': 'Search pictures',
      oninput: (e) => { text = e.target.value.toLowerCase().replaceAll('_', ' '); draw(); } })),
    groups));
  if (options.look) lookButton.click();
  return { changed: draw, pulse: (old) => watching.forEach((phone) => phone.pulse(old)) };
}
