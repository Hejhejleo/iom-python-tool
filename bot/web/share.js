// Export and import: macros with their pictures, in one file.
import { api, app, attempt, button, dialog, h, picture, section, source, title, toast } from './ui.js';
import { labelOf, labels } from './labels.js';

const count = (n, what) => `${n} ${what}${n === 1 ? '' : 's'}`;

/** Lets the browser save a file. */
function save(name, data) {
  const bytes = Uint8Array.from(atob(data), (letter) => letter.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], { type: 'application/zip' }));
  h('a', { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

export function exportFile() {
  const all = app.state.items.filter((i) => i.data);
  return dialog((close) => {
    const chosen = new Set();
    let everything = false;
    let inside = true;
    let asked = 0;
    const along = h('div.stack.tight');
    const rows = h('div.stack.pick-list');
    const wanted = () => ({ names: everything ? null : [...chosen], inside });
    const go = button('Export', async (e) => {
      const file = await attempt(() => api('share', wanted()), e.currentTarget);
      if (!file) return;
      save(file.name, file.data);
      close();
      toast(`${file.name} is saved with your downloads`);
    }, 'main');
    /** Says what goes in the file, also what comes along by itself. */
    const tell = async () => {
      const mine = asked += 1;
      go.disabled = !everything && !chosen.size;
      if (go.disabled) { along.replaceChildren(h('p.soft.small', null, 'Tick what you want in the file. The pictures it needs come along by themselves.')); return; }
      const found = await attempt(() => api('share_look', wanted()));
      if (!found || mine !== asked) return; // something else was ticked by now
      const more = everything ? [] : found.macros.filter((n) => !chosen.has(n) && !found.inside.includes(n));
      along.replaceChildren(h('p.small', null, `${count(found.macros.length, 'macro')} and ${count(found.pictures.length, 'picture')}`),
        found.inside.length ? h('label.check', null, h('input', { type: 'checkbox', checked: inside,
          onchange: (e) => { inside = e.target.checked; tell(); } }),
        h('span', null, `Also what is inside the menu: ${found.inside.join(', ')}`)) : '',
        more.length ? h('p.soft.small', null, `Comes along, because the others need it: ${more.join(', ')}`) : '',
        found.missing.length ? h('p.error.small', null, `Missing here, so it will not work there either: ${found.missing.join(', ')}`) : '');
    };
    const draw = () => {
      const groups = [...labels(), ''].map((label) => [label, all.filter((i) => labelOf(i) === label)]).filter(([, items]) => items.length);
      const tick = (names, text, tag) => h('label.check', null, h('input', { type: 'checkbox', disabled: everything,
        checked: everything || names.every((n) => chosen.has(n)), onchange: (e) => {
          names.forEach((n) => (e.target.checked ? chosen.add(n) : chosen.delete(n)));
          draw();
        } }), h(tag, null, text));
      rows.replaceChildren(...groups.map(([label, items]) => h('div.stack.tight', null,
        groups.length > 1 && tick(items.map((i) => i.name), label || 'No label', 'b'),
        items.map((i) => h('div', { style: groups.length > 1 ? 'padding-left: 24px' : '' }, tick([i.name], i.name, 'span'))))));
      tell();
    };
    draw();
    return h('div.stack', null, h('div.row', null, h('h2.grow', null, 'Export'), button('Cancel', () => close(), 'quiet')),
      h('p.soft', null, 'Makes one file, to keep safe, to use on another computer, or to give to someone.'),
      h('label.check', null, h('input', { type: 'checkbox', onchange: (e) => { everything = e.target.checked; draw(); } }),
        'Everything, also pictures that no macro uses'),
      rows, along, h('div.row.foot', { style: 'justify-content: flex-end' }, go));
  });
}

const read = (file) => new Promise((done, fail) => {
  const reader = new FileReader();
  reader.onload = () => done(reader.result);
  reader.onerror = () => fail(new Error(`${file.name} cannot be read`));
  reader.readAsDataURL(file);
});

export async function importFile() {
  const data = await dialog((close) => {
    const take = async (file) => {
      if (!file) return;
      if (file.size > 40e6) { toast('This file is too big', { error: true }); return; }
      const text = await attempt(() => read(file));
      const found = text && await attempt(() => api('import_look', { data: text }));
      if (found) close({ text, found });
    };
    const input = h('input', { type: 'file', accept: '.zip', hidden: true, onchange: () => { take(input.files[0]); input.value = ''; } });
    const zone = h('button.choice.drop-zone', { type: 'button', onclick: () => input.click() },
      h('h3', null, 'Choose a file'), h('p.soft.small', null, 'Or drop it here. It is a .zip made by Export.'));
    const el = h('div.stack', null, h('div.row', null, h('h2.grow', null, 'Import'), button('Cancel', () => close(), 'quiet')),
      h('p.soft', null, 'Adds macros and pictures from a file. First it shows what is in there.'), zone, input);
    el.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('on'); });
    el.addEventListener('dragleave', () => zone.classList.remove('on'));
    el.addEventListener('drop', (e) => { e.preventDefault(); zone.classList.remove('on'); take(e.dataTransfer.files[0]); });
    return el;
  });
  if (!data) return;
  const done = await review(data.text, data.found);
  if (!done) return;
  await app.refresh();
  const left = Object.entries(done.left_out);
  const undo = { action: 'Undo', run: async () => { await attempt(() => api('undo', { key: done.undo })); await app.refresh(); } };
  if (done.macros.length || done.pictures) toast(`Added ${count(done.macros.length, 'macro')} and ${count(done.pictures, 'picture')}`, undo);
  if (left.length) {
    await dialog((close) => h('div.stack', null, h('h2', null, 'Not everything could be used'),
      left.map(([name, why]) => h('p', null, h('b', null, name), ` was left out: ${why}`)),
      h('div.row', { style: 'justify-content: flex-end' }, button('OK', () => close(), 'main'))));
  }
}

