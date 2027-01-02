// The phone's screen beside the editor: recording, looking through it, and drawing boxes on it.
import { api, app, attempt, button, h, toast } from './ui.js';

const NS = 'http://www.w3.org/2000/svg';
const shape = (tag, kind, attributes) => {
  const el = document.createElementNS(NS, tag);
  el.setAttribute('class', kind);
  for (const [key, value] of Object.entries(attributes)) el.setAttribute(key, value);
  return el;
};
const canvas = (width, height) => Object.assign(document.createElement('canvas'), { width, height });
const load = (url) => { const img = new Image(); img.src = url; return img.decode().then(() => img); };
const box = (kind, [x, y, width, height]) => shape('rect', kind, { x, y, width, height });

export class Phone {
  /** marks(index) returns what to draw on a screenshot, in its own pixels. plain: only for looking. */
  constructor({ marks = () => ({}), moved = () => {}, empty = null, plain = false } = {}) {
    Object.assign(this, { marks, moved, empty, plain, index: 0, zoom: 1, asking: null, drawn: null, mask: null });
    this.tools = h('div.tools');
    this.ask = h('div.ask', { hidden: true });
    this.img = h('img', { alt: 'Screenshot of the game', draggable: 'false' });
    this.img.addEventListener('load', () => this.fit());
    this.img.addEventListener('error', () => { if (this.count) this.show(this.index); });
    this.svg = document.createElementNS(NS, 'svg');
    this.sheet = h('div.sheet', {
      onpointerdown: (e) => this.down(e), onpointermove: (e) => this.drag(e), onpointerup: () => this.up(),
      onpointercancel: () => { this.from = null; },
    }, this.img, this.svg);
    this.view = h('div.view');
    this.el = h('section.phone', { 'aria-label': 'Screenshots' }, this.tools, this.ask, this.view);
    const keys = (e) => (this.el.isConnected ? this.keys(e) : this.seen && window.removeEventListener('keydown', keys));
    window.addEventListener('keydown', keys);
    new ResizeObserver(() => this.fit()).observe(this.view);
    this.draw();
  }

  get count() { return app.pulse.shots.count; }

  draw() {
    const { recording, recorded } = app.pulse;
    const stop = async (e) => {
      await attempt(() => api('stop_recording'), e.currentTarget);
    };
    const parts = recording
      ? [h('span.dot.rec'), h('span.grow', null, `Recording, ${recorded} pictures. Play through it once by hand.`),
        button('Stop recording', stop, 'main')]
      : this.plain ? [] : [button(this.count ? 'Record again' : 'Record', (e) => attempt(() => api('record'), e.currentTarget),
        this.count ? '' : 'main'),
      button('One screenshot', (e) => attempt(() => api('snap'), e.currentTarget))];
    if (!recording && this.count) {
      if (this.count > 1) {
        parts.push(button('‹', () => this.show(this.index - 1), 'icon', { 'aria-label': 'Previous picture' }),
          h('input.grow', { type: 'range', min: 0, max: this.count - 1, value: this.index, 'aria-label': 'Picture',
            oninput: (e) => this.show(+e.target.value, false) }),
          button('›', () => this.show(this.index + 1), 'icon', { 'aria-label': 'Next picture' }));
      } else parts.push(h('span.grow'));
      this.label = h('span.small.soft', null, `${this.index + 1} / ${this.count}`);
      parts.push(this.label,
        button('−', () => this.setZoom(this.zoom / 1.5), 'icon', { 'aria-label': 'Zoom out' }),
        button('+', () => this.setZoom(this.zoom * 1.5), 'icon', { 'aria-label': 'Zoom in' }));
    }
    this.tools.replaceChildren(...parts);
    if (this.asking && !this.drawn) this.drawAsk();
    if (this.count) {
      if (!this.sheet.isConnected) this.view.replaceChildren(this.sheet);
      this.show(this.index, false);
    } else {
      this.view.replaceChildren(h('div.empty', { style: 'margin: auto; max-width: 380px' },
        h('h2', null, recording ? 'Recording...' : this.empty?.[0] ?? 'No screenshots yet'),
        h('p', null, recording ? 'Do in the game what the bot should do later, then stop the recording.'
          : this.empty?.[1] ?? 'Open the game, press Record and do it once by hand. Then you pick things from the pictures.')));
    }
  }

