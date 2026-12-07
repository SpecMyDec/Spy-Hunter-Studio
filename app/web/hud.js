'use strict';
/* HUD page (hud.py): where the 1-player HUD sits on the 640 x 448 game screen. Drag a piece
   (health, ammo, turbo, time, speed, message bar, WRONG WAY, rear-view mirror), or a pod's
   frame to move the whole pod with everything on it. Saved to the settings; the game
   program is patched when the disc is built. */

const HUD = { d: null, lay: {}, saved: '{}', sel: null, drag: null, pics: {}, tinted: {}, scale: 1.25, hover: null };
const HUD_TINT = '#7f9cf0';
const HUD_GROUP_LABEL = { left: 'Left pod (everything on it)', right: 'Right pod (everything on it)', mirror: 'Rear-view mirror' };

async function loadHud() {
  const box = $('#hudBody');
  box.innerHTML = '<p class="dim">Reading the HUD pictures…</p>';
  const r = await call('hud_get');
  if (!r || r.error) { box.innerHTML = '<p class="dim">Could not read the HUD.</p>'; return; }
  HUD.d = r; HUD.lay = JSON.parse(JSON.stringify(r.layout)); HUD.saved = JSON.stringify(r.layout);
  HUD.pics = {}; HUD.tinted = {};
  await Promise.all(Object.entries(r.pictures).map(([n, url]) => new Promise(res => {
    const im = new Image(); im.onload = () => { HUD.pics[n] = im; res(); }; im.onerror = res; im.src = url;
  })));
  renderHud();
}

const hudOff = k => HUD.lay[k] || [0, 0];
const hudDirty = () => JSON.stringify(hudClean(HUD.lay)) !== HUD.saved;
function hudClean(lay) {
  const o = {};
  for (const [k, v] of Object.entries(lay)) if (v[0] || v[1]) o[k] = [v[0], v[1]];
  return o;
}
/* the mirror's x is kept as a float the game loads in one instruction: near values only */
function hudMirrorX(x) { let s = 1; while (Math.abs(x) > 256 * s) s *= 2; return Math.round(x / s) * s; }
function hudSet(k, dx, dy) {
  const lim = HUD.d.limit;
  dx = Math.max(-lim, Math.min(lim, Math.round(dx))); dy = Math.max(-lim, Math.min(lim, Math.round(dy)));
  if (k === 'mirror') { const mx = HUD.d.anchor.mirror[0]; dx = hudMirrorX(mx + dx) - mx; dy = Math.max(dy, -90); }
  HUD.lay[k] = [dx, dy];
}

function hudTinted(n, flip) {
  const key = n + (flip ? '|f' : '');
  if (HUD.tinted[key]) return HUD.tinted[key];
  const im = HUD.pics[n]; if (!im) return null;
  const c = document.createElement('canvas'); c.width = im.width; c.height = im.height;
  const g = c.getContext('2d');
  if (flip) { g.translate(im.width, 0); g.scale(-1, 1); }
  g.drawImage(im, 0, 0);
  g.setTransform(1, 0, 0, 1, 0, 0);
  g.globalCompositeOperation = 'multiply'; g.fillStyle = HUD_TINT; g.fillRect(0, 0, c.width, c.height);
  g.globalCompositeOperation = 'destination-in';
  if (flip) { g.translate(im.width, 0); g.scale(-1, 1); }
  g.drawImage(im, 0, 0);
  return (HUD.tinted[key] = c);
}

