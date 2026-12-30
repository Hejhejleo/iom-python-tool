// Start of the page: the top bar, the news from the bot, and going from page to page.
import { api, app, attempt, button, confirm, dialog, h } from './ui.js';
import { home, drawLog, drawNow } from './home.js';
import { pictures } from './pictures.js';
import { editor } from './editor.js';
import { icons } from './icons.js';
import { guidePage } from './guide.js';
import { connect } from './connect.js';
import { trialPage } from './trial.js';
import { livePage } from './live.js';

const top = document.getElementById('top');
const page = document.getElementById('page');
const PAGES = { home, pictures, editor, icons, guide: guidePage, trial: trialPage, live: livePage };
let current = { name: 'home' };
let later = false;    // no update now, thank you
let ticked = false;   // changed the tick here, which is for the next time it opens
let updating = '';    // what it says while it updates
let view = null; // what the page gave back: {changed, pulse, leave}

async function go(name, options = {}) {
  if (view?.leave && !(await view.leave())) return;
  current = { name, options };
  page.replaceChildren();
  page.scrollTop = 0;
  view = PAGES[name](page, options) || {};
  drawTop();
}

async function refresh() {
  app.state = await api('state');
  drawTop();
  view?.changed?.();
  if (app.state.updates.now && !ticked && !app.pulse.running && !view?.unsaved?.()) update();
}

/** The .exe replaces itself. Others get a link to the page of the new version. */
async function update() {
  if (updating) return;
  const { version } = app.state.newer;
  if (view?.unsaved?.() && !(await confirm('Update now?', 'What you are making here is not saved.', 'Update', true))) return;
  updating = `Getting version ${version}. This takes a minute...`;
  page.inert = true; // what is begun now would be lost in a moment
  drawTop();
  const done = await attempt(async () => { await api('update'); return true; });
  updating = done ? `Version ${version} opens in a new window in a moment. You can close this one.` : '';
  page.inert = Boolean(done);
  if (done) view = null; // it closes now, so nothing here should ask to stay
  drawTop();
  if (done) setTimeout(() => window.close(), 3000); // not every browser lets a page do this
}

/** The tick for updating without asking. Only the .exe can do that. */
const always = () => h('label.check.small', { title: 'It does so when it opens, never while the bot runs' }, h('input', { type: 'checkbox', checked: app.state.updates.always,
  onchange: (e) => { ticked = true; attempt(() => api('always_update', { on: e.target.checked })); } }), 'Always update by itself');

const aboutVersion = () => dialog((close) => h('div.stack', null, h('h2', null, `Version ${app.state.version}`),
  h('p', null, app.state.newer ? `Version ${app.state.newer.version} is out.` : 'It looks for a newer version each time it opens.'),
  app.state.updates.here ? always() : h('p.soft', null, 'This one cannot update itself. Get a newer one from GitHub, or with git pull.'),
  h('div.row', { style: 'justify-content: flex-end' }, button('Close', () => close(), 'main'))));

function newVersion() {
  const { version, page: url, size } = app.state.newer;
  const { here } = app.state.updates;
  const running = app.pulse.running || ['running', 'asking'].includes(app.pulse.trial?.state);
  const link = h('a', { href: url, target: '_blank', rel: 'noreferrer' }, 'What is new');
  return h('div.banner', { style: 'flex-basis: 100%', role: 'status' }, updating ? h('span.grow', null, updating) : [
    h('span.grow', null, `There is a new version: ${version}. `, link),
    here && always(),
    here ? button(`Update (${Math.round(size / 1e6)} MB)`, update, '', { disabled: running, title: running ? 'Stop the bot first' : 'Your macros, pictures and settings stay' })
      : h('span.soft', null, 'Get it from its page, or with git pull'),
    button('Later', () => { later = true; drawTop(); }, 'quiet')]);
}

function drawTop() {
  if (!app.state) return;
  const { running, device } = app.pulse;
  const trying = ['running', 'asking'].includes(app.pulse.trial?.state);
  const link = (name, text) => h('button', {
    type: 'button', onclick: () => go(name), 'aria-current': current.name === name ? 'page' : null }, text);
  const start = async (event) => {
    await attempt(() => api('start'), event.currentTarget);
    await refresh();
  };
  top.replaceChildren(
    h('div.row', null, h('img', { src: 'icon.svg', alt: '' }), h('b', null, 'Obelisk Bot'), button(app.state.version.includes('beta') ? 'beta' : 'version', aboutVersion, 'quiet small', { title: `Version ${app.state.version}` })),
    h('nav', null, link('home', 'Bot'), link('pictures', 'Pictures')),
    h('span.grow'),
    button(device ? device.name : 'Connect', connect, device ? 'quiet' : '', { disabled: running || trying || Boolean(updating),
      title: device ? `Connected to ${device.serial}. Press to look again` : 'Find your phone or emulator' }),
    h('span.status', null, h(`span.dot${running || trying ? '.on' : ''}`),
      running ? 'Running' : trying ? `Trying ${app.pulse.trial.name}` : 'Stopped'),
    running ? button('Stop', () => attempt(() => api('stop')), 'stop') : button('Start', start, 'main', { disabled: trying || Boolean(updating) }));
  if (app.state.newer && (!later || updating)) top.append(newVersion());
  if (app.pulse.stale) {
    top.append(h('div.banner', { style: 'flex-basis: 100%' },
      h('span.grow', null, 'You changed something. The running bot still uses the old version.'),
      button('Use the new version', start)));
  }
}

function listen() {
  const news = new EventSource('/events');
  let reading = Promise.resolve();
  news.addEventListener('pulse', (event) => {
    const old = app.pulse;
    app.pulse = JSON.parse(event.data);
    if (!app.state || old?.revision !== app.pulse.revision) {
      reading = reading.then(() => attempt(refresh)).then(() => { if (!view && app.state) go('home'); });
    } else drawTop();
    drawNow();
    view?.pulse?.(old);
  });
  news.addEventListener('lines', (event) => {
    const known = app.lines.at(-1)?.id ?? 0;
    app.lines = [...app.lines, ...JSON.parse(event.data).filter((l) => l.id > known)];
    const old = [false, true].flatMap((detail) => app.lines.filter((l) => l.detail === detail).slice(0, -500));
    if (old.length) { const gone = new Set(old); app.lines = app.lines.filter((l) => !gone.has(l)); }
    drawLog();
  });
  let lost = null;
  news.onopen = () => { clearTimeout(lost); lost = null; };
  news.onerror = () => {
    lost ??= setTimeout(() => {
      if (updating) return;
      top.replaceChildren(h('b', null, 'The bot is not running any more. Start it again to continue.'));
    }, 5000);
  };
}

// Closing the window stops the bot. A reload does not, the page is back in time.
window.addEventListener('pagehide', () => {
  fetch('/api/bye', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: '{}' });
});
window.addEventListener('beforeunload', (event) => { if (view?.unsaved?.()) event.preventDefault(); });

app.go = go;
app.refresh = refresh;
listen();
