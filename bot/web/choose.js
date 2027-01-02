// Getting a picture: point at it on a screenshot, or take one you have.
import { api, app, attempt, button, dialog, h, picture, section, source, title, toast } from './ui.js';
import { piece } from './phone.js';

/** Parts of the game that everybody has. Pictures are kept per part. */
export const SCREENS = [['main', 'Main screen'], ['shop', 'Shop'], ['event', 'Event']];
export const tidy = (text) => text.trim().replace(/\s+/g, '_');
export const valid = (name) => /^[\p{L}\p{N}_-]+$/u.test(name);

let last = 'main'; // the part that was used last
export const lastSection = () => last;

/** All parts of the game, in the order the user gave them on the Pictures page. */
export const sections = () => [...new Set([...app.state.pictures.map((p) => p.name.split('/')[0]),
  ...SCREENS.map(([name]) => name)])].filter((name) => name !== 'never');

/** Buttons for the parts of the game, and a field for another one. */
export function sectionPicker(now, change) {
  const el = h('div.row.wrap', { style: 'gap: 6px' });
  const set = (value) => { last = value; change(value); draw(value); };
  const draw = (value) => {
    const names = sections();
    el.replaceChildren(...names.map((name) => h('button.choice.chip', { type: 'button', 'aria-pressed': String(name === value),
      onclick: () => set(name) }, section(name))),
    h('input.grow', { type: 'text', placeholder: 'or another, such as fishing', value: names.includes(value) ? '' : value, 'aria-label': 'Another screen',
      onchange: (e) => {
        const wanted = tidy(e.target.value);
        if (!wanted) return;
        if (valid(wanted) && wanted !== 'never') set(wanted);
        else toast('Use only letters and numbers for the screen', { error: true });
      } }));
  };
  draw(now);
  return el;
}

export function freeName(group, base) {
  const taken = new Set(app.state.pictures.map((p) => p.name));
  let name = `${group}/${base}`;
  for (let n = 2; taken.has(name); n += 1) name = `${group}/${base}_${n}`;
  return name;
}

const IDEAS = {
  button: ['open button', 'close button', 'claim button', 'back button', 'ok button'],
  title: ['title', 'menu name', 'tab'],
  label: ['title', 'claim button', 'claimed', 'ok button', 'popup'],
  ore: ['ore', 'gold ore', 'bauble', 'present'],
  popup: ['popup', 'found card', 'level up', 'reward'],
  falling: ['snowflake', 'gold snowflake'],
  flying: ['star', 'gold star'],
};

/** Shows a drawn piece with advice, and saves it. Resolves with its name, or undefined. */
export function keep(shot, box, { group, base, many = false, anywhere = false, replace = null, like = picture(replace)?.info.kind ?? null }, mask = null) {
  return dialog((close) => {
    const never = group === 'never';
    let part = group;
    let own = false; // the user typed a name
    const suggested = (text) => title(freeName(part, tidy(text)));
    const advice = h('p.small.soft', null, 'Checking how well this works...');
    const twin = h('div');
    const name = h('input', { type: 'text', value: suggested(base), autofocus: true, 'aria-label': 'Name', style: 'width: 100%',
      onfocus: (e) => e.target.select(), oninput: () => { own = true; } });
    const everywhere = h('input', { type: 'checkbox', checked: anywhere, onchange: () => check() });
    let kind = like; // 'box' if only the box counts, not what is in it
    let asked = 0;
    const which = h('div.segments', { role: 'group', 'aria-label': 'What must look the same' });
    const about = h('p.small.soft');
    const choose = (value) => {
      kind = value;
      which.replaceChildren(...[[null, 'This exact picture'], ['box', 'Any box like this']].map(([k, text]) => h('button', { type: 'button',
        'aria-pressed': String(k === kind), onclick: () => { choose(k); check(); } }, text)));
      about.textContent = kind ? 'For popups and notes. What is written in it, and its colours, may change. The bot taps an empty spot in it, never a button.'
        : 'Best is a piece that never changes: no numbers, timers or moving background.';
    };
    const check = async () => {
      const mine = asked += 1;
      try {
        const { places, seen, looked, same } = await api('inspect', { shot, box, anywhere: everywhere.checked, mask, kind });
        if (mine !== asked) return; // something else was chosen by now
        const crowded = places.length > 1 && !many;
        advice.className = crowded ? 'small error' : 'small soft';
        advice.textContent = [
          crowded ? `${places.length} places on this screen look like it, so the bot would not tap. ${kind ? 'Use a picture of something in it instead.' : 'Pick something more special, or make the box bigger.'}`
            : places.length > 1 ? `Found ${places.length} of these on this screen.` : 'Only one on this screen, good.',
          looked > 1 ? `Seen in ${seen} of ${looked} pictures checked.` : '',
          kind && looked > 1 && seen === looked ? 'Is that also when the popup is not there? Then the bot would tap it all the time.' : '',
        ].join(' ');
        const have = !replace && !never && same && picture(same);
        twin.replaceChildren(...(have ? [h('div.banner', null, h('img', { src: source(have), alt: '', style: 'max-height: 40px; max-width: 90px' }),
          h('span.grow', null, `You have this already: ${section(same)} › ${title(same)}`), button('Use that one', () => close(same), 'main'))] : []));
        save.disabled = false;
      } catch (error) {
        if (mine !== asked) return;
        twin.replaceChildren();
        advice.className = 'small error';
        advice.textContent = error.message;
        save.disabled = true;
      }
    };
    const save = button(replace ? 'Replace' : 'Save picture', async (e) => {
      const full = replace || `${part}/${tidy(name.value)}`;
      const saved = await attempt(async () => {
        if (!replace && !tidy(name.value)) throw new Error('Give it a name first');
        await api('save_picture', { name: full, shot, box, anywhere: everywhere.checked, replace: Boolean(replace), mask, kind });
        await app.refresh();
        return true;
      }, e.currentTarget);
      if (saved) close(full);
    }, 'main');
    name.addEventListener('keydown', (e) => { if (e.key === 'Enter') save.click(); });
    choose(never ? null : kind);
    check();
    return h('div.stack', null, h('h2', null, replace ? `Replace ${title(replace)}` : 'Save this picture'),
      h('div.frame.big', null, piece(shot, box, undefined, mask)),
      !never && h('div.stack.tight', null, h('span', null, 'What must look the same?'), which), about, advice, twin,
      !replace && !never && h('div.stack.tight', null, h('span', null, 'Which screen is it on?'),
        sectionPicker(part, (value) => { part = value; if (!own) name.value = suggested(base); })),
      !replace && h('label.stack.tight', null, h('span', null, 'What is it?'), name),
      !replace && IDEAS[base] && h('div.row.wrap', { style: 'gap: 6px' }, IDEAS[base].map((text) => h('button.choice.chip.idea', { type: 'button',
        onclick: () => { own = true; name.value = suggested(text); name.focus(); } }, text))),
      !never && h('label.check', null, everywhere, 'It can be anywhere on the screen'),
      h('div.row', { style: 'justify-content: flex-end' }, button('Change the box', () => close()), save));
  });
}