/* everything drawn, in draw order, with its box (game pixels) and what dragging it moves */
function hudItems() {
  const out = [];
  const A = HUD.d.anchor;
  for (const [pod, piece, name, x, y, flip] of HUD.d.preview) {
    const im = HUD.pics[name]; if (!im) continue;
    const a = A[pod], po = hudOff(pod), pc = piece ? hudOff(piece) : [0, 0];
    const X = a[0] + po[0] + x + pc[0], Y = a[1] + po[1] + y + pc[1];
    out.push({ kind: 'img', name, flip, x: X, y: Y, w: im.width, h: im.height, key: piece || pod, pod });
  }
  for (const k of ['message', 'wrongway']) {
    const [bx, by] = HUD.d.bar[k], o = hudOff(k);
    out.push({ kind: 'bar', x: bx + o[0], y: by + o[1], w: 508, h: 30, key: k, pod: null });
  }
  for (const [pod, piece, text, x, y, size] of HUD.d.text) {
    const po = pod ? hudOff(pod) : [0, 0], pc = hudOff(piece);
    out.push({ kind: 'text', text, size, x: x + po[0] + pc[0], y: y + po[1] + pc[1], key: piece, pod, center: piece === 'message' });
  }
  return out;
}

function drawHud() {
  const cv = $('#hudCanvas'); if (!cv || !HUD.d) return;
  const g = cv.getContext('2d'), s = HUD.scale;
  const [W, H] = HUD.d.screen;
  g.setTransform(1, 0, 0, 1, 0, 0);
  const bg = g.createLinearGradient(0, 0, 0, cv.height);
  bg.addColorStop(0, '#59647a'); bg.addColorStop(0.55, '#8a8f8a'); bg.addColorStop(0.56, '#4b4b4f'); bg.addColorStop(1, '#2b2b30');
  g.fillStyle = bg; g.fillRect(0, 0, cv.width, cv.height);
  g.setTransform(s, 0, 0, s, 0, 0);
  // road and safe area hints
  g.fillStyle = 'rgba(0,0,0,.18)'; g.beginPath(); g.moveTo(250, 251); g.lineTo(390, 251); g.lineTo(560, H); g.lineTo(80, H); g.fill();
  g.strokeStyle = 'rgba(255,255,255,.18)'; g.setLineDash([4, 4]); g.lineWidth = 1 / s;
  g.strokeRect(32, 24, W - 64, H - 48); g.setLineDash([]);
  const items = hudItems();
  for (const it of items) {
    if (it.kind === 'img') {
      const c = hudTinted(it.name, it.flip);
      g.globalAlpha = it.pod === 'mirror' ? 0.8 : 1;      // the mirror only shows when looking back
      if (c) g.drawImage(c, it.x, it.y);
      g.globalAlpha = 1;
    } else if (it.kind === 'bar') {
      g.globalAlpha = it.key === 'wrongway' ? 0.75 : 1;
      g.fillStyle = 'rgba(150,40,40,.55)'; g.strokeStyle = 'rgba(255,170,170,.7)';
      g.beginPath(); g.roundRect ? g.roundRect(it.x, it.y, it.w, it.h, 12) : g.rect(it.x, it.y, it.w, it.h); g.fill(); g.stroke(); g.globalAlpha = 1;
    } else {
      g.font = `bold ${it.size}px Michroma, Arial, sans-serif`; g.fillStyle = '#eef3ff';
      g.textAlign = it.center ? 'center' : 'left'; g.textBaseline = 'alphabetic';
      g.fillText(it.text, it.x, it.y);
      const m = g.measureText(it.text);
      it.w = m.width; it.h = it.size; it.bx = it.center ? it.x - it.w / 2 : it.x; it.by = it.y - it.size;
    }
  }
  g.textAlign = 'left';
  // selection outline
  const sel = HUD.sel;
  if (sel) {
    const bx = hudBounds(items, sel);
    if (bx) { g.strokeStyle = '#ffd34d'; g.lineWidth = 2 / s; g.strokeRect(bx[0] - 2, bx[1] - 2, bx[2] - bx[0] + 4, bx[3] - bx[1] + 4); }
  }
  HUD.items = items;
}
function hudBox(it) { return it.kind === 'text' ? [it.bx, it.by, it.bx + it.w, it.by + it.h] : [it.x, it.y, it.x + it.w, it.y + it.h]; }
function hudBounds(items, k) {
  let b = null;
  for (const it of items) {
    if (!(it.key === k || it.pod === k) || it.w == null) continue;
    const q = hudBox(it);
    b = b ? [Math.min(b[0], q[0]), Math.min(b[1], q[1]), Math.max(b[2], q[2]), Math.max(b[3], q[3])] : q;
  }
  return b;
}
/* what is under the cursor (game px): the topmost item, by its non-transparent pixels */
function hudHit(px, py) {
  const items = HUD.items || [];
  for (let i = items.length - 1; i >= 0; i--) {
    const it = items[i], b = hudBox(it);
    if (it.w == null || px < b[0] || py < b[1] || px >= b[2] || py >= b[3]) continue;
    if (it.kind === 'img') {
      const c = hudTinted(it.name, it.flip);
      const a = c.getContext('2d').getImageData(Math.floor(px - it.x), Math.floor(py - it.y), 1, 1).data[3];
      if (a < 40) continue;
    }
    return it;
  }
  return null;
}

