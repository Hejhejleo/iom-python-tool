// All pictures: what they are for, how well they work, and changing them.
import { add, api, app, attempt, button, confirm, dialog, h, picture, section, source, title, toast, uses } from './ui.js';
import { keep, sectionPicker, tidy } from './choose.js';
import { addFiles, borrowed, findSizes, sameSize, unready } from './files.js';
import { Phone } from './phone.js';

let look = null; // the last answer to "what is on the screen now": {id, found}

const usable = (p) => p.name.startsWith('never/') || uses(p.name).length > 0;

function about(p) {
  if (p.error) return h('span.small.error', null, 'Cannot be used');
  if (unready(p)) return h('span.small.error', null, 'Not ready yet');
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
  const box = p.info.kind === 'box';
  return dialog((close) => {
    const used = uses(name);
    const [group] = name.split('/');
    let part = group;
    const changes = {}; // settings that are not saved yet
    const wanted = () => `${part}/${tidy(rename.value)}`;
    const dirty = () => wanted() !== name || Object.keys(changes).length > 0;
    const check = () => { save.disabled = !dirty(); };
    const set = (values) => { Object.assign(changes, values); check(); };
    /** Saves everything at once. Gives the name it has now, or nothing if that did not work. */
    const store = (el) => attempt(async () => {
      const now = wanted();
      if (!tidy(rename.value)) throw new Error('Give it a name first');
      if (now !== name) await api('rename_picture', { name, new: now }); // first, as this can be refused
      if (Object.keys(changes).length) await api('set_picture', { name: now, values: changes });
      await app.refresh();
      return now;
    }, el);
    const save = button('Save', async (e) => {
      if (await store(e.currentTarget)) { close(); toast('Saved'); }
    }, 'main', { disabled: true });
    const rename = h('input', { type: 'text', value: title(name), 'aria-label': 'Name', oninput: () => check(),
      onkeydown: (e) => { if (e.key === 'Enter' && dirty()) save.click(); } });
    const strict = h('span.soft.small', null, `${Math.round((p.info.threshold ?? 0.9) * 100)}%`);
    const [right, down] = p.info.offset || [0, 0];
    const beside = [right, down].map((value, i) => h('input', { type: 'number', value, 'aria-label': i ? 'Pixels down' : 'Pixels to the right',
      oninput: () => {
        const values = beside.map((b) => Math.round(+b.value) || 0);
        set({ offset: values.some(Boolean) ? values : null });
      } }));
    const field = (label, control, help) => h('div.field', null, h('span', null, label), control, help && h('span.soft.small', null, help));
    return h('div.stack', null,
      h('div.row', null, h('h2.grow', null, `${section(name)} › ${title(name)}`), button('Cancel', () => close(), 'quiet')),
      h('div.frame.big', null, h('img', { src: source(p), alt: '' })),
      box && h('p.soft', null, 'Any box like this counts, whatever is written in it. The bot taps an empty spot in it.'),
      p.error && h('p.error', null, p.error),
      h('div', null, h('h3', null, 'What it is for'),
        never ? h('p', null, 'The bot never taps this or right next to it, in anything it does.')
          : used.length ? used.map((u) => h('p.row', { style: 'gap: 6px' },
            h('button.pic', { type: 'button', style: 'padding-left: 8px', onclick: () => { close(); app.go('editor', { name: u.macro }); } }, u.macro), u.role))
            : h('p.soft', null, 'Nothing uses it, so it can go.')),
      !never && field('Which screen', sectionPicker(group, (value) => { part = value; check(); })),
      field('Name', rename, 'Macros that use it follow along.'),
      field('How alike it must be', h('div.row', null, h('input.grow', { type: 'range', min: 60, max: 99, value: Math.round((p.info.threshold ?? 0.9) * 100),
        'aria-label': 'How alike it must be',
        oninput: (e) => { strict.textContent = `${e.target.value}%`; set({ threshold: e.target.value / 100 }); } }), strict),
      'Lower finds it more easily, but may mistake other things for it. Things to collect have their own setting.'),
      !never && !box && field('Tap beside it', h('div.row', null, beside[0], 'right', beside[1], 'down'), 'For a label under a button, for example. 0 and 0 taps the middle.'),
      h('label.check', null, h('input', { type: 'checkbox', checked: p.info.colour === false, onchange: (e) => set({ colour: e.target.checked ? false : null }) }), 'Any colour will do'),
      p.info.area && h('label.check', null, h('input', { type: 'checkbox', onchange: (e) => set({ area: e.target.checked ? null : p.info.area }) }), 'It can be anywhere on the screen, not only near where it was picked'),
      never && h('label.check', null, h('input', { type: 'checkbox', checked: p.info.blocks === 'screen',
        onchange: (e) => set({ blocks: e.target.checked ? 'screen' : null }) }), 'Tap nothing at all while this is showing'),
      unready(p) && h('p.error', null, 'This came from a file. The bot does not know yet how big it is in your game, so it does not see it. Close this, open the screen in the game where it shows, and press Find their size. Is it rare? Then take the size from something you have already.'),
      borrowed(p) && h('p.soft', null, 'This came from a file, and its size from another picture. Once you see it in the game, replace it with the real one.'),
      !p.info.screen && !unready(p) && h('p.small.soft', null, 'This is an old picture that does not know its screen size. Replace it if it is not found on your device.'),
      (unready(p) || borrowed(p)) && h('div.row', null, button('Same size as...', async (e) => {
        const now = dirty() ? await store(e.currentTarget) : name;
        if (!now) return;
        close();
        if (await sameSize(now)) toast(`${title(now)} is ready to use`);
      }, unready(p) ? 'main' : '')),
      h('div.row.foot', null, button('Replace the picture', async (e) => {
        const now = dirty() ? await store(e.currentTarget) : name;
        if (!now) return;
        close();
        if (await capture(`Click the new ${title(now)}`, { group: now.split('/')[0], base: title(now), replace: now, many: !used.some((u) => u.role.includes('taps')), anywhere: !('area' in changes ? changes.area : p.info.area) })) toast('Replaced');
      }), button('Delete', async () => {
        if (used.length && !(await confirm(`Delete ${title(name)}?`,
          `${[...new Set(used.map((u) => u.macro))].join(', ')} still uses it and may stop working without it.`, 'Delete anyway', true))) return;
        if (never && !(await confirm('Delete this protection?', 'The bot may tap this from now on.', 'Delete', true))) return;
        const answer = await attempt(() => api('delete_picture', { name }));
        if (!answer) return;
        close();
        await app.refresh();
        toast('Picture deleted', { action: 'Undo', run: async () => { await attempt(() => api('undo', { key: answer.undo })); await app.refresh(); } });
      }, 'danger'), h('span.grow'), save));
  });
}

