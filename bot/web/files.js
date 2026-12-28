// Pictures from image files, such as from a wiki, instead of from a screenshot.
import { api, app, attempt, button, dialog, h, picture, section, source, title, toast } from './ui.js';
import { freeName, lastSection, library, sectionPicker, valid } from './choose.js';
import { piece } from './phone.js';

export const unready = (p) => p.info.size === 'unknown';
export const borrowed = (p) => p.info.size === 'borrowed';

/** For things too rare to wait for: takes the size from a picture there is. Resolves with true if it did. */
export async function sameSize(name) {
  const like = await library({ ask: 'What is about as big in the game?', first: name.split('/')[0], only: (p) => p.name !== name && p.info.screen && !p.info.size });
  if (!like) return false;
  const guess = await attempt(() => api('guess_size', { name, like }));
  if (!guess) return false;
  const [mine, other] = [picture(name), picture(like)];
  return dialog((close) => {
    let factor = guess.factor;
    const zoom = Math.min(3, 170 / Math.max(...other.size, ...mine.size.map((n) => n * factor)));
    const image = (p, scale) => h('img', { src: source(p), alt: title(p.name), style: `width: ${p.size[0] * scale}px` });
    const own = image(mine, zoom * factor);
    const label = h('span.soft.small', null, 'As big as it');
    return h('div.stack', null, h('div.row', null, h('h2.grow', null, 'Is this the right size?'), button('Cancel', () => close(false), 'quiet')),
      h('p.soft', null, 'This is how big they would be next to each other in the game. Move the slider if that is not right.'),
      h('div.pair.true-size', null, h('div.frame', null, own), h('div.frame', null, image(other, zoom)),
        h('b', null, title(name)), h('b', null, title(like))),
      h('div.row', null, h('input.grow', { type: 'range', min: 60, max: 160, value: 100, 'aria-label': 'Size', oninput: (e) => {
        factor = guess.factor * e.target.value / 100;
        own.style.width = `${mine.size[0] * zoom * factor}px`;
        label.textContent = e.target.value === '100' ? 'As big as it' : `${e.target.value}% of it`;
      } }), label),
      h('p.soft.small', null, 'This is less sure than a picture from your own game, so it may miss it. Once you see it in the game, use "Replace the picture".'),
      h('div.row.foot', { style: 'justify-content: flex-end' }, button('Use this size', async (e) => {
        if (await attempt(async () => { await api('use_size', { name, like, factor }); await app.refresh(); return true; }, e.currentTarget)) close(true);
      }, 'main')));
  });
}

/** What it is, from the name of its file: Bomb's_Bag.png is Bombs_Bag. */
const nameOf = (file) => file.replace(/\.\w+$/, '').replace(/^\d+px-/, '').replace(/['’]/g, '')
  .replace(/[^\p{L}\p{N}_-]+/gu, '_').replace(/^_+|_+$/g, '') || 'picture';

/** Any image the browser can show, as a png. */
async function read(file) {
  const url = await new Promise((done, fail) => {
    const reader = new FileReader();
    reader.onload = () => done(reader.result);
    reader.onerror = fail;
    reader.readAsDataURL(file);
  });
  const img = new Image();
  img.src = url;
  await img.decode();
  const { naturalWidth: width, naturalHeight: height } = img;
  if (Math.max(width, height) > 600) throw new Error('is too big for an icon');
  const view = h('canvas', { width, height });
  view.getContext('2d').drawImage(img, 0, 0);
  return view.toDataURL('image/png');
}

/** Asks for files and saves them as pictures. Resolves with how many. */
export function addFiles() {
  return dialog((close) => {
    let group = lastSection();
    const items = []; // {name, data}
    const grid = h('div.grid');
    const take = async (files) => {
      const wrong = [];
      for (const file of files) {
        try {
          const data = await read(file);
          items.push({ name: nameOf(file.name).replaceAll('_', ' '), data });
        } catch (error) {
          wrong.push(`${file.name} ${error.message?.startsWith('is ') ? error.message : 'is not a picture'}`);
        }
      }
      if (wrong.length) toast(wrong.slice(0, 3).join('. ') + (wrong.length > 3 ? `, and ${wrong.length - 3} more` : ''), { error: true });
      draw();
    };
    const input = h('input', { type: 'file', accept: 'image/*', multiple: true, hidden: true,
      onchange: () => { take([...input.files]); input.value = ''; } });
    const zone = h('button.choice.drop-zone', { type: 'button', onclick: () => input.click() },
      h('h3', null, 'Choose files'), h('p.soft.small', null, 'Or drop them here, or copy a picture and press Ctrl+V.'));
    const save = button('Add', async (e) => {
      const el = e.currentTarget;
      const bad = items.find((item) => !valid(item.name.trim().replace(/\s+/g, '_')));
      if (bad) { toast(`Use only letters and numbers in the name, not "${bad.name}"`, { error: true }); return; }
      let count = 0;
      await attempt(async () => {
        while (items.length) {
          const name = freeName(group, items[0].name.trim().replace(/\s+/g, '_'));
          try { await api('add_file', { name, data: items[0].data }); } catch (error) { throw new Error(`${items[0].name}: ${error.message}`); }
          items.shift();
          count += 1;
          await app.refresh(); // so the next one gets a free name
        }
      }, el);
      if (items.length) draw(); // one was refused, the user can take it out
      else close(count);
    }, 'main');
    const draw = () => {
      grid.replaceChildren(...items.map((item, i) => h('div.tile', null,
        h('div.frame', null, h('img.pixels', { src: item.data, alt: '' })),
        h('div.row', { style: 'gap: 6px' }, h('input.grow', { type: 'text', value: item.name, 'aria-label': 'Name', style: 'min-width: 0', oninput: (e) => { item.name = e.target.value; } }),
          button('×', () => { items.splice(i, 1); draw(); }, 'quiet icon', { 'aria-label': `Leave out ${item.name}` })))));
      save.textContent = items.length ? `Add ${items.length}` : 'Add';
      save.disabled = !items.length;
    };
    draw();
    const el = h('div.stack', null, h('div.row', null, h('h2.grow', null, 'Pictures from files'), button('Cancel', () => close(), 'quiet')),
      h('p.soft', null, 'For icons you have as an image, for example saved from the game\'s wiki. Best is only the thing itself, with nothing behind it.'),
      zone, input, h('div.stack.tight', null, h('span', null, 'Which screen are they on?'), sectionPicker(group, (value) => { group = value; })),
      grid, h('div.row.foot', { style: 'justify-content: flex-end' }, save));
    el.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('on'); });
    el.addEventListener('dragleave', () => zone.classList.remove('on'));
    el.addEventListener('drop', (e) => {
      e.preventDefault();
      zone.classList.remove('on');
      const files = [...e.dataTransfer.files];
      if (files.length) take(files);
      else toast('That is only a link. Save the picture first, or copy it and press Ctrl+V here', { error: true });
    });
    const paste = (e) => {
      if (!el.isConnected) { document.removeEventListener('paste', paste); return; }
      const files = [...e.clipboardData.files];
      if (files.length) { e.preventDefault(); take(files); }
    };
    document.addEventListener('paste', paste);
    return el;
  }, true);
}

