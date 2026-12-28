// Getting a picture: point at it on a screenshot, or take one you have.
import { api, app, attempt, button, dialog, h, source, title, toast } from './ui.js';
import { piece } from './phone.js';

export function freeName(group, base) {
  const taken = new Set(app.state.pictures.map((p) => p.name));
  let name = `${group}/${base}`;
  for (let n = 2; taken.has(name); n += 1) name = `${group}/${base}_${n}`;
  return name;
}

/** Shows a drawn piece with advice, and saves it. Resolves with its name, or undefined. */
export function keep(shot, box, { group, base, many = false, anywhere = false, replace = null }) {
  return dialog((close) => {
    const advice = h('p.small.soft', null, 'Checking how well this works...');
    const name = h('input', { type: 'text', value: freeName(group, base).split('/')[1], style: 'width: 100%' });
    const everywhere = h('input', { type: 'checkbox', checked: anywhere, onchange: () => check() });
    const check = async () => {
      try {
        const { places, seen, looked } = await api('inspect', { shot, box, anywhere: everywhere.checked });
        const crowded = places.length > 1 && !many;
        advice.className = crowded ? 'small error' : 'small soft';
        advice.textContent = [
          crowded ? `${places.length} places on this screen look like it, so the bot would not tap. Pick something more special, or make the box bigger.`
            : places.length > 1 ? `Found ${places.length} of these on this screen.` : 'Only one on this screen, good.',
          looked > 1 ? `Seen in ${seen} of ${looked} pictures checked.` : '',
        ].join(' ');
        save.disabled = false;
      } catch (error) {
        advice.className = 'small error';
        advice.textContent = error.message;
        save.disabled = true;
      }
    };
    const save = button(replace ? 'Replace' : 'Use this', async (e) => {
      const full = replace || `${group}/${name.value.trim().replace(/\s+/g, '_')}`;
      const saved = await attempt(async () => {
        await api('save_picture', { name: full, shot, box, anywhere: everywhere.checked, replace: Boolean(replace) });
        await app.refresh();
        return true;
      }, e.currentTarget);
      if (saved) close(full);
    }, 'main');
    check();
    return h('div.stack', null, h('h2', null, replace ? `Replace ${title(replace)}` : 'Use this piece?'),
      h('div.frame.big', null, piece(shot, box)), advice,
      !replace && h('label.stack.tight', null, h('span', null, 'Name'), name),
      group !== 'never' && h('label.check', null, everywhere, 'It can be anywhere on the screen'),
      h('p.small.soft', null, 'Best is a piece that never changes: no numbers, timers or moving background.'),
      h('div.row', { style: 'justify-content: flex-end' }, button('Change the box', () => close()), save));
  });
}

/** Lets the user take a picture that exists already. */
export function library() {
  return dialog((close) => {
    const grid = h('div.grid');
    const draw = (text) => grid.replaceChildren(...app.state.pictures
      .filter((p) => !p.name.startsWith('never/') && !p.error && p.name.replaceAll('_', ' ').includes(text.toLowerCase().replaceAll('_', ' ')))
      .map((p) => h('button.tile', { type: 'button', onclick: () => close(p.name) },
        h('div.frame', null, h('img', { src: source(p), alt: '' })), h('b', null, title(p.name)),
        h('span.small.soft', null, p.name.split('/')[0]))));
    draw('');
    return h('div.stack', null, h('div.row', null, h('h2.grow', null, 'Pictures you have'),
      h('input', { type: 'search', placeholder: 'Search', oninput: (e) => draw(e.target.value) }),
      button('Cancel', () => close())), grid);
  }, true);
}

/** Asks for a picture on the phone's screen. done(name) is called when there is one. */
export function choose(phone, text, options, done) {
  phone.pick(text, async (shot, box) => {
    const name = await keep(shot, box, options());
    if (!name) return;
    phone.endPick();
    done(name);
  }, [button('Use one I have', async () => {
    const name = await library();
    if (!name) return;
    phone.endPick();
    done(name);
  })]);
  if (!phone.count) toast('Record first, or use a picture you have');
}