function renderHud() {
  const box = $('#hudBody'); box.innerHTML = '';
  const [W, H] = HUD.d.screen;
  const cv = el('canvas', { id: 'hudCanvas', width: W * HUD.scale, height: H * HUD.scale, tabindex: 0, style: 'border-radius:6px;cursor:default;outline:none;max-width:100%' });
  const pos = e => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * (cv.width / r.width) / HUD.scale, (e.clientY - r.top) * (cv.height / r.height) / HUD.scale]; };
  cv.onpointerdown = e => {
    const [x, y] = pos(e);
    const it = hudHit(x, y);
    if (!it) { HUD.sel = null; drawHud(); renderHudSide(); return; }
    // a pod's frame, or Shift on anything of a pod, moves the whole pod
    const k = (e.shiftKey && it.pod) ? it.pod : it.key;
    HUD.sel = k; const o = hudOff(k);
    HUD.drag = { k, x, y, o: [o[0], o[1]] };
    cv.setPointerCapture(e.pointerId); cv.focus();
    drawHud(); renderHudSide();
  };
  cv.onpointermove = e => {
    const [x, y] = pos(e);
    if (HUD.drag) {
      const d = HUD.drag;
      hudSet(d.k, d.o[0] + x - d.x, d.o[1] + y - d.y);
      drawHud(); hudSideValues();
    } else {
      const it = hudHit(x, y);
      cv.style.cursor = it ? 'move' : 'default';
      cv.title = it ? ((e.shiftKey && it.pod) ? HUD_GROUP_LABEL[it.pod] : hudLabel(it.key)) + ' (Shift: the whole pod)' : '';
    }
  };
  cv.onpointerup = () => { if (HUD.drag) { HUD.drag = null; renderHudSide(); } };
  cv.onkeydown = e => {
    if (!HUD.sel) return;
    const st = e.shiftKey ? 10 : 1, o = hudOff(HUD.sel);
    const mv = { ArrowLeft: [-st, 0], ArrowRight: [st, 0], ArrowUp: [0, -st], ArrowDown: [0, st] }[e.key];
    if (!mv) return;
    e.preventDefault();
    hudSet(HUD.sel, o[0] + mv[0] * (HUD.sel === 'mirror' && Math.abs(HUD.d.anchor.mirror[0] + o[0]) >= 256 ? 2 : 1), o[1] + mv[1]);
    drawHud(); renderHudSide();
  };
  box.append(el('div', { class: 'row gap', style: 'align-items:flex-start;flex-wrap:nowrap' },
    el('div', { style: 'flex:0 1 800px;min-width:480px' }, cv, el('p', { class: 'hint' }, 'The game screen (640 × 448). Drag a piece to move it; drag a pod’s frame, or Shift+drag anything on it, to move the whole pod. Arrow keys nudge the selected piece (Shift: 10 pixels). The time and speed numbers follow their boxes.')),
    el('div', { id: 'hudSide', style: 'min-width:300px;flex:1 1 320px' })));
  drawHud(); renderHudSide();
}

