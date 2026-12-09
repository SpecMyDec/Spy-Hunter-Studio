'use strict';
/* HUD page (hud.py, hud2d.py): where the 1-player HUD sits on the 640 x 448 game screen, how
   big it is and how it is turned. Drag a piece (health, ammo, turbo, time, speed, message bar,
   WRONG WAY, rear-view mirror), or a pod's frame to move the whole pod with everything on it;
   the mouse wheel scales the selected piece, Shift+wheel turns it. Saved to the settings; the
   game program is patched when the disc is built. */

const HUD = { d: null, lay: {}, saved: '{}', sel: null, drag: null, pics: {}, tinted: {}, scale: 1.25, hover: null, keep: true,
  edges: {}, savedEdges: '{}' };
const HUD_TINT = '#7f9cf0';
const HUD_GROUP_LABEL = { left: 'Left pod (everything on it)', right: 'Right pod (everything on it)', mirror: 'Rear-view mirror' };

async function loadHud() {
  const box = $('#hudBody');
  box.innerHTML = '<p class="dim">Reading the HUD pictures…</p>';
  const r = await call('hud_get');
  if (!r || r.error) { box.innerHTML = '<p class="dim">Could not read the HUD.</p>'; return; }
  HUD.d = r; HUD.lay = JSON.parse(JSON.stringify(r.layout)); HUD.saved = JSON.stringify(r.layout);
  HUD.edges = { ...(r.edges || {}) }; HUD.savedEdges = JSON.stringify(HUD.edges);
  HUD.pics = {}; HUD.tinted = {};
  await Promise.all(Object.entries(r.pictures).map(([n, url]) => new Promise(res => {
    const im = new Image(); im.onload = () => { HUD.pics[n] = im; res(); }; im.onerror = res; im.src = url;
  })));
  renderHud();
}

/* a piece's entry: [dx, dy] or [dx, dy, sx, sy, rot] */
const hudOff = k => { const v = HUD.lay[k] || [0, 0]; return [v[0], v[1]]; };
const hudXf = k => { const v = HUD.lay[k]; return v && v.length >= 5 ? [v[2], v[3], v[4]] : [1, 1, 0]; };
const hudDirty = () => JSON.stringify(hudClean(HUD.lay)) !== HUD.saved || JSON.stringify(HUD.edges) !== HUD.savedEdges;
/* wider screens (Build page screen shape): what a piece keeps its distance to (hud.py
   edge_of): its own choice, else Auto = the edge (or the centre) nearest its middle */
