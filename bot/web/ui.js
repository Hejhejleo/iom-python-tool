// Small helpers that every page uses.

export const app = { state: null, pulse: null, lines: [], go: null, refresh: null };

/** Makes an element. props: attributes, onclick and friends, or DOM properties such as checked. */
export function h(tag, props, ...kids) {
  const [name, ...classes] = tag.split('.');
  const el = document.createElement(name);
  if (classes.length) el.className = classes.join(' ');
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith('on')) el.addEventListener(key.slice(2), value);
    else if (['checked', 'value', 'disabled', 'selected', 'open'].includes(key)) el[key] = value;
    else if (key === 'class') el.className += ` ${value}`;
    else el.setAttribute(key, value === true ? '' : value);
  }
  add(el, kids);
  if (name === 'select' && props?.value !== undefined) el.value = props.value;
  return el;
}

export function add(el, kids) {
  for (const kid of [kids].flat(Infinity)) {
    if (kid !== null && kid !== undefined && kid !== false) el.append(kid);
  }
  return el;
}

export const button = (text, onclick, kind = '', props = {}) =>
  h('button', { type: 'button', class: `btn ${kind}`, onclick, ...props }, text);

/** Asks the bot to do something. Throws an Error with a readable message. */
export async function api(name, body = {}) {
  let answer;
  try {
    answer = await fetch(`/api/${name}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
  } catch {
    throw new Error('The bot is not running any more. Start it again');
  }
  const data = await answer.json();
  if (!answer.ok) throw new Error(data.error);
  return data;
}

/** Runs something for a click. Shows what went wrong, returns undefined then. */
export async function attempt(action, el) {
  if (el) el.disabled = true;
  try {
    return await action();
  } catch (error) {
    toast(error.message, { error: true });
    return undefined;
  } finally {
    if (el) el.disabled = false;
  }
}

export function toast(text, { error = false, action = null, run = null } = {}) {
  const el = h(`div.toast${error ? '.error' : ''}`, null, h('span', null, text));
  if (action) el.append(h('button', { type: 'button', onclick: () => { el.remove(); run(); } }, action));
  document.getElementById('toasts').append(el);
  setTimeout(() => el.remove(), action || error ? 9000 : 3500);
}

/** Opens a dialog. fill(close) returns its content. Resolves with what close() was given. */
export function dialog(fill, wide = false) {
  return new Promise((resolve) => {
    const el = h(`dialog${wide ? '.wide' : ''}`);
    let result;
    const close = (value) => { result = value; el.close(); };
    add(el, fill(close));
    el.addEventListener('close', () => { el.remove(); resolve(result); });
    document.body.append(el);
    el.showModal();
  });
}

export const confirm = (title, text, yes, danger = false) => dialog((close) => h('div.stack', null,
  h('h2', null, title), typeof text === 'string' ? h('p.soft', null, text) : text,
  h('div.row', { style: 'justify-content: flex-end' }, button('Cancel', () => close(false)),
    button(yes, () => close(true), danger ? 'stop' : 'main'))));

// Macros in words

export const list = (value) => (value === undefined || value === null ? [] : [value].flat());
export const picture = (name) => app.state.pictures.find((p) => p.name === name);
export const source = (p) => `/picture/${encodeURIComponent(p.name).replace('%2F', '/')}?v=${p.version}`;
/** The part of the game a picture belongs to, for people: Shop for shop/claim_button. */
export const section = (name) => {
  const text = name.split('/')[0].replaceAll('_', ' ');
  return text === 'never' ? 'Never tap' : text === 'main' ? 'Main screen' : text[0].toUpperCase() + text.slice(1);
};
export const title = (name) => name.split('/').pop().replaceAll('_', ' ');

/** Does a name from a macro, such as event/flake_*, mean this picture? */
export function means(wanted, name) {
  if (!wanted.includes('*')) return wanted === name;
  const pattern = wanted.split('*').map((s) => s.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*');
  return new RegExp(`^${pattern}$`).test(name);
}

export function pic(name, onclick) {
  if (name.startsWith('@')) {
    return h('span.pic', { style: 'padding-left: 8px', title: app.state.checks[name] || '' },
      `built-in check: ${title(name.slice(1))}`);
  }
  const found = app.state.pictures.filter((p) => means(name, p.name));
  if (!found.length) return h('span.pic.missing', null, `${name} is missing`);
  const text = name.includes('*') ? `${title(name).replace(' *', '')}, ${found.length} pictures` : [h('span.soft', null, `${section(name)} ›`), title(name)];
  return h(onclick ? 'button.pic' : 'span.pic', { title: name, onclick, type: onclick && 'button' },
    found.slice(0, 4).map((p) => h('img', { src: source(p), alt: '' })), text);
}

export const either = (value) => list(value).flatMap((name, i) => (i ? [' or ', pic(name)] : [pic(name)]));

export function sentence(step) {
  const say = [];
  if (step.if) say.push('If ', either(step.if), ' is showing: ');
  if (step.unless && !step.swipe) say.push('Unless ', either(step.unless), ' is showing: ');
  if (step.tap) {
    say.push('Tap ', either(step.tap));
    const until = step.repeat > 1 && step.then_see;
    if (until) say.push(' until ', either(step.then_see), ' appears');
    if (step.repeat > 1) say.push(until ? `, at most ${step.repeat} times` : `, up to ${step.repeat} times`);
    if (step.optional) say.push(', if it is there');
    if (step.not_like) say.push(', but not ', either(step.not_like));
    if (step.then_see && !until) say.push('. Then ', either(step.then_see), ' must appear');
    if (step.then_gone) say.push('. Then ', either(step.then_gone), ' must be gone');
  } else if (step.wait_for) {
    say.push('Wait until ', either(step.wait_for), ` shows, at most ${step.timeout ?? 5} seconds`);
    if (step.optional) say.push(', then go on anyway');
  } else if (step.swipe) {
    const [x1, y1, x2, y2] = step.swipe;
    const way = Math.abs(x2 - x1) > Math.abs(y2 - y1) ? (x2 > x1 ? 'left' : 'right') : (y2 > y1 ? 'up' : 'down');
    say.push(`Scroll ${way}`);
    if (step.hold) say.push(`, holding ${step.hold} s,`);
    if (step.unless) say.push(' until ', either(step.unless), ' is showing');
  } else if (step.run) {
    say.push('Run ', h('b', null, step.run));
    if (!app.state.items.some((i) => i.name === step.run)) say.push(h('span.pic.missing', null, 'is missing'));
    if (step.optional) say.push(', if it can start');
  } else say.push(`Pause ${step.wait} seconds`);
  return h('span', null, say);
}

/** How far one swipe goes: from and to which height, up and down, and how long it takes. */
export const FAR = {
  short: { up: [0.45, 0.63], down: [0.68, 0.5], ms: 250 },
  long: { up: [0.4, 0.75], down: [0.75, 0.45], ms: 400 },
  longest: { up: [0.35, 0.85], down: [0.75, 0.25], ms: 600 }, // starts well inside the list, or it would not move
};
/** Which of those a step is closest to, or null if it goes sideways. */
export function howFar({ swipe: [x1, y1, x2, y2] }) {
  const far = Math.abs(y2 - y1);
  return Math.abs(x2 - x1) > far ? null : far < 0.25 ? 'short' : far < 0.42 ? 'long' : 'longest';
}
export function setFar(step, far) {
  const [x, y1, , y2] = step.swipe;
  const [from, to] = FAR[far][y2 > y1 ? 'up' : 'down'];
  Object.assign(step, { swipe: [x, from, x, to], ms: FAR[far].ms });
}

/** The steps that scroll to a picture: up to the top first, then down, so it works from anywhere. */
export function scrollTo(place, goal) {
  // The game scrolls faster the longer the finger stays down at the end, so they hold, and need not go far.
  const { up, down, ms } = FAR.long;
  const same = { if: place, unless: goal, ms, hold: 0.5, wait: 0.7 };
  return [{ swipe: [0.5, up[0], 0.5, up[1]], repeat: 5, ...same }, { swipe: [0.5, down[0], 0.5, down[1]], repeat: 6, ...same }];
}

export function howOften(seconds) {
  if (seconds < 1) return 'all the time';
  if (seconds < 90) return `every ${seconds} seconds`;
  return `every ${Math.round(seconds / 6) / 10} minutes`;
}

/** Everywhere a picture is used, as [{macro, role}]. */
export function uses(name) {
  const roles = { if: 'checks if it is showing', unless: 'checks if it is showing', tap: 'taps it',
    wait_for: 'waits for it', not_like: 'avoids it', then_see: 'must appear', then_gone: 'must go away' };
  const found = [];
  for (const { name: macro, data } of app.state.items) {
    if (!data) continue;
    const note = (value, role) => { if (list(value).some((w) => means(w, name))) found.push({ macro, role }); };
    note(data.when, 'shows it is on the right screen');
    note(data.screen, 'shows that its menu is open');
    note(data.unless, 'shows it is not needed now');
    (data.steps || []).forEach((step, i) => {
      for (const [key, role] of Object.entries(roles)) note(step[key], `step ${i + 1}: ${role}`);
    });
    note(data.collect?.still, 'collects it, stays still');
    note(data.collect?.falling, 'collects it, falls');
    note(data.collect?.flying, 'collects it, flies across');
  }
  return found;
}
