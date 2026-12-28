// Labels put macros together on the first page, like folders. A macro has one at most.
import { api, app, attempt, button, dialog, h } from './ui.js';

export const labelOf = (item) => String(item.data?.label ?? '');

/** All labels there are, in the order of the alphabet. */
export const labels = () => [...new Set(app.state.items.map(labelOf).filter(Boolean))].sort((a, b) => a.localeCompare(b));

/** A box to type a label in, with the ones there are to click. change(text) is called with every change. */
export function labelPicker(now, change) {
  const chips = h('div.row.wrap', { style: 'gap: 6px' });
  const input = h('input', { type: 'text', value: now, maxlength: 30, placeholder: 'No label', 'aria-label': 'Label', oninput: () => pick(input.value) });
  const pick = (text) => {
    if (input.value !== text) input.value = text;
    change(text.trim());
    draw();
  };
  const draw = () => {
    const typed = input.value.trim().toLowerCase();
    const all = labels();
    const exact = all.some((label) => label.toLowerCase() === typed);
    chips.replaceChildren(...all.filter((label) => exact || label.toLowerCase().includes(typed)).map((label) => {
      const on = label.toLowerCase() === typed;
      return h(`button.choice.chip${on ? '.on' : ''}`, { type: 'button', 'aria-pressed': String(on), title: on ? 'Click to take it off' : null, onclick: () => pick(on ? '' : label) }, label);
    }));
    chips.hidden = !chips.childElementCount;
  };
  draw();
  return h('div.stack.tight', null, input, chips);
}

/** Asks for the label of one macro, and saves it. */
export function askLabel(item) {
  let label = labelOf(item);
  return dialog((close) => {
    const save = button('Save', async (e) => {
      const done = await attempt(async () => { await api('set_label', { name: item.name, label }); await app.refresh(); return true; }, e.currentTarget);
      if (done) close(true);
    }, 'main');
    const el = h('div.stack', null, h('h2', null, `Label for ${item.name}`),
      h('p.soft', null, 'Macros with the same label are shown together. Type a new one, or click one you have.'),
      labelPicker(label, (text) => { label = text; }),
      h('div.row', { style: 'justify-content: flex-end' }, button('Cancel', () => close()), save));
    el.addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.matches('input')) save.click(); });
    return el;
  });
}