const HUD_EDGE_NAME = { left: 'Left edge', centre: 'Centre', right: 'Right edge' };
function hudCentreX(k) {
  const d = HUD.d, z = [0, 0];
  if (k === 'left' || k === 'right') return d.anchor[k][0] + hudOff(k)[0] + d.pod_pivot[0];
  if (k === 'mirror') return d.anchor.mirror[0] + hudOff('mirror')[0] + 128;
  const p = d.pieces.find(x => x.key === k);
  if (!p.pod) return d.bar_pivot[k][0] + hudOff(k)[0];
  const psx = hudXf(p.pod)[0];
  const pivot = d.anchor[p.pod][0] + hudOff(p.pod)[0] + d.pod_pivot[0];
  return pivot + (d.centres[k][0] + hudOff(k)[0] - d.pod_pivot[0]) * psx;
}
function hudEdge(k) {
  if (HUD.edges[k]) return HUD.edges[k];
  const c = hudCentreX(k);
  return c < 640 / 3 ? 'left' : c > 640 * 2 / 3 ? 'right' : 'centre';
}
function hudEdgeRow(k) {
  const sel = el('select', { title: 'With a widescreen shape (Build page) the HUD is narrowed to fit; this is what the piece keeps its distance to, so pieces at the sides go out to the screen edges' });
  const auto = (() => { const v = HUD.edges[k]; delete HUD.edges[k]; const a = hudEdge(k); if (v) HUD.edges[k] = v; return a; })();
  sel.append(el('option', { value: '' }, `Auto (${HUD_EDGE_NAME[auto]})`));
  for (const e of ['left', 'centre', 'right']) sel.append(el('option', { value: e }, HUD_EDGE_NAME[e]));
  sel.value = HUD.edges[k] || '';
  sel.onchange = () => { if (sel.value) HUD.edges[k] = sel.value; else delete HUD.edges[k]; renderHudSide(); };
  return el('div', { class: 'row gap', style: 'align-items:center;margin-top:6px' },
    el('span', { class: 'small', style: 'width:64px' }, 'Wide screen'), el('span', { class: 'small dim' }, 'keep to'), sel);
}
function hudClean(lay) {
  const o = {};
  for (const [k, v] of Object.entries(lay)) {
    const t = v.length >= 5 && (v[2] !== 1 || v[3] !== 1 || v[4] !== 0);
    if (t) o[k] = [v[0], v[1], v[2], v[3], v[4]];
    else if (v[0] || v[1]) o[k] = [v[0], v[1]];
  }
  return o;
}
/* the mirror's x is kept as a float the game loads in one instruction: near values only */
function hudMirrorX(x) { let s = 1; while (Math.abs(x) > 256 * s) s *= 2; return Math.round(x / s) * s; }
function hudSet(k, dx, dy) {
  const lim = HUD.d.limit;
  dx = Math.max(-lim, Math.min(lim, Math.round(dx))); dy = Math.max(-lim, Math.min(lim, Math.round(dy)));
  if (k === 'mirror') { const mx = HUD.d.anchor.mirror[0]; dx = hudMirrorX(mx + dx) - mx; dy = Math.max(dy, -90); }
  const [sx, sy, rot] = hudXf(k);
  HUD.lay[k] = (sx !== 1 || sy !== 1 || rot !== 0) ? [dx, dy, sx, sy, rot] : [dx, dy];
}
function hudSetXf(k, sx, sy, rot) {
  if (k === 'mirror') return;
  const [lo, hi] = HUD.d.scale_range;
  const cl = v => Math.max(lo, Math.min(hi, Math.round(v * 1000) / 1000));
  rot = Math.round((((rot + 180) % 360 + 360) % 360 - 180) * 10) / 10;
  const [dx, dy] = hudOff(k);
  HUD.lay[k] = [dx, dy, cl(sx), cl(sy), rot];
}