let dragged = null; // what is being dragged: {picture} or {section}
let waiting = null; // draws the page again after it

const forget = () => {
  dragged = null;
  document.querySelectorAll('.drop, .drop-before, .drop-after').forEach((el) => el.classList.remove('drop', 'drop-before', 'drop-after'));
  const draw = waiting;
  waiting = null;
  draw?.();
};

/** Makes el something to drag. */
function drags(el, what) {
  el.draggable = true;
  el.addEventListener('dragstart', (e) => {
    e.stopPropagation();
    dragged = what;
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', what.picture ?? what.section);
  });
  el.addEventListener('dragend', forget);
  return el;
}

/** Lets things be dropped on el. mark(event) gives the class that shows where, or nothing if it cannot go there. */
function takes(el, mark, drop) {
  const marks = ['drop', 'drop-before', 'drop-after'];
  el.addEventListener('dragover', (e) => {
    const where = dragged && mark(e);
    if (!where) return;
    e.preventDefault();
    e.stopPropagation();
    document.querySelectorAll(marks.map((m) => `.${m}`).join()).forEach((other) => other.classList.remove(...marks));
    el.classList.add(where);
  });
  el.addEventListener('dragleave', (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove(...marks); });
  el.addEventListener('drop', (e) => {
    const where = dragged && mark(e);
    if (!where) return;
    e.preventDefault();
    e.stopPropagation();
    const what = dragged;
    forget();
    attempt(async () => { await drop(what, where); await app.refresh(); });
  });
  return el;
}