  pulse(old) {
    const { shots, recording, recorded } = app.pulse;
    if (old?.shots.id !== shots.id) this.index = 0;
    if (old?.shots.id !== shots.id || old?.recording !== recording || old?.recorded !== recorded
      || old?.shots.count !== shots.count) this.draw();
  }

  show(index, redraw = true) {
    this.index = Math.max(0, Math.min(this.count - 1, index));
    const url = `/shot/${app.pulse.shots.id}/${this.index}`;
    if (this.img.getAttribute('src') !== url) { this.img.src = url; if (this.drawn) this.setBox(null); }
    if (this.label) this.label.textContent = `${this.index + 1} / ${this.count}`;
    if (redraw) { const slider = this.tools.querySelector('input'); if (slider) slider.value = this.index; }
    this.paint();
    this.moved(this.index);
  }

  setZoom(zoom) { this.zoom = Math.max(1, Math.min(8, zoom)); this.fit(); }

  fit() {
    this.seen ||= this.el.isConnected;
    const { naturalWidth: width, naturalHeight: height } = this.img;
    if (!width || !this.view.clientWidth) return;
    const scale = this.zoom * Math.min((this.view.clientWidth - 24) / width, (this.view.clientHeight - 24) / height);
    this.sheet.style.width = `${width * scale}px`;
    this.sheet.style.height = `${height * scale}px`;
    this.paint();
  }

  paint() {
    const { naturalWidth: width, naturalHeight: height } = this.img;
    if (!width) return;
    this.svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    const m = this.marks(this.index, width, height) || {};
    const parts = [];
    if (m.area) parts.push(box('area', [m.area[0] * width, m.area[1] * height,
      (m.area[2] - m.area[0]) * width, (m.area[3] - m.area[1]) * height]));
    if (!this.drawn && m.point && m.good?.length === 1) { // dim the rest, or a small button is easy to miss
      const pad = width / 40;
      const [x, y, w, tall] = m.good[0];
      parts.push(shape('path', 'shade', { 'fill-rule': 'evenodd', d: `M0 0h${width}v${height}H0z`
        + `M${x - pad} ${y - pad}h${w + 2 * pad}v${tall + 2 * pad}h${-w - 2 * pad}z` }));
    }
    for (const b of m.had || []) parts.push(box('had', b));
    for (const b of m.good || []) parts.push(box('good', b));
    for (const b of m.bad || []) parts.push(box('bad', b));
    for (const [x, y, x2, y2] of m.falling || []) {
      parts.push(shape('circle', 'fall', { cx: x, cy: y, r: width / 25 }), shape('line', 'fall', { x1: x, y1: y, x2, y2 }));
    }
    if (m.arrow) {
      const [x1, y1, x2, y2] = m.arrow;
      parts.push(shape('line', 'draw', { x1, y1, x2, y2 }), shape('circle', 'point', { cx: x2, cy: y2, r: width / 60 }));
    }
    if (m.point && !this.drawn) parts.push(shape('circle', 'point', { cx: m.point[0], cy: m.point[1], r: width / 110 }));
    if (this.drawn) {
      const [x, y, w, tall] = this.drawn;
      parts.push(box('draw', this.drawn));
      if (this.mask) parts.push(this.shade());
      else if (!this.asking?.exact) {
        const r = 5 * width / (this.sheet.clientWidth || width);
        for (const [cx, cy] of [[x, y], [x + w, y], [x, y + tall], [x + w, y + tall]]) parts.push(shape('circle', 'handle', { cx, cy, r }));
      }
    }
    this.svg.replaceChildren(...parts);
  }

  /**
   * Lets the user point at something: click it, or draw a box. Then they can correct the box.
   * done(shot, box, mask) is called with it, in screenshot pixels. mask: null, or its shape as a png.
   * exact: only a drawn box, used at once. stay: keeps asking. hit(shot, x, y): true if it took the click.
   * cut: cuts out the shape right away, for things that spin.
   */
  pick(text, done, extra = [], { exact = false, stay = false, hit = null, next = 'Next', cut = false } = {}) {
    this.asking = { text, done, extra, exact, stay, hit, next, cut };
    this.setBox(null);
    this.sheet.classList.add('pick');
  }

