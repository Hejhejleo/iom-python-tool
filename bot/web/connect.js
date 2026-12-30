// The Connect button: finds the phone or emulator, and says what to do when that does not work.
import { api, app, attempt, button, dialog, h, toast } from './ui.js';

let busy = false;

/** What someone has to do on a phone. The bot cannot do any of it, as Android wants it done by hand. */
const phoneHelp = (open) => h('details', { open }, h('summary', null, 'How to connect a phone'),
  h('ol.stack', { style: 'margin: 8px 0 0; padding-left: 20px; gap: 6px' }, [
    'Turn on developer mode: open Settings, About phone, and tap Build number 7 times. On a Samsung it is in About phone, Software information. On a Xiaomi, tap the OS or MIUI version.',
    'Open the new menu Developer options, at the bottom of Settings or in System, and switch on USB debugging.',
    'Is it grey on a Samsung? Auto Blocker stops it, in Security and privacy.',
    'Xiaomi, Redmi or POCO? Also switch on USB debugging (Security settings), or it cannot tap.',
    'OnePlus, Oppo or Realme? If it cannot tap, also switch on Disable permission monitoring.',
    'Plug it in with a cable that can send files, and unlock it. If it asks, pick Transferring files. Then open the game.',
    'Press Try again here, and Allow on the phone.',
    'Still not found? Some phones need a USB driver from their maker on Windows.',
  ].map((text) => h('li', null, text))));

/** What to do when it is not clear. Gives the address to try, '' to look again, or nothing. */
function sort({ problem, help = [], choices = [], get_adb: size, phone }) {
  return dialog((close) => {
    const address = h('input.grow', { type: 'text', placeholder: '127.0.0.1:16384', 'aria-label': 'Address' });
    const use = () => address.value.trim() && close(address.value.trim());
    address.addEventListener('keydown', (e) => { if (e.key === 'Enter') use(); });
    const wait = h('p.soft', { role: 'status', hidden: true }, 'Downloading, this can take a minute...');
    const get = size && button('Get adb', async (e) => {
      wait.hidden = false;
      if (await attempt(() => api('get_adb'), e.currentTarget)) close('');
      wait.hidden = true;
    }, 'main');
    return h('div.stack', null, h('h2', null, problem ? 'Could not connect' : 'Which one has your game?'),
      problem && h('p.error', { role: 'alert' }, problem),
      help.length > 0 && h('ul', { style: 'margin: 0; padding-left: 20px' }, help.map((text) => h('li', null, text))),
      size && h('p', null, `Phone: press Get adb. It comes from Google, about ${size} MB, and goes in the folder of the bot. `,
        'By getting it you accept ', h('a', { href: 'https://developer.android.com/studio/terms', target: '_blank', rel: 'noreferrer' }, 'the terms of Google'), '.'),
      wait, phone && phoneHelp(!size),
      choices.length > 0 && problem && h('p', null, 'Or try another one:'),
      choices.length > 0 && h('div.choices', null, choices.map((c) => h('button.choice', { type: 'button', onclick: () => close(c.serial) },
        h('h3', null, c.name), h('p.soft.small', null, `${c.serial}${c.game ? '' : '. The game was not found on it'}`)))),
      h('details', null, h('summary.small.soft', null, 'I know the address'),
        h('div.row', { style: 'margin-top: 8px' }, address, button('Use it', use))),
      h('div.row', { style: 'justify-content: flex-end' }, button('Close', () => close(), 'quiet'),
        button(problem ? 'Try again' : 'Look again', () => close(''), size ? '' : 'main'), get));
  });
}

export async function connect() {
  if (busy) return;
  busy = true;
  const note = h('div.toast', { role: 'status' }, h('span', null, 'Looking for your phone or emulator...'));
  try {
    let serial = null;
    for (;;) {
      document.getElementById('toasts').append(note);
      const answer = await attempt(() => api('connect', serial ? { serial } : {}));
      note.remove();
      if (!answer) return;
      if (answer.device) {
        await app.refresh();
        toast(`Connected to ${answer.device.name}. ${answer.in_front ? 'The game is open'
          : answer.game ? 'Open the game on it' : 'The game was not found on it'}`);
        return;
      }
      serial = await sort(answer);
      if (serial === undefined) return;
    }
  } finally { busy = false; note.remove(); }
}