export function pictures(page, options) {
  let text = '';
  let only = 'all';
  const groups = h('div');
  const unfinished = h('div');

  const draw = () => {
    if (dragged) { waiting = draw; return; } // a new page would end the drag
    const count = app.state.pictures.filter(unready).length;
    if (Number(unfinished.dataset.count ?? 0) !== count) { // keeps the button while it is busy
      unfinished.dataset.count = count;
      unfinished.replaceChildren(...(count ? [h('div.card.row.wrap', null, h('div.grow', { style: 'min-width: 280px' },
        h('h3', null, `${count} ${count === 1 ? 'picture is' : 'pictures are'} not ready yet`),
        h('p.soft.small', null, 'The bot must find out how big they are in your game. Open the screen in the game where they show, then press this. Do it again on other screens for the rest. Is one too rare to wait for? Click it below, then Same size as.')),
      button('Find their size', (e) => findSizes(e.currentTarget), 'main'))] : []));
    }
    const shown = app.state.pictures.filter((p) => p.name.replaceAll('_', ' ').includes(text)
      && (only === 'all' || (only === 'unused' && !usable(p))
        || (only === 'seen' && look?.found.some((f) => f.name === p.name && f.boxes.length))));
    const names = [...new Set(shown.map((p) => p.name.split('/')[0]))];
    const searching = Boolean(text) || only !== 'all'; // then a closed section would hide what was found
    const folded = (group) => !searching && app.state.closed.includes(group);
    groups.replaceChildren(...(names.length ? names.map((group, i) => part(group, names[i + 1],
      shown.filter((p) => p.name.startsWith(`${group}/`)), folded(group)))
      : [h('div.card.empty', null, 'No pictures here.')]));
    const closing = names.some((group) => !folded(group));
    foldAll.textContent = closing ? 'Close all' : 'Open all';
    foldAll.hidden = searching || names.length < 2;
    foldAll.onclick = () => fold(names, closing);
  };
  const foldAll = button('Close all', null, 'quiet');
  const fold = (names, closed) => attempt(async () => { await api('fold_sections', { names, closed }); await app.refresh(); });

  /** One section, with its pictures. next: the section after it. */
  function part(group, next, mine, closed) {
    const never = group === 'never';
    // Never-tap pictures and normal ones cannot turn into each other.
    const fits = () => dragged.picture && dragged.picture.startsWith('never/') === never;
    const half = (e, el, down) => {
      const { left, top, width, height } = el.getBoundingClientRect();
      return (down ? e.clientY > top + height / 2 : e.clientX > left + width / 2) ? 'drop-after' : 'drop-before';
    };
    const tile = (p, i) => {
      const el = drags(h('button.tile', { type: 'button', onclick: () => details(p.name) },
        h('div.frame', null, h('img', { src: source(p), alt: '', loading: 'lazy', draggable: 'false' })), h('b', null, title(p.name)), about(p)), { picture: p.name });
      return takes(el, (e) => fits() && dragged.picture !== p.name && half(e, el, false), ({ picture: name }, where) => {
        const before = where === 'drop-before' ? p : mine.slice(i + 1).find((other) => other.name !== name);
        return api('move_picture', { name, section: group, before: before ? before.name.split('/')[1] : null });
      });
    };
    const head = h('button.fold', { type: 'button', 'aria-expanded': String(!closed), title: closed ? 'Open' : 'Close', onclick: () => fold([group], !closed) },
      h('span.arrow', { 'aria-hidden': 'true' }, closed ? '▸' : '▾'), h('h2', null, section(group)), h('span.soft.small', null, String(mine.length)));
    if (!never) drags(head, { section: group });
    const el = h('section.part.stack', null, h('div', null, head,
      never && !closed && h('p.soft.small', null, 'The bot does not tap these or right next to them. Good for prices and "buy" buttons.')),
    !closed && h('div.grid', null, mine.map(tile)));
    return takes(el, (e) => (dragged.section ? !never && dragged.section !== group && half(e, el, true) : fits() && 'drop'),
      (what, where) => (what.section
        ? api('move_section', { name: what.section, before: where === 'drop-before' ? group : next === what.section ? null : next ?? null })
        : api('move_picture', { name: what.picture, section: group })));
  }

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
    lookButton, button('+ Add icons', () => app.go('icons'), 'main'), button('+ From files', addFiles, '', { title: 'Icons you have as an image, for example from the wiki' }), button('+ Never tap this', async () => {
      if (await capture('Click something it must never tap', { group: 'never', base: 'no_go', many: true, anywhere: true })) toast('It will never tap that');
    })),
    h('div.row.wrap', null, filter, foldAll, h('span.soft.small.grow', null, 'Drag pictures and sections to put them in order.'), h('input', { type: 'search', placeholder: 'Search pictures', 'aria-label': 'Search pictures',
      oninput: (e) => { text = e.target.value.toLowerCase().replaceAll('_', ' '); draw(); } })),
    unfinished, groups));
  if (options.look) lookButton.click();
  return { changed: draw, pulse: (old) => watching.forEach((phone) => phone.pulse(old)) };
}