  /** Lets the user correct a box, or shape, there is already. */
  fix(shot, box, done, mask = null) {
    const before = this.asking;
    this.show(shot);
    this.asking = { text: '', extra: [], done, back: () => {
      if (before) { this.asking = before; this.setBox(null); this.setZoom(1); } else this.endPick();
    } };
    this.sheet.classList.add('pick');
    this.setBox([...box]);
    this.focus();
    if (mask) this.setMask(mask);
  }

  /** Marks which part of the box is the thing. After this, dragging changes that part. */
  async setMask(url) {
    const { drawn, asking } = this;
    const img = await load(url);
    if (this.drawn !== drawn || this.asking !== asking || !drawn) return;
    this.mask = canvas(drawn[2], drawn[3]);
    this.mask.getContext('2d').drawImage(img, 0, 0);
    this.erase = true;
    this.sheet.style.cursor = '';
    this.drawAsk();
    this.paint();
  }

  /** Asks the bot which part of the box is the thing. */
  async cutOut(el) {
    const { drawn, index } = this;
    const answer = await attempt(() => api('outline', { shot: index, box: drawn }), el);
    if (answer && this.drawn === drawn && this.index === index) await this.setMask(answer.mask);
  }

  /** Pink over everything that does not count. */
  shade() {
    const [x, y, width, height] = this.drawn;
    const cover = canvas(width, height);
    const pen = cover.getContext('2d');
    pen.fillStyle = '#e0379a';
    pen.fillRect(0, 0, width, height);
    pen.globalCompositeOperation = 'destination-out';
    pen.drawImage(this.mask, 0, 0);
    return shape('image', 'cover', { x, y, width, height, href: cover.toDataURL() });
  }

  /** Adds a round dab to the shape, or takes it away. */
  dab([fromX, fromY], [x, y]) {
    const [left, top, w, tall] = this.drawn;
    const pen = this.mask.getContext('2d');
    pen.globalCompositeOperation = this.erase ? 'destination-out' : 'source-over';
    pen.strokeStyle = '#fff';
    pen.lineCap = 'round';
    pen.lineWidth = Math.max(3, Math.min(w, tall) / 8);
    pen.beginPath();
    pen.moveTo(fromX - left, fromY - top);
    pen.lineTo(x - left + 0.01, y - top);
    pen.stroke();
    this.paint();
  }

  endPick() {
    this.asking = null;
    this.setBox(null);
    this.setZoom(1);
    this.sheet.classList.remove('pick');
  }

  /** The box as it is now. options: [boxes from small to big, which one]. */
  setBox(drawn, options = null) {
    this.drawn = drawn;
    this.mask = null;
    this.options = options;
    this.drawAsk();
    this.paint();
  }