/* 2x3 affines like hud.py: scale then rotate (clockwise, y down) about p */
function hudM(p, sx, sy, rot) {
  const c = Math.cos(rot * Math.PI / 180), s = Math.sin(rot * Math.PI / 180);
  const a = c * sx, b = -s * sy, d = s * sx, e = c * sy;
  return [a, b, p[0] - a * p[0] - b * p[1], d, e, p[1] - d * p[0] - e * p[1]];
}
function hudMul(m, n) {
  return [m[0] * n[0] + m[1] * n[3], m[0] * n[1] + m[1] * n[4], m[0] * n[2] + m[1] * n[5] + m[2],
    m[3] * n[0] + m[4] * n[3], m[3] * n[1] + m[4] * n[4], m[3] * n[2] + m[4] * n[5] + m[5]];
}
const hudApply = (m, x, y) => [m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5]];
function hudInv(m) {
  const det = m[0] * m[4] - m[1] * m[3];
  const a = m[4] / det, b = -m[1] / det, d = -m[3] / det, e = m[0] / det;
  return [a, b, -(a * m[2] + b * m[5]), d, e, -(d * m[2] + e * m[5])];
}
const HUD_I = [1, 0, 0, 0, 1, 0];
function hudPodM(pod) {
  if (pod !== 'left' && pod !== 'right') return HUD_I;
  const a = HUD.d.anchor[pod], o = hudOff(pod), [sx, sy, rot] = hudXf(pod), pp = HUD.d.pod_pivot;
  return hudM([a[0] + o[0] + pp[0], a[1] + o[1] + pp[1]], sx, sy, rot);
}
/* the whole transform of a piece (its pod's, then its own) and the text scale */
function hudPieceM(k) {
  const p = HUD.d.pieces.find(x => x.key === k);
  if (!p) return { m: hudPodM(k), ts: hudXf(k).slice(0, 2) };
  const [sx, sy, rot] = hudXf(k), o = hudOff(k);
  if (p.pod) {
    const a = HUD.d.anchor[p.pod], po = hudOff(p.pod), c = HUD.d.centres[k], [psx, psy] = hudXf(p.pod);
    const m = hudMul(hudPodM(p.pod), hudM([a[0] + po[0] + c[0] + o[0], a[1] + po[1] + c[1] + o[1]], sx, sy, rot));
    return { m, ts: [psx * sx, psy * sy] };
  }
  const bp = HUD.d.bar_pivot[k];
  return { m: hudM([bp[0] + o[0], bp[1] + o[1]], sx, sy, rot), ts: [sx, sy] };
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

/* everything drawn, in draw order: its untransformed box (game pixels), its transform and
   what dragging it moves */
function hudItems() {
  const out = [];
  const A = HUD.d.anchor;
  for (const [pod, piece, name, x, y, flip] of HUD.d.preview) {
    const im = HUD.pics[name]; if (!im) continue;
    const a = A[pod], po = hudOff(pod), pc = piece ? hudOff(piece) : [0, 0];
    const X = a[0] + po[0] + x + pc[0], Y = a[1] + po[1] + y + pc[1];
    const m = piece ? hudPieceM(piece).m : hudPodM(pod);
    out.push({ kind: 'img', name, flip, x: X, y: Y, w: im.width, h: im.height, key: piece || pod, pod, m });
  }
  for (const k of ['message', 'wrongway']) {
    const [bx, by] = HUD.d.bar[k], o = hudOff(k);
    out.push({ kind: 'bar', x: bx + o[0], y: by + o[1], w: 508, h: 30, key: k, pod: null, m: hudPieceM(k).m });
  }
  for (const [pod, piece, text, x, y, size] of HUD.d.text) {
    const po = pod ? hudOff(pod) : [0, 0], pc = hudOff(piece), t = hudPieceM(piece);
    out.push({ kind: 'text', text, size, x: x + po[0] + pc[0], y: y + po[1] + pc[1], key: piece, pod, center: piece === 'message', m: t.m, ts: t.ts });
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
  const withM = m => g.setTransform(s * m[0], s * m[3], s * m[1], s * m[4], s * m[2], s * m[5]);
  for (const it of items) {
    if (it.kind === 'img') {
      const c = hudTinted(it.name, it.flip);
      withM(it.m);
      g.globalAlpha = it.pod === 'mirror' ? 0.8 : 1;      // the mirror only shows when looking back
      if (c) g.drawImage(c, it.x, it.y);
      g.globalAlpha = 1;
    } else if (it.kind === 'bar') {
      withM(it.m);
      g.globalAlpha = it.key === 'wrongway' ? 0.75 : 1;
      g.fillStyle = 'rgba(150,40,40,.55)'; g.strokeStyle = 'rgba(255,170,170,.7)'; g.lineWidth = 1;
      g.beginPath(); g.roundRect ? g.roundRect(it.x, it.y, it.w, it.h, 12) : g.rect(it.x, it.y, it.w, it.h); g.fill(); g.stroke(); g.globalAlpha = 1;
    } else {
      // the game cannot turn letters: the text stays upright, scaled, at its turned place
      const [ax, ay] = hudApply(it.m, it.x, it.y);
      g.setTransform(s * it.ts[0], 0, 0, s * it.ts[1], s * ax, s * ay);
      g.font = `bold ${it.size}px Michroma, Arial, sans-serif`; g.fillStyle = '#eef3ff';
      g.textAlign = it.center ? 'center' : 'left'; g.textBaseline = 'alphabetic';
      g.fillText(it.text, 0, 0);
      const w = g.measureText(it.text).width;
      // its box in the item's own space (inverse of its transform at the anchor)
      it.w = w * it.ts[0]; it.h = it.size * it.ts[1];
      it.bx = (it.center ? ax - it.w / 2 : ax); it.by = ay - it.h;
      it.screen = true;
    }
  }
  g.setTransform(s, 0, 0, s, 0, 0);
  g.textAlign = 'left';
  // selection outline (turned with the piece)
  const sel = HUD.sel;
  if (sel) {
    g.strokeStyle = '#ffd34d'; g.lineWidth = 2 / s;
    for (const poly of hudOutline(items, sel)) {
      g.beginPath(); poly.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); g.closePath(); g.stroke();
    }
  }
  HUD.items = items;
}
function hudBox(it) { return it.kind === 'text' ? [it.bx, it.by, it.bx + it.w, it.by + it.h] : [it.x, it.y, it.x + it.w, it.y + it.h]; }
/* the selection's outline: its pieces' box in their own (turned) space */
function hudOutline(items, k) {
  let b = null, m = null;
  for (const it of items) {
    if (!(it.key === k || it.pod === k) || it.w == null || it.kind === 'text') continue;
    const q = hudBox(it);
    b = b ? [Math.min(b[0], q[0]), Math.min(b[1], q[1]), Math.max(b[2], q[2]), Math.max(b[3], q[3])] : q;
    m = it.pod === k ? hudPodM(k) : hudPieceM(k).m;
  }
  if (!b) return [];
  const pad = 2;
  return [[[b[0] - pad, b[1] - pad], [b[2] + pad, b[1] - pad], [b[2] + pad, b[3] + pad], [b[0] - pad, b[3] + pad]].map(([x, y]) => hudApply(m, x, y))];
}
/* what is under the cursor (game px): the topmost item, by its non-transparent pixels */
function hudHit(px, py) {
  const items = HUD.items || [];
  for (let i = items.length - 1; i >= 0; i--) {
    const it = items[i];
    if (it.w == null) continue;
    let [x, y] = [px, py];
    if (!it.screen) [x, y] = hudApply(hudInv(it.m), px, py);
    const b = hudBox(it);
    if (x < b[0] || y < b[1] || x >= b[2] || y >= b[3]) continue;
    if (it.kind === 'img') {
      const c = hudTinted(it.name, it.flip);
      const a = c.getContext('2d').getImageData(Math.floor(x - it.x), Math.floor(y - it.y), 1, 1).data[3];
      if (a < 40) continue;
    }
    return it;
  }
  return null;
}

function hudNudgeXf(k, dScale, dRot) {
  if (!k || k === 'mirror') return;
  const [sx, sy, rot] = hudXf(k);
  hudSetXf(k, sx * dScale, sy * dScale, rot + dRot);
  drawHud(); renderHudSide();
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
  cv.onwheel = e => {
    if (!HUD.sel || HUD.sel === 'mirror') return;
    e.preventDefault();
    const up = e.deltaY < 0;
    if (e.shiftKey) hudNudgeXf(HUD.sel, 1, up ? -5 : 5);
    else hudNudgeXf(HUD.sel, up ? 1.05 : 1 / 1.05, 0);
  };
  cv.onkeydown = e => {
    if (!HUD.sel) return;
    if (e.key === '[' || e.key === ']') { e.preventDefault(); hudNudgeXf(HUD.sel, 1, (e.key === '[' ? -1 : 1) * (e.shiftKey ? 1 : 5)); return; }
    if (e.key === '+' || e.key === '=' || e.key === '-' || e.key === '_') { e.preventDefault(); hudNudgeXf(HUD.sel, (e.key === '-' || e.key === '_') ? 1 / 1.05 : 1.05, 0); return; }
    const st = e.shiftKey ? 10 : 1, o = hudOff(HUD.sel);
    const mv = { ArrowLeft: [-st, 0], ArrowRight: [st, 0], ArrowUp: [0, -st], ArrowDown: [0, st] }[e.key];
    if (!mv) return;
    e.preventDefault();
    hudSet(HUD.sel, o[0] + mv[0] * (HUD.sel === 'mirror' && Math.abs(HUD.d.anchor.mirror[0] + o[0]) >= 256 ? 2 : 1), o[1] + mv[1]);
    drawHud(); renderHudSide();
  };
  box.append(el('div', { class: 'row gap', style: 'align-items:flex-start;flex-wrap:nowrap' },
    el('div', { style: 'flex:0 1 800px;min-width:480px' }, cv, el('p', { class: 'hint' }, 'The game screen (640 × 448). Drag a piece to move it; drag a pod’s frame, or Shift+drag anything on it, to move the whole pod. Mouse wheel over the screen scales the selected piece, Shift+wheel turns it ([ and ] turn, + and − scale, arrow keys nudge; Shift: bigger steps). The time and speed numbers follow their boxes.')),
    el('div', { id: 'hudSide', style: 'min-width:300px;flex:1 1 320px' })));
  drawHud(); renderHudSide();
}

function hudLabel(k) {
  if (HUD_GROUP_LABEL[k]) return HUD_GROUP_LABEL[k];
  const p = HUD.d.pieces.find(x => x.key === k);
  return p ? p.label : k;
}

/* scale / turn of the selected piece */
function hudXfPanel() {
  const k = HUD.sel;
  if (!k) return el('p', { class: 'small dim' }, 'Click a piece to scale or turn it.');
  if (k === 'mirror') return el('div', { class: 'wsec' }, el('h4', {}, 'Rear-view mirror'),
    el('p', { class: 'small dim' }, 'The mirror can only be moved: its 3D picture is a fixed, upright rectangle in the game.'), hudEdgeRow(k));
  const [sx, sy, rot] = hudXf(k);
  const pct = v => Math.round(v * 1000) / 10;
  const num = (val, min, max, step, onset, w = 58) => {
    const inp = el('input', { type: 'number', value: val, min, max, step, style: `width:${w}px` });
    inp.onchange = () => { onset(+inp.value); drawHud(); renderHudSide(); };
    return inp;
  };
  const [lo, hi] = HUD.d.scale_range;
  const keep = el('input', { type: 'checkbox' }); keep.checked = HUD.keep;
  keep.onchange = () => { HUD.keep = keep.checked; };
  const sxI = num(pct(sx), lo * 100, hi * 100, 5, v => { const f = v / 100; hudSetXf(k, f, HUD.keep ? sy * f / sx : sy, rot); });
  const syI = num(pct(sy), lo * 100, hi * 100, 5, v => { const f = v / 100; hudSetXf(k, HUD.keep ? sx * f / sy : sx, f, rot); });
  const rI = num(rot, -180, 180, 1, v => hudSetXf(k, sx, sy, v));
  const hasText = ['time', 'speed', 'message', 'wrongway', 'left', 'right'].includes(k);
  return el('div', { class: 'wsec' }, el('h4', {}, hudLabel(k)),
    el('div', { class: 'row gap', style: 'align-items:center;flex-wrap:wrap' },
      el('span', { class: 'small', style: 'width:64px' }, 'Width'), sxI, el('span', { class: 'small dim' }, '%'),
      el('span', { class: 'small', style: 'width:52px;margin-left:8px' }, 'Height'), syI, el('span', { class: 'small dim' }, '%')),
    el('div', { class: 'row gap', style: 'align-items:center;margin-top:4px' },
      el('label', { class: 'row gap small' }, keep, 'Keep its shape')),
    el('div', { class: 'row gap', style: 'align-items:center;margin-top:4px' },
      el('span', { class: 'small', style: 'width:64px' }, 'Turn'), rI, el('span', { class: 'small dim' }, '° clockwise'),
      el('button', { class: 'small', disabled: sx === 1 && sy === 1 && rot === 0, onclick: () => { hudSetXf(k, 1, 1, 0); hudSet(k, ...hudOff(k)); drawHud(); renderHudSide(); } }, 'Normal size and turn')),
    hudEdgeRow(k),
    hasText && rot ? el('p', { class: 'hint' }, 'The game cannot turn letters: the numbers and words stay upright and move with the piece.') : null);
}

function renderHudSide() {
  const side = $('#hudSide'); if (!side) return;
  side.innerHTML = '';
  side.append(hudXfPanel());
  const keys = ['left', 'right', ...HUD.d.pieces.filter(p => p.pod === 'left').map(p => p.key), ...HUD.d.pieces.filter(p => p.pod === 'right').map(p => p.key),
    ...HUD.d.pieces.filter(p => !p.pod).map(p => p.key), 'mirror'];
  const grid = el('div', { class: 'objgrid', style: 'grid-template-columns:1fr auto auto auto' },
    el('span', { class: 'small dim' }, 'Piece'), el('span', { class: 'small dim' }, '→ x'), el('span', { class: 'small dim' }, '↓ y'), el('span', {}));
  for (const k of keys) {
    const o = hudOff(k), [sx, sy, rot] = hudXf(k);
    const p = HUD.d.pieces.find(x => x.key === k);
    const indent = p && p.pod ? 'padding-left:14px' : '';
    const xfTag = (sx !== 1 || sy !== 1 || rot) ? el('span', { class: 'dim', style: 'margin-left:6px;font-weight:normal' },
      (sx === sy ? `${Math.round(sx * 100)}%` : `${Math.round(sx * 100)}×${Math.round(sy * 100)}%`) + (rot ? ` ${rot}°` : '')) : null;
    const name = el('span', { class: 'small', style: indent + (HUD.sel === k ? ';color:var(--accent,#ffd34d);font-weight:bold' : '') + ';cursor:pointer',
      onclick: () => { HUD.sel = k; drawHud(); renderHudSide(); } }, hudLabel(k), xfTag,
      el('span', { class: 'dim', style: 'margin-left:6px;font-weight:normal', title: 'What it keeps its distance to on a wide screen' + (HUD.edges[k] ? '' : ' (Auto)') },
        { left: '⇤', centre: '↔', right: '⇥' }[hudEdge(k)]));
    const num = (i) => {
      const inp = el('input', { type: 'number', value: o[i], step: 1, style: 'width:62px', 'data-hk': k, 'data-hi': i });
      inp.onchange = () => { const v = hudOff(k).slice(); v[i] = +inp.value || 0; hudSet(k, v[0], v[1]); drawHud(); renderHudSide(); };
      return inp;
    };
    grid.append(name, num(0), num(1), el('button', { class: 'small', disabled: !(o[0] || o[1] || sx !== 1 || sy !== 1 || rot), title: 'Back to the game’s place, size and turn',
      onclick: () => { delete HUD.lay[k]; drawHud(); renderHudSide(); } }, '↺'));
  }
  const dirty = hudDirty();
  side.append(el('div', { class: 'wsec' }, el('h4', {}, 'Changes from the game’s HUD' + (dirty ? ' (not saved)' : '')), grid,
    el('div', { class: 'row gap', style: 'margin-top:8px' },
      el('button', { class: 'primary', disabled: !dirty, onclick: saveHud }, 'Save HUD'),
      el('button', { disabled: !dirty, onclick: () => { HUD.lay = JSON.parse(HUD.saved); HUD.edges = JSON.parse(HUD.savedEdges); drawHud(); renderHudSide(); } }, 'Discard changes'),
      el('button', { disabled: !Object.keys(hudClean(HUD.lay)).length && HUD.saved === '{}' && !Object.keys(HUD.edges).length, onclick: () => { HUD.lay = {}; HUD.edges = {}; drawHud(); renderHudSide(); } }, 'Game’s HUD')),
    el('p', { class: 'hint' }, 'Pixels on the 640 × 448 screen; the pods’ pieces move, scale and turn with their pod and can be changed on it as well. The pods still slide in at the start of a level. The mirror shows when you look back; it can only be moved (its side-to-side place snaps to even steps far from the left edge). The message bar and WRONG WAY move in 2-player games too (their size and turn are 1-player only); the rest is the 1-player HUD.'),
    el('p', { class: 'hint' }, 'The pictures are the game’s (Proving Grounds 1, with your texture changes); the numbers are drawn in a stand-in font, close to where the game draws them. Saved changes go into the game when you build the disc. With a widescreen shape (Build page) the HUD keeps this look, narrowed to fit: each piece keeps its distance to the screen edge or the centre (⇤ left edge, ↔ centre, ⇥ right edge; Auto picks the one nearest it; pick another under Wide screen for the selected piece). With Satcom’s screen shape set PCSX2’s Aspect Ratio to Stretch (PCSX2’s own widescreen patch only works on the unmodded game).')));
}
function hudSideValues() {
  for (const inp of $$('#hudSide input[data-hk]')) inp.value = hudOff(inp.dataset.hk)[+inp.dataset.hi];
}

async function saveHud() {
  const r = await call('hud_set', hudClean(HUD.lay), HUD.edges);
  if (!r || r.error) return;
  HUD.lay = JSON.parse(JSON.stringify(r.layout)); HUD.saved = JSON.stringify(r.layout);
  HUD.edges = { ...(r.edges || {}) }; HUD.savedEdges = JSON.stringify(HUD.edges);
  if (typeof uiSound === 'function') uiSound('FE_Confirm3');
  refreshState(); drawHud(); renderHudSide(); toast('HUD saved (it goes into the game when you build the disc)');
}

pageInit.hud = loadHud;
