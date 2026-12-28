// Try it: runs a macro one time, and shows every step with its screenshot.
import { add, api, app, attempt, button, h, sentence } from './ui.js';
import { Phone } from './phone.js';

const ENDS = {
  done: ['good', 'It worked', 'It went through all its steps.'],
  ended: ['', 'It ended early', 'There was nothing to tap. That is normal when there is nothing to do right now.'],
  failed: ['bad', 'It stopped', 'See the red line for what went wrong.'],
  stopped: ['', 'You stopped it', ''],
};
let careful = false; // remembered while the window is open

export function trialPage(page, { name }) {
  const item = app.state.items.find((i) => i.name === name);
  const steps = item?.data?.steps ?? [];
  const collects = Boolean(item?.data?.collect);
  let look = {};       // what the bot told last
  let chosen = null;   // the event to show, or null to follow along
  let from = app.lines.at(-1)?.id ?? 0;
  let mine = false;    // the try that is running or shown was started here
  let open = false;    // the log
  const events = () => (mine && look.events) || [];
  const running = () => mine && ['running', 'asking'].includes(look.state);
  const phone = new Phone({
    plain: true,
    empty: ['Nothing tried yet', 'Open the screen in the game where it should start, and press Run once.'],
    marks: (index) => {
      const here = events().filter((e) => e.shot === index);
      return (here.includes(chosen) ? chosen : here.findLast((e) => e.point || e.arrow || e.bad) ?? here.at(-1)) ?? {};
    },
  });
  const side = h('div.side.stack');

  async function run(event) {
    from = app.lines.at(-1)?.id ?? from;
    const started = await attempt(async () => { await api('try_once', { name, careful: careful && !collects }); return true; }, event.currentTarget);
    if (!started) return;
    mine = true;
    chosen = null;
    await read();
  }

  let reading = false;
  let again = false;
  async function read() {
    if (reading) { again = true; return; }
    reading = true;
    const answer = await attempt(() => api('trial_look'));
    reading = false;
    if (answer) look = answer;
    draw();
    follow();
    if (again) { again = false; await read(); }
  }

  /** Shows the newest screenshot, unless the user is looking at another one. */
  function follow() {
    if (chosen) return;
    const last = events().findLast((e) => e.shot !== null);
    if (last && last.shot < phone.count) phone.show(last.shot);
  }

  const show = (one) => { chosen = one; if (one.shot !== null) phone.show(one.shot); phone.paint(); draw(); };

  function line(one) {
    const mark = one.ok === 'ask' ? '?' : one.ok === true ? '✓' : one.ok === false ? '✕' : '!';
    const kind = one.ok === 'ask' ? 'asks' : one.ok === true ? 'ok' : one.ok === false ? 'no' : 'maybe';
    return h('div', null, h(`button.event.${kind}${one === chosen ? '.on' : ''}`, { type: 'button', disabled: one.shot === null, onclick: () => show(one),
      title: one.shot === null ? null : 'Show this moment' },
    h('span.mark', { 'aria-hidden': 'true' }, mark), h('span.grow', null, one.text), h('time', null, `${one.time.toFixed(1)} s`)),
    one.ok === 'ask' && h('div.row', { style: 'padding: 4px 0 8px 32px' },
      button('Yes, do it', (e) => attempt(() => api('trial_go'), e.currentTarget), 'main'), button('Stop here', stop)));
  }

  const stop = (event) => attempt(() => api('trial_stop'), event.currentTarget);

  function card(step, i) {
    const here = events().filter((e) => e.step === i);
    const state = here.some((e) => e.ok === false) ? '.no' : here.some((e) => e.ok === null || e.ok === 'ask') ? '.maybe' : here.length ? '.ok' : '';
    return h(`div.step${here.length ? '' : '.waiting'}`, null, h('div.line', null, h(`span.number${state}`, null, i + 1), h('div.say', null, sentence(step))),
      here.length > 0 && h('div.events', null, here.map(line)));
  }

  function draw() {
    const top = side.scrollTop;
    const end = !running() && mine && ENDS[look.state];
    const rest = events().filter((e) => e.step === null || collects);
    const lines = app.lines.filter((l) => l.id > from);
    side.replaceChildren();
    add(side, [
      h('div.row.bar', null, button('‹ Back', () => app.go('home'), 'quiet'), h('h1.grow', null, `Try ${name}`),
        button('Edit', () => app.go('editor', { name }), '', { disabled: running() }),
        running() ? button('Stop', stop, 'stop') : button(mine ? 'Run again' : 'Run once', run, 'main', { disabled: app.pulse.running })),
      app.pulse.running && h('p.error', null, 'The bot is running. Stop it first.'),
      !mine && h('p.soft', null, collects ? 'Collects for 10 seconds and really taps. You see every tap on the right.'
        : 'Runs it one time and really taps. You see every step here, and where it tapped on the right.'),
      !collects && h('label.check', null, h('input', { type: 'checkbox', checked: careful, disabled: running(),
        onchange: (e) => { careful = e.target.checked; } }), 'Ask me before every tap'),
      end && h(`div.card.result${end[0] ? `.${end[0]}` : ''}`, { role: 'status' }, h('h2', null, end[1]),
        h('p', null, `${end[2]} ${look.taps === 1 ? '1 tap or scroll' : `${look.taps} taps and scrolls`} in ${(events().at(-1)?.time ?? 0).toFixed(0)} seconds.`)),
      rest.length > 0 && h('div.step', null, h('div.events', { style: 'padding-top: 8px' }, rest.map(line))),
      steps.length > 0 && h('div.stack', { style: 'gap: 8px' }, steps.map(card)),
      mine && h('details', { open, ontoggle: (e) => { open = e.target.open; } }, h('summary.small.soft', null, 'Full log'),
        h('div.log', { style: 'height: auto; max-height: 320px; margin-top: 8px' }, lines.map((l) => h('div', null, h('time', null, l.time), l.text)))),
    ]);
    side.scrollTop = top;
    if (running() && !chosen) [...side.querySelectorAll('.event')].at(-1)?.parentElement.scrollIntoView({ block: 'nearest' });
  }

  draw();
  add(page, h('div.editor', null, side, phone.el));
  return {
    changed: draw,
    pulse: (old) => {
      phone.pulse(old);
      if (mine && old?.trial?.version !== app.pulse.trial?.version) read();
      else if (old?.running !== app.pulse.running) draw();
      if (old?.shots.count !== app.pulse.shots.count) follow();
    },
    leave: async () => { if (running()) await attempt(() => api('trial_stop')); return true; },
  };
}