function hudLabel(k) {
  if (HUD_GROUP_LABEL[k]) return HUD_GROUP_LABEL[k];
  const p = HUD.d.pieces.find(x => x.key === k);
  return p ? p.label : k;
}

function renderHudSide() {
  const side = $('#hudSide'); if (!side) return;
  side.innerHTML = '';
  const keys = ['left', 'right', ...HUD.d.pieces.filter(p => p.pod === 'left').map(p => p.key), ...HUD.d.pieces.filter(p => p.pod === 'right').map(p => p.key),
    ...HUD.d.pieces.filter(p => !p.pod).map(p => p.key), 'mirror'];
  const grid = el('div', { class: 'objgrid', style: 'grid-template-columns:1fr auto auto auto' },
    el('span', { class: 'small dim' }, 'Piece'), el('span', { class: 'small dim' }, '→ x'), el('span', { class: 'small dim' }, '↓ y'), el('span', {}));
  for (const k of keys) {
    const o = hudOff(k);
    const p = HUD.d.pieces.find(x => x.key === k);
    const indent = p && p.pod ? 'padding-left:14px' : '';
    const name = el('span', { class: 'small' + (HUD.sel === k ? '' : ''), style: indent + (HUD.sel === k ? ';color:var(--accent,#ffd34d);font-weight:bold' : '') + ';cursor:pointer',
      onclick: () => { HUD.sel = k; drawHud(); renderHudSide(); } }, hudLabel(k));
    const num = (i) => {
      const inp = el('input', { type: 'number', value: o[i], step: 1, style: 'width:62px', 'data-hk': k, 'data-hi': i });
      inp.onchange = () => { const v = hudOff(k).slice(); v[i] = +inp.value || 0; hudSet(k, v[0], v[1]); drawHud(); renderHudSide(); };
      return inp;
    };
    grid.append(name, num(0), num(1), el('button', { class: 'small', disabled: !(o[0] || o[1]), title: 'Back to the game’s place',
      onclick: () => { delete HUD.lay[k]; drawHud(); renderHudSide(); } }, '↺'));
  }
  const dirty = hudDirty();
  side.append(el('div', { class: 'wsec' }, el('h4', {}, 'Offsets from the game’s places' + (dirty ? ' (not saved)' : '')), grid,
    el('div', { class: 'row gap', style: 'margin-top:8px' },
      el('button', { class: 'primary', disabled: !dirty, onclick: saveHud }, 'Save HUD'),
      el('button', { disabled: !dirty, onclick: () => { HUD.lay = JSON.parse(HUD.saved); drawHud(); renderHudSide(); } }, 'Discard changes'),
      el('button', { disabled: !Object.keys(hudClean(HUD.lay)).length && HUD.saved === '{}', onclick: () => { HUD.lay = {}; drawHud(); renderHudSide(); } }, 'Game’s HUD')),
    el('p', { class: 'hint' }, 'Pixels on the 640 × 448 screen; the pods’ pieces move with their pod and can be moved on it as well. The pods still slide in at the start of a level. The mirror shows when you look back; its side-to-side place snaps to even steps far from the left edge. The message bar and WRONG WAY move in 2-player games too; the rest is the 1-player HUD.'),
    el('p', { class: 'hint' }, 'The pictures are the game’s (Proving Grounds 1, with your texture changes); the numbers are drawn in a stand-in font, close to where the game draws them. Saved changes go into the game when you build the disc.')));
}
function hudSideValues() {
  for (const inp of $$('#hudSide input[data-hk]')) inp.value = hudOff(inp.dataset.hk)[+inp.dataset.hi];
}

async function saveHud() {
  const r = await call('hud_set', hudClean(HUD.lay));
  if (!r || r.error) return;
  HUD.lay = JSON.parse(JSON.stringify(r.layout)); HUD.saved = JSON.stringify(r.layout);
  if (typeof uiSound === 'function') uiSound('FE_Confirm3');
  refreshState(); drawHud(); renderHudSide(); toast('HUD saved (it goes into the game when you build the disc)');
}

pageInit.hud = loadHud;