export const usable = () => app.state.pictures.filter((p) => !p.name.startsWith('never/') && !p.error);

/**
 * Lets the user take a picture that exists already, per part of the game. first: the part on top.
 * With fresh there is also a button to make a new one, then it resolves with true.
 */
export function library({ ask = 'Pictures you have', first = null, fresh = false, only = () => true } = {}) {
  return dialog((close) => {
    const groups = h('div.stack');
    const draw = (text) => {
      const shown = usable().filter((p) => only(p) && `${section(p.name)} ${p.name}`.toLowerCase().replaceAll('_', ' ').includes(text.toLowerCase().replaceAll('_', ' ')));
      const names = [...new Set(shown.map((p) => p.name.split('/')[0]))].sort((a, b) => (b === first) - (a === first));
      groups.replaceChildren(...(names.length ? names.map((group) => h('section.stack.tight', null, h('h3', null, section(group)),
        h('div.grid', null, shown.filter((p) => p.name.startsWith(`${group}/`)).map((p) => h('button.tile', { type: 'button', onclick: () => close(p.name) },
          h('div.frame', null, h('img', { src: source(p), alt: '' })), h('b', null, title(p.name)), p.info.size === 'unknown' && h('span.small.error', null, 'Not ready yet'))))))
        : [h('p.soft', null, 'No pictures like that.')]));
    };
    draw('');
    return h('div.stack', null, h('div.row', null, h('h2.grow', null, ask), button('Cancel', () => close())),
      fresh && h('button.choice', { type: 'button', onclick: () => close(true) }, h('h3', null, 'New picture'),
        h('p.soft.small', null, 'Click it on the screenshot on the right.')),
      h('div.row', null, h('h2.grow', null, fresh ? 'Or one you have' : ''),
        h('input', { type: 'search', placeholder: 'Search', 'aria-label': 'Search pictures', oninput: (e) => draw(e.target.value) })),
      groups);
  }, true);
}

/** Asks for a picture: one there is, or a new one from the screenshot. done(name) is called with it. */
export async function choose(phone, text, options, done) {
  const { group } = options();
  if (usable().length) {
    const name = await library({ ask: text, first: group, fresh: true });
    if (!name) return;
    if (name !== true) { phone.endPick(); done(name); return; }
  }
  phone.pick(text, async (shot, box, mask) => {
    const name = await keep(shot, box, options(), mask);
    if (!name) return;
    phone.endPick();
    done(name);
  }, usable().length ? [button('Use one I have', async () => {
    const name = await library({ ask: text, first: group });
    if (!name) return;
    phone.endPick();
    done(name);
  })] : [], { cut: options().base === 'flying' });
  if (!phone.count) toast('Press Record on the right first, or use a picture you have');
}
