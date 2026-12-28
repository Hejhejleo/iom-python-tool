// The phone's screen beside the editor: recording, looking through it, and drawing boxes on it.
import { api, app, attempt, button, h } from './ui.js';

const NS = 'http://www.w3.org/2000/svg';
const shape = (tag, kind, attributes) => {
  const el = document.createElementNS(NS, tag);
  el.setAttribute('class', kind);
  for (const [key, value] of Object.entries(attributes)) el.setAttribute(key, value);
  return el;
};
const box = (kind, [x, y, width, height]) => shape('rect', kind, { x, y, width, height });

export class Phone {
  /** marks(index) returns what to draw on a screenshot, in its own pixels. */
  constructor({ marks = () => ({}), moved = () => {}, empty = null } = {}) {
    Object.assign(this, { marks, moved, empty, index: 0, zoom: 1, asking: null, drawn: null });
    this.tools = h('div.tools');
    this.ask = h('div.ask', { hidden: true });
    this.img = h('img', { alt: 'Screenshot of the game', draggable: 'false' });
    this.img.addEventListener('load', () => this.fit());
    this.img.addEventListener('error', () => { if (this.count) this.show(this.index); });
    this.svg = document.createElementNS(NS, 'svg');
    this.sheet = h('div.sheet', {
      onpointerdown: (e) => this.down(e), onpointermove: (e) => this.drag(e), onpointerup: () => this.up(),
    }, this.img, this.svg);
    this.view = h('div.view');
    this.el = h('section.phone', { 'aria-label': 'Screenshots' }, this.tools, this.ask, this.view);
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
      : [button(this.count ? 'Record again' : 'Record', (e) => attempt(() => api('record'), e.currentTarget),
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
    if (old?.shots.id !== shots.id || old?.recording !== recording || old?.recorded !== recorded) this.draw();
  }

  show(index, redraw = true) {
    this.index = Math.max(0, Math.min(this.count - 1, index));
    const url = `/shot/${app.pulse.shots.id}/${this.index}`;
    if (this.img.getAttribute('src') !== url) { this.img.src = url; this.drawn = null; }
    if (this.label) this.label.textContent = `${this.index + 1} / ${this.count}`;
    if (redraw) { const slider = this.tools.querySelector('input'); if (slider) slider.value = this.index; }
    this.paint();
    this.moved(this.index);
  }

  setZoom(zoom) { this.zoom = Math.max(1, Math.min(8, zoom)); this.fit(); }

  fit() {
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
    if (m.point && m.good?.length === 1) { // dim the rest, or a small button is easy to miss
      const pad = width / 40;
      const [x, y, w, tall] = m.good[0];
      parts.push(shape('path', 'shade', { 'fill-rule': 'evenodd', d: `M0 0h${width}v${height}H0z`
        + `M${x - pad} ${y - pad}h${w + 2 * pad}v${tall + 2 * pad}h${-w - 2 * pad}z` }));
    }
    for (const b of m.good || []) parts.push(box('good', b));
    for (const b of m.bad || []) parts.push(box('bad', b));
    for (const [x, y, x2, y2] of m.falling || []) {
      parts.push(shape('circle', 'fall', { cx: x, cy: y, r: width / 25 }), shape('line', 'fall', { x1: x, y1: y, x2, y2 }));
    }
    if (m.arrow) {
      const [x1, y1, x2, y2] = m.arrow;
      parts.push(shape('line', 'draw', { x1, y1, x2, y2 }), shape('circle', 'point', { cx: x2, cy: y2, r: width / 60 }));
    }
    if (m.point) parts.push(shape('circle', 'point', { cx: m.point[0], cy: m.point[1], r: width / 110 }));
    if (this.drawn) parts.push(box('draw', this.drawn));
    this.svg.replaceChildren(...parts);
  }

  /** Lets the user draw a box. done(shot, box) is called with it, in screenshot pixels. */
  pick(text, done, extra = []) {
    this.asking = { done };
    this.drawn = null;
    this.ask.hidden = false;
    this.sheet.classList.add('pick');
    this.ask.replaceChildren(h('span.grow', null, this.count ? text : `${text}. Press Record first`),
      ...extra, button('Cancel', () => this.endPick()));
    this.paint();
  }

  endPick() {
    this.asking = this.drawn = null;
    this.ask.hidden = true;
    this.sheet.classList.remove('pick');
    this.paint();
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
    this.from = this.at(event);
  }

  drag(event) {
    if (!this.from) return;
    const [x, y] = this.at(event);
    const [a, b] = this.from;
    this.drawn = [Math.min(a, x), Math.min(b, y), Math.abs(x - a), Math.abs(y - b)];
    this.paint();
  }

  up() {
    if (!this.from) return;
    this.from = null;
    if (this.drawn && this.drawn[2] > 3 && this.drawn[3] > 3) this.asking?.done(this.index, this.drawn);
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

/** A piece of a screenshot, enlarged. */
export function piece(shot, [x, y, w, height], recording = app.pulse.shots.id) {
  const canvas = h('canvas', { width: w, height, style: 'max-width: 100%; max-height: 150px; min-height: 60px; image-rendering: pixelated' });
  screenshot(`/shot/${recording}/${shot}`)
    .then((img) => canvas.getContext('2d').drawImage(img, x, y, w, height, 0, 0, w, height), () => {});
  return canvas;
}
