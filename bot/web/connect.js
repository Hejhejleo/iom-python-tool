// The Connect button: finds the phone or emulator, and says what to do when that does not work.
import { api, app, attempt, button, dialog, h, toast } from './ui.js';

let busy = false;

/** What to do when it is not clear. Gives the address to try, '' to look again, or nothing. */
function sort({ problem, help = [], choices = [] }) {
  return dialog((close) => {
    const address = h('input.grow', { type: 'text', placeholder: '127.0.0.1:16384', 'aria-label': 'Address' });
    const use = () => address.value.trim() && close(address.value.trim());
    address.addEventListener('keydown', (e) => { if (e.key === 'Enter') use(); });
    return h('div.stack', null, h('h2', null, problem ? 'Could not connect' : 'Which one has your game?'),
      problem && h('p.error', { role: 'alert' }, problem),
      help.length > 0 && h('ul', { style: 'margin: 0; padding-left: 20px' }, help.map((text) => h('li', null, text))),
      choices.length > 0 && problem && h('p', null, 'Or try another one:'),
      choices.length > 0 && h('div.choices', null, choices.map((c) => h('button.choice', { type: 'button', onclick: () => close(c.serial) },
        h('h3', null, c.name), h('p.soft.small', null, `${c.serial}${c.game ? '' : '. The game was not found on it'}`)))),
      h('details', null, h('summary.small.soft', null, 'I know the address'),
        h('div.row', { style: 'margin-top: 8px' }, address, button('Use it', use))),
      h('div.row', { style: 'justify-content: flex-end' }, button('Close', () => close(), 'quiet'),
        button(problem ? 'Try again' : 'Look again', () => close(''), 'main')));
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