/** Shows what is in the file, and asks what to do with what is here already but different. */
function review(data, { macros, pictures }) {
  const of = (things, state) => things.filter((t) => t.state === state);
  const fresh = [of(macros, 'new'), of(pictures, 'new')];
  const known = of(macros, 'same').length + of(pictures, 'same').length;
  const choices = { macros: Object.fromEntries(of(macros, 'different').map((m) => [m.name, 'both'])),
    pictures: Object.fromEntries(of(pictures, 'different').map((p) => [p.name, 'mine'])) };
  const clash = Object.keys(choices.macros).length + Object.keys(choices.pictures).length;
  const nothing = !clash && !fresh[0].length && !fresh[1].length;
  return dialog((close) => {
    const pick = (kind, name, options) => h('select', { value: choices[kind][name], 'aria-label': name, onchange: (e) => { choices[kind][name] = e.target.value; } },
      options.map(([value, text]) => h('option', { value }, text)));
    const body = h('div.stack');
    const draw = () => {
      const all = (kind, value) => { for (const name of Object.keys(choices[kind])) choices[kind][name] = value; draw(); };
      const [mine, theirs] = [of(macros, 'different'), of(pictures, 'different')];
      body.replaceChildren(...[
        fresh[0].length > 0 && h('p', null, h('b', null, 'New macros: '), fresh[0].map((m) => m.name).join(', ')),
        fresh[1].length > 0 && h('p', null, h('b', null, 'New pictures: '), String(fresh[1].length)),
        known > 0 && h('p.soft', null, `${known} you have already, just the same.`),
        mine.length > 0 && h('div.stack', null, h('h3', null, 'You have another macro with this name'),
          mine.map((m) => h('div.row', null, h('span.grow', null, m.name),
            pick('macros', m.name, [['both', 'Keep both'], ['mine', 'Keep mine'], ['new', 'Take the one from the file']])))),
        theirs.length > 0 && h('div.stack', null, h('div.row', null, h('h3.grow', null, 'You have another picture with this name'),
          theirs.length > 1 && button('All mine', () => all('pictures', 'mine'), 'quiet'),
          theirs.length > 1 && button('All from the file', () => all('pictures', 'new'), 'quiet')),
        h('p.soft.small', null, 'Yours is on the left. Keep yours if both show the same thing, as it is from your own screen.'),
        h('div.grid.pairs', null, theirs.map((p) => h('div.tile', { style: 'cursor: default' },
          h('div.pair', null, h('div.frame', null, h('img.pixels', { src: source(picture(p.name) ?? { name: p.name, version: 0 }), alt: 'Yours' })),
            h('div.frame', null, h('img.pixels', { src: p.image, alt: 'From the file' }))),
          h('b', null, title(p.name)), h('span.soft.small', null, section(p.name)),
          pick('pictures', p.name, [['mine', 'Keep mine'], ['new', 'Take the one from the file']]))))),
      ].filter(Boolean));
    };
    draw();
    return h('div.stack', null, h('div.row', null, h('h2.grow', null, 'What is in the file'), button('Cancel', () => close(), 'quiet')), body,
      nothing ? h('p', null, 'So there is nothing to add.')
        : h('p.soft.small', null, 'New macros come switched off. Is the file from someone else? See "What it does" first, and use "Try it" with "Ask me before every tap".'),
      h('div.row.foot', { style: 'justify-content: flex-end' }, nothing ? button('OK', () => close(), 'main') : button('Import', async (e) => {
        const answer = await attempt(() => api('import_file', { data, choices }), e.currentTarget);
        if (answer) close(answer);
      }, 'main')));
  }, clash > 0);
}