  drawAsk() {
    const { asking, drawn, options } = this;
    this.ask.hidden = !asking;
    if (!asking) { this.ask.replaceChildren(); return; }
    if (!drawn) {
      this.ask.replaceChildren(h('span.grow', null, this.count ? asking.text : `${asking.text}. Press Record first`),
        ...asking.extra, asking.stay ? '' : button('Cancel', () => this.endPick()));
      return;
    }
    const cancel = button('Cancel', () => {
      if (asking.back) asking.back();
      else if (asking.stay) { this.setBox(null); this.setZoom(1); } else this.endPick();
    });
    if (this.mask) {
      const way = (text, erase) => button(text, () => { this.erase = erase; this.drawAsk(); }, '', { 'aria-pressed': String(this.erase === erase) });
      this.ask.replaceChildren(h('span.grow', null, 'Pink does not count. Drag over it to change that'),
        way('Take away', true), way('Add back', false), button('Whole box', () => { this.setBox(this.drawn, this.options); }),
        button(asking.next ?? 'Next', () => asking.done(this.index, this.drawn, this.mask.toDataURL()), 'next'), cancel);
      return;
    }
    const step = (by) => {
      const [boxes, at] = this.options || [];
      if (boxes?.[at + by]) this.setBox([...boxes[at + by]], [boxes, at + by]);
      else { // no other suggestion, so simply a bit bigger or smaller
        const [x, y, w, tall] = this.drawn;
        const [dx, dy] = [w, tall].map((v) => Math.max(1, Math.round(v * 0.06)) * by);
        this.setBox(this.inside([x - dx, y - dy, w + 2 * dx, tall + 2 * dy]), this.options);
      }
      this.focus();
    };
    const next = button(asking.next ?? 'Next', () => asking.done(this.index, this.drawn, null), 'next');
    this.ask.replaceChildren(h('span.grow', null, 'Is the box right? Drag its sides, or click again'),
      button('Smaller', () => step(-1)), button('Bigger', () => step(1)),
      button('Cut out its shape', (e) => this.cutOut(e.currentTarget), '', { title: 'For things that are not a box. What is behind them then does not matter' }), next, cancel);
    if (!this.from) next.focus({ preventScroll: true });
  }

  /** Zooms in, so that a small box is easy to correct. */
  focus() {
    const { naturalWidth: width } = this.img;
    if (!this.drawn || !width) return;
    const [x, y, w, tall] = this.drawn;
    const now = this.sheet.getBoundingClientRect().width / width;
    const side = Math.max(w, tall) * now;
    const room = Math.min(this.view.clientWidth, this.view.clientHeight);
    if (side < 90 || side > 0.7 * room) this.setZoom(this.zoom * 150 / side);
    const scale = this.sheet.getBoundingClientRect().width / width;
    this.view.scrollLeft = (x + w / 2) * scale + 12 - this.view.clientWidth / 2;
    this.view.scrollTop = (y + tall / 2) * scale + 12 - this.view.clientHeight / 2;
  }

  /** Keeps a box on the screenshot, and not too small. */
  inside([x, y, w, tall]) {
    const { naturalWidth: width, naturalHeight: height } = this.img;
    const [wide, high] = [Math.max(8, Math.min(width, w)), Math.max(8, Math.min(height, tall))];
    return [Math.max(0, Math.min(width - wide, x)), Math.max(0, Math.min(height - high, y)), wide, high].map(Math.round);
  }

  /** What a press here takes hold of: sides of the box (left, top, right, bottom), or all of it. */
  grip(event) {
    if (!this.drawn || this.mask || this.asking?.exact) return null;
    const scale = this.img.naturalWidth / this.sheet.getBoundingClientRect().width;
    const [px, py] = this.at(event);
    const [x, y, w, tall] = this.drawn;
    const reach = 12 * scale;
    const [inX, inY] = [Math.min(reach, w / 4), Math.min(reach, tall / 4)];
    if (px < x - reach || px > x + w + reach || py < y - reach || py > y + tall + reach) return null;
    const sides = [px < x + inX, py < y + inY, px > x + w - inX, py > y + tall - inY];
    return { sides, all: !sides.includes(true) };
  }

  keys(event) {
    if (!this.drawn || this.mask || !this.el.isConnected || this.asking?.exact || [...document.querySelectorAll('dialog[open]')].some((d) => !d.contains(this.el))
      || event.target.matches?.('input, select, textarea')) return;
    const way = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
    if (!way) return;
    event.preventDefault();
    const by = Math.max(1, Math.round(this.img.naturalWidth / 720));
    const [x, y, w, tall] = this.drawn;
    const [dx, dy] = way.map((v) => v * by);
    this.setBox(this.inside(event.shiftKey ? [x, y, w + dx, tall + dy] : [x + dx, y + dy, w, tall]));
  }

  at(event) {
    const { left, top, width, height } = this.sheet.getBoundingClientRect();
    const { naturalWidth, naturalHeight } = this.img;
    return [Math.max(0, Math.min(naturalWidth, Math.round((event.clientX - left) / width * naturalWidth))),
      Math.max(0, Math.min(naturalHeight, Math.round((event.clientY - top) / height * naturalHeight)))];
  }

