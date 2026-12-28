// Start of the page: the top bar, the news from the bot, and going from page to page.
import { api, app, attempt, button, confirm, h } from './ui.js';
import { home, drawLog } from './home.js';
import { pictures } from './pictures.js';
import { editor } from './editor.js';
import { icons } from './icons.js';
import { guidePage } from './guide.js';
import { connect } from './connect.js';

const top = document.getElementById('top');
const page = document.getElementById('page');
const PAGES = { home, pictures, editor, icons, guide: guidePage };
let current = { name: 'home' };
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
}

async function setLive(live) {
  if (live) {
    const on = app.state.items.filter((i) => i.enabled).map((i) => i.name);
    const sure = await confirm('Turn on real taps?', on.length
      ? `While the bot runs, these will really press things in the game: ${on.join(', ')}.`
      : 'Nothing is switched on yet, but whatever you switch on will really press things in the game.',
    'Turn on real taps');
    if (!sure) return;
  }
  await attempt(() => api('set_dry_run', { on: !live }));
  await refresh();
}

function drawTop() {
  if (!app.state) return;
  const { running, device } = app.pulse;
  const practice = app.state.dry_run;
  const link = (name, text) => h('button', {
    type: 'button', onclick: () => go(name), 'aria-current': current.name === name ? 'page' : null }, text);
  const start = async (event) => {
    await attempt(() => api('start'), event.currentTarget);
    await refresh();
  };
  top.replaceChildren(
    h('div.row', null, h('img', { src: 'icon.svg', alt: '' }), h('b', null, 'Obelisk Bot')),
    h('nav', null, link('home', 'Bot'), link('pictures', 'Pictures')),
    h('span.grow'),
    button(device ? device.name : 'Connect', connect, device ? 'quiet' : '', { disabled: running,
      title: device ? `Connected to ${device.serial}. Press to look again` : 'Find your phone or emulator' }),
    h('span.status', null, h(`span.dot${running ? '.on' : ''}`),
      running ? (practice ? 'Running, practice only' : 'Running, tapping for real') : 'Stopped'),
    h('div.segments', { role: 'group', 'aria-label': 'Tapping' },
      h('button', { type: 'button', 'aria-pressed': String(practice), title: 'Only says what it would tap',
        onclick: () => practice || setLive(false) }, 'Practice'),
      h('button.live', { type: 'button', 'aria-pressed': String(!practice),
        onclick: () => practice && setLive(true) }, 'Real taps')),
    running ? button('Stop', () => attempt(() => api('stop')), 'stop') : button('Start', start, 'main'));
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
    view?.pulse?.(old);
  });
  news.addEventListener('lines', (event) => {
    const known = app.lines.at(-1)?.id ?? 0;
    app.lines = [...app.lines, ...JSON.parse(event.data).filter((l) => l.id > known)].slice(-500);
    drawLog();
  });
  let lost = null;
  news.onopen = () => { clearTimeout(lost); lost = null; };
  news.onerror = () => {
    lost ??= setTimeout(() => {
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