/** Looks for the ones that are not ready on the screen now, and asks if it is right. */
export async function findSizes(el) {
  const usual = el.textContent;
  el.textContent = 'Looking, this can take a minute...';
  const answer = await attempt(() => api('find_sizes'), el);
  el.textContent = usual;
  if (!answer) return;
  for (let i = 0; i < 50 && app.pulse.shots.id !== answer.id; i += 1) await new Promise((done) => { setTimeout(done, 100); });
  const more = answer.left ? ` There was no time for ${answer.left} more, so press it again after this.` : '';
  if (!answer.found.length) {
    toast(`${answer.game ? 'None of them is on the screen now. Open the screen in the game where they show' : 'The game is not in front'}.${more}`, { error: !answer.game });
    return;
  }
  const saved = await dialog((close) => {
    const wanted = new Set(answer.found.filter((f) => f.sure));
    const save = button('', async (e) => {
      const done = await attempt(async () => {
        for (const f of wanted) await api('save_picture', { name: f.name, shot: 0, box: f.box, anywhere: true, replace: true, mask: f.mask });
        await app.refresh();
        return true;
      }, e.currentTarget);
      if (done) close(wanted.size);
    }, 'main');
    const count = () => { save.textContent = wanted.size ? `Yes, use ${wanted.size}` : 'Use'; save.disabled = !wanted.size; };
    count();
    return h('div.stack', null, h('div.row', null, h('h2.grow', null, 'Is this right?'), button('Cancel', () => close(), 'quiet')),
      h('p.soft', null, `On the left is your file, on the right what the bot found in the game. Tick only what is the same thing. From then on the bot uses the one from the game.${more}`),
      h('div.grid.pairs', null, answer.found.map((f) => {
        const el = h(`label.tile.pickable${f.sure ? '.on' : ''}`, null,
          h('div.pair', null, h('div.frame', null, h('img.pixels', { src: `/picture/${f.name}?size`, alt: 'Your file' })),
            h('div.frame', null, piece(0, f.box, answer.id, f.mask))),
          h('div.row', { style: 'gap: 6px' }, h('input', { type: 'checkbox', checked: f.sure, onchange: (e) => {
            if (e.target.checked) wanted.add(f); else wanted.delete(f);
            el.classList.toggle('on', e.target.checked);
            count();
          } }), h('b.grow', null, title(f.name)), h('span.soft.small', null, section(f.name))),
          h(`span.small${f.sure ? '.soft' : '.error'}`, null, `${Math.round(f.score * 100)}% alike${f.sure ? '' : ', look closely'}`));
        return el;
      })), h('div.row.foot', { style: 'justify-content: flex-end' }, save));
  }, true);
  if (saved) toast(`${saved} ${saved === 1 ? 'picture is' : 'pictures are'} ready to use`);
}