  down(event) {
    if (!this.asking || event.button) return;
    event.preventDefault();
    try { this.sheet.setPointerCapture(event.pointerId); } catch { /* the pointer is gone already */ }
    this.from = { at: this.at(event), page: [event.clientX, event.clientY], grip: this.grip(event), box: this.drawn, moved: false };
    if (this.mask) this.dab(this.from.at, this.from.at);
  }

  drag(event) {
    if (!this.from) {
      const grip = this.asking ? this.grip(event) : null;
      const [left, top, right, bottom] = grip?.sides ?? [];
      const across = left || right;
      this.sheet.style.cursor = !grip ? '' : grip.all ? 'move' : across && (top || bottom)
        ? (left === top ? 'nwse-resize' : 'nesw-resize') : across ? 'ew-resize' : 'ns-resize';
      return;
    }
    if (this.mask) {
      const now = this.at(event);
      this.dab(this.from.at, now);
      this.from.at = now;
      return;
    }
    const { at: [a, b], page, grip, box: old } = this.from;
    if (!this.from.moved && Math.hypot(event.clientX - page[0], event.clientY - page[1]) < 4) return; // still a click
    this.from.moved = true;
    const [x, y] = this.at(event);
    if (!grip) this.drawn = [Math.min(a, x), Math.min(b, y), Math.abs(x - a), Math.abs(y - b)];
    else if (grip.all) this.drawn = this.inside([old[0] + x - a, old[1] + y - b, old[2], old[3]]);
    else {
      let [left, top, right, bottom] = [old[0], old[1], old[0] + old[2], old[1] + old[3]];
      if (grip.sides[0]) left = Math.min(right - 8, left + x - a);
      if (grip.sides[1]) top = Math.min(bottom - 8, top + y - b);
      if (grip.sides[2]) right = Math.max(left + 8, right + x - a);
      if (grip.sides[3]) bottom = Math.max(top + 8, bottom + y - b);
      this.drawn = this.inside([left, top, right - left, bottom - top]);
    }
    this.paint();
  }

  up() {
    const { from, asking } = this;
    this.from = null;
    if (!from || !asking || this.mask) return;
    if (!from.moved) this.click(...from.at);
    else if (this.drawn[2] < 8 || this.drawn[3] < 8) this.setBox(from.box);
    else if (asking.exact) asking.done(this.index, this.drawn);
    else { this.setBox(this.drawn); if (!from.grip) this.focus(); }
  }

  /** A click: the bot works out the box around what is there. */
  async click(x, y) {
    const { asking, index } = this;
    if (asking.exact || asking.hit?.(index, x, y)) return;
    const { id } = app.pulse.shots;
    const answer = await attempt(() => api('point', { shot: index, x, y }));
    if (!answer || this.asking !== asking || this.index !== index || app.pulse.shots.id !== id) return;
    if (!answer.boxes.length) { toast('Could not tell what that is. Draw a box around it'); return; }
    this.setBox([...answer.boxes[answer.best]], [answer.boxes, answer.best]);
    this.focus();
    if (asking.cut) await this.cutOut();
  }
}

const loading = new Map(); // address of a screenshot -> its image, so tiles can share it

function screenshot(url) {
  if (!loading.has(url)) {
    if (loading.size > 12) loading.clear();
    const img = new Image();
    img.src = url;
    loading.set(url, img.decode().then(() => img));
  }
  return loading.get(url);
}

/** A piece of a screenshot, enlarged. mask: only show its shape. */
export function piece(shot, [x, y, w, height], recording = app.pulse.shots.id, mask = null) {
  const view = h('canvas', { width: w, height, style: 'max-width: 100%; max-height: 150px; min-height: 60px; image-rendering: pixelated' });
  screenshot(`/shot/${recording}/${shot}`)
    .then(async (img) => {
      const pen = view.getContext('2d');
      const cut = mask && await load(mask);
      pen.drawImage(img, x, y, w, height, 0, 0, w, height);
      pen.globalCompositeOperation = 'destination-in';
      if (cut) pen.drawImage(cut, 0, 0);
    }).catch(() => {});
  return view;
}
