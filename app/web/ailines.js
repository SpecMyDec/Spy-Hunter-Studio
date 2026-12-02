/* Spy Hunter Studio - AI driving lines editor (3D view, Click picks: AI lines).

   The level's .AI road graph: segments (ShTrackNodeN) in a chain, each with one or more
   lanes (the lines the AI drives along) and road edges; links say which segment follows
   which. Editing works on a few handles per line, not on the game's many points: the
   line is rebuilt as a smooth curve through the handles, sampled more densely on bends
   and dropped onto the road surface.

   Mouse: click a line to select its segment; drag a handle along the ground; Ctrl+click
   on the selected line adds a handle; Shift+click carries the selected line on from its
   nearer end; Del removes the active handle. Draw: click along
   the road, Enter (or Finish) ends. Ctrl+Z / Ctrl+Y undo / redo; Save writes the file. */
import * as THREE from 'three';

const TYPES = [[1, 'Road'], [2, 'Road (2)'], [3, 'Road (3)'], [4, 'Water'], [5, 'Water (2)'], [6, 'Water (3)'], [7, 'Traffic jam'], [0, 'None (0)']];
const COLORS = { road: 0x3d7bff, water: 0x22d0e8, jam: 0xff9a2e, sel: 0xffe14a, next: 0x45e07a, prev: 0xff5a7a, bank: 0x9a9aa8 };
const LINK_DIST = 40;           // a drawn road starting/ending this close to a segment end links to it
const typeColor = t => t >= 4 && t <= 6 ? COLORS.water : t === 7 ? COLORS.jam : COLORS.road;
const clone = o => JSON.parse(JSON.stringify(o));

export function createAI(ctx) {
  const { V, ray, setRay, raycastWorld, groundZ, renderWorldTab, focusOn } = ctx;
  const A = {
    data: null, code: null, sel: -1, lane: 0, handles: null, active: -1,
    drawing: null, undo: [], redo: [], dirty: false, showBank: false, linking: false, handover: null,
    drag: null, opts: { width: 12, type: 1, loop: false, spacing: 30 },
    group: new THREE.Group(),
  };
  const hGeo = new THREE.SphereGeometry(1, 12, 8);
  const hMat = new THREE.MeshBasicMaterial({ color: 0xffffff, depthTest: false });
  const hMatA = new THREE.MeshBasicMaterial({ color: 0xff8030, depthTest: false });

  /* ------------------------------------------------------------ geometry helpers */
  function catmull(P, step = 1) {
    // a smooth curve through the handles (centripetal-ish uniform Catmull-Rom), ~step apart
    if (P.length < 2) return P.map(p => [...p]);
    const out = [];
    for (let i = 0; i < P.length - 1; i++) {
      const p0 = P[Math.max(0, i - 1)], p1 = P[i], p2 = P[i + 1], p3 = P[Math.min(P.length - 1, i + 2)];
      const L = Math.hypot(p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]);
      const n = Math.max(1, Math.ceil(L / step));
      for (let k = 0; k < n; k++) {
        const t = k / n, t2 = t * t, t3 = t2 * t;
        out.push([0, 1, 2].map(j => 0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2 + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3)));
      }
    }
    out.push([...P[P.length - 1]]);
    return out;
  }
  function sampleLine(handles) {
    // the game's points: denser where the line bends (a point when it has turned 6
    // degrees, at least 6 units on, or gone `spacing` units), each dropped onto the road
    const C = catmull(handles, 1);
    if (C.length < 2) return C;
    const out = [C[0]];
    let lastDir = null, run = 0;
    for (let i = 1; i < C.length; i++) {
      const a = C[i - 1], b = C[i];
      run += Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
      const d = Math.atan2(b[1] - a[1], b[0] - a[0]);
      if (lastDir === null) lastDir = d;
      let turn = Math.abs(d - lastDir); if (turn > Math.PI) turn = 2 * Math.PI - turn;
      if (i === C.length - 1 || run >= A.opts.spacing || (turn > 0.105 && run >= 6)) {
        out.push(b); run = 0; lastDir = d;
      }
    }
    return out.map(p => { const z = groundZ(p[0], p[1], p[2]); return [p[0], p[1], z === null ? p[2] : z]; });
  }
  function simplify(P, tol = 1.0) {
    // Ramer-Douglas-Peucker on xy+z, ends kept; then no gap over 120 units
    if (P.length <= 2) return P.map(p => [...p]);
    const keep = new Array(P.length).fill(false); keep[0] = keep[P.length - 1] = true;
    const stack = [[0, P.length - 1]];
    while (stack.length) {
      const [s, e] = stack.pop();
      let best = -1, bd = tol;
      const a = P[s], b = P[e];
      const ab = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], L2 = ab[0] ** 2 + ab[1] ** 2 + ab[2] ** 2 || 1e-9;
      for (let i = s + 1; i < e; i++) {
        const p = P[i];
        let t = ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1] + (p[2] - a[2]) * ab[2]) / L2;
        t = Math.max(0, Math.min(1, t));
        const d = Math.hypot(p[0] - a[0] - t * ab[0], p[1] - a[1] - t * ab[1], p[2] - a[2] - t * ab[2]);
        if (d > bd) { bd = d; best = i; }
      }
      if (best > 0) { keep[best] = true; stack.push([s, best], [best, e]); }
    }
    const out = [];
    for (let i = 0; i < P.length; i++) {
      if (!keep[i]) continue;
      if (out.length) {
        const q = out[out.length - 1], p = P[i];
        const L = Math.hypot(p[0] - q[0], p[1] - q[1]);
        const n = Math.floor(L / 120);
        for (let k = 1; k <= n; k++) out.push([0, 1, 2].map(j => q[j] + (p[j] - q[j]) * k / (n + 1)));
      }
      out.push([...P[i]]);
    }
    return out;
  }
  function spaced(P, minGap) {
    // drop handles closer than minGap to the last kept one (the ends stay)
    if (P.length <= 2) return P;
    const out = [P[0]];
    for (let i = 1; i < P.length - 1; i++) {
      const q = out[out.length - 1];
      if (Math.hypot(P[i][0] - q[0], P[i][1] - q[1], P[i][2] - q[2]) >= minGap) out.push(P[i]);
    }
    const last = P[P.length - 1], q = out[out.length - 1];
    if (out.length > 1 && Math.hypot(last[0] - q[0], last[1] - q[1]) < minGap / 2) out.pop();
    out.push(last);
    return out;
  }
  function edgesOf(points, width) {
    const h = width / 2, out = [];
    for (let i = 0; i < points.length; i++) {
      const a = points[i], b = points[Math.min(points.length - 1, i + 1)], c = points[Math.max(0, i - 1)];
      let dx = b[0] - a[0], dy = b[1] - a[1];
      if (i === points.length - 1) { dx = a[0] - c[0]; dy = a[1] - c[1]; }
      const n = Math.hypot(dx, dy) || 1;
      const lx = -dy / n * h, ly = dx / n * h;
      out.push([a[0] + lx, a[1] + ly, a[2], a[0] - lx, a[1] - ly, a[2]]);
    }
    return out;
  }
  const segs = () => (A.data ? A.data.segments : []);
  const selSeg = () => segs()[A.sel] || null;
  function nextName() {
    let n = 0;
    for (const s of segs()) n = Math.max(n, +(s.name.match(/(\d+)$/) || [0, 0])[1]);
    return `ShTrackNode${n + 1}`;
  }

  /* ------------------------------------------------------------ state */
  function snapshot() {
    A.undo.push(JSON.stringify({ s: A.data.segments, sel: A.sel }));
    if (A.undo.length > 60) A.undo.shift();
    A.redo = [];
  }
  function restore(from, to) {
    if (!from.length) return;
    to.push(JSON.stringify({ s: A.data.segments, sel: A.sel }));
    const st = JSON.parse(from.pop());
    A.data.segments = st.s; A.sel = st.sel; A.dirty = true;
    loadHandles(); build(); renderWorldTab();
  }
  function loadHandles() {
    const s = selSeg();
    A.active = -1;
    if (!s) { A.handles = null; return; }
    A.lane = Math.min(A.lane, s.lanes.length - 1);
    A.handles = s._handles && s._handles[A.lane] ? clone(s._handles[A.lane]) : spaced(simplify(s.lanes[A.lane].points, 2.5), 15);
  }
  function applyHandles() {
    // the selected lane rebuilt from its handles
    const s = selSeg(); if (!s || !A.handles) return;
    s._handles = s._handles || {};
    s._handles[A.lane] = clone(A.handles);
    s.lanes[A.lane].points = A.handles.length >= 2 ? sampleLine(A.handles) : clone(A.handles);
    s.changed = true;
    if (s.lanes.length === 1) s.rebound = true;
    s.bounds = edgesOf(s.lanes[0].points, s.width);
    A.dirty = true;
  }

  async function selectByName(code, name) {
    await load(code);
    for (let k = 0; k < 100 && !A.data; k++) await new Promise(r => setTimeout(r, 100));
    const i = segs().findIndex(s => s.name === name);
    if (i < 0) return;
    A.sel = i; A.lane = 0; loadHandles(); build(); renderWorldTab();
    const P = segs()[i].lanes[0].points, c = P[Math.floor(P.length / 2)];
    if (c) focusOn(new THREE.Vector3(c[0], c[1], c[2]), 250);
  }
  async function load(code, force = false) {
    if (A.code === code && (A.data || A.loading) && !force) { while (A.loading) await new Promise(r => setTimeout(r, 50)); return; }
    A.loading = true;
    try { await load0(code); } finally { A.loading = false; }
  }
  async function load0(code) {
    A.code = code; A.data = null; A.sel = -1; A.undo = []; A.redo = []; A.dirty = false; A.drawing = null;
    const r = await call('ai_lines', code);
    if (!r || r.error) { build(); renderWorldTab(); return; }
    A.data = r;
    build(); renderWorldTab();
  }

  /* ------------------------------------------------------------ drawing the graph */
  function lineObj(points, color, opacity = 0.95, lift = 0.6) {
    const g = new THREE.BufferGeometry().setFromPoints(points.map(p => new THREE.Vector3(p[0], p[1], p[2] + lift)));
    const l = new THREE.Line(g, new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthTest: false }));
    l.renderOrder = 3;
    return l;
  }
  function arrows(points, color, every = 60, size = 4) {
    // little V marks along a line, pointing the way it runs
    const v = [];
    let acc = every / 2;
    for (let i = 1; i < points.length; i++) {
      const a = points[i - 1], b = points[i];
      const L = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
      if (L < 1e-6) continue;
      const ux = (b[0] - a[0]) / L, uy = (b[1] - a[1]) / L;
      for (let t = acc; t < L; t += every) {
        const x = a[0] + (b[0] - a[0]) * t / L, y = a[1] + (b[1] - a[1]) * t / L, z = a[2] + (b[2] - a[2]) * t / L + 0.6;
        const bx = x - ux * size, by = y - uy * size;
        v.push(x, y, z, bx - uy * size * 0.6, by + ux * size * 0.6, z, x, y, z, bx + uy * size * 0.6, by - ux * size * 0.6, z);
      }
      acc = (acc - L) % every; if (acc < 0) acc += every;
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(v, 3));
    const l = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color, depthTest: false, transparent: true, opacity: 0.95 }));
    l.renderOrder = 3;
    return l;
  }
  function dispose() {
    for (const c of [...A.group.children]) {
      A.group.remove(c);
      c.traverse(o => { if (o.geometry && o.geometry !== hGeo) o.geometry.dispose(); if (o.material && o.material !== hMat && o.material !== hMatA) o.material.dispose(); });
    }
  }
  function build() {
    dispose();
    if (!A.data) return;
    const s0 = selSeg();
    const nextOf = new Set(s0 ? s0.next : []);
    const prevOf = new Set(s0 ? segs().filter(s => s.next.includes(s0.name)).map(s => s.name) : []);
    segs().forEach((s, i) => {
      const col = i === A.sel ? COLORS.sel : nextOf.has(s.name) ? COLORS.next : prevOf.has(s.name) ? COLORS.prev : typeColor(s.type);
      s.lanes.forEach((ln, k) => {
        if (ln.points.length < 2) return;
        const l = lineObj(ln.points, col, i === A.sel && k !== A.lane ? 0.6 : 0.95);
        l.userData = { seg: i, lane: k };
        A.group.add(l);
        A.group.add(arrows(ln.points, col, i === A.sel ? 25 : 70, i === A.sel ? 3 : 4));
      });
    });
    if (A.showBank) for (const b of A.data.bank || []) if (b.length > 1) A.group.add(lineObj(b, COLORS.bank, 0.5));
    if (s0) {
      // road edges and links of the selected segment
      const E = s0.bounds || [];
      if (E.length > 1) {
        A.group.add(lineObj(E.map(e => e.slice(0, 3)), 0xffffff, 0.55, 0.4));
        A.group.add(lineObj(E.map(e => e.slice(3, 6)), 0xffffff, 0.55, 0.4));
      }
      const end = s0.lanes[0].points[s0.lanes[0].points.length - 1];
      for (const n of s0.next) {
        const t = segs().find(s => s.name === n); if (!t) continue;
        A.group.add(lineObj([end, t.lanes[0].points[0]], COLORS.next, 0.9, 1.2));
      }
      // handles
      (A.handles || []).forEach((p, j) => {
        const m = new THREE.Mesh(hGeo, j === A.active ? hMatA : hMat);
        m.position.set(p[0], p[1], p[2] + 0.8); m.renderOrder = 4; m.userData = { handle: j };
        A.group.add(m);
      });
      scaleHandles();
    }
    if (A.drawing) {
      const P = A.drawing.pts;
      if (P.length > 1) A.group.add(lineObj(catmull(P, 2), COLORS.sel, 1, 0.8));
      P.forEach((p, j) => { const m = new THREE.Mesh(hGeo, hMatA); m.position.set(p[0], p[1], p[2] + 0.8); m.renderOrder = 4; A.group.add(m); });
      scaleHandles();
    }
  }
  function scaleHandles() {
    const d = V.camera.position.distanceTo(V.controls.target);
    const r = Math.max(0.15, d * 0.00225);          // a quarter of the first versions' size
    for (const c of A.group.children) if (c.isMesh) c.scale.setScalar(r);
  }

  /* ------------------------------------------------------------ mouse */
  function hitHandle(e) {
    setRay(e);
    const hs = A.group.children.filter(c => c.isMesh && c.userData.handle !== undefined);
    const h = ray.intersectObjects(hs, false)[0];
    return h ? h.object.userData.handle : -1;
  }
  function hitLine(e) {
    setRay(e);
    const d = V.camera.position.distanceTo(V.controls.target);
    ray.params.Line.threshold = Math.max(1, d * 0.012);
    const ls = A.group.children.filter(c => c.isLine && !c.isLineSegments && c.userData.seg !== undefined);
    const h = ray.intersectObjects(ls, false)[0];
    ray.params.Line.threshold = 1;
    return h || null;
  }
  function groundAt(e) {
    const h = raycastWorld(e);
    return h ? [h.point.x, h.point.y, h.point.z] : null;
  }
  function onDown(e) {
    if (V.pickMode !== 'ai' || e.button !== 0 || A.drawing || !A.handles) return false;
    const j = hitHandle(e);
    if (j < 0) return false;
    snapshot();
    A.drag = { j, moved: false };
    A.active = j;
    V.controls.enabled = false;
    return true;
  }
  function onMove(e) {
    if (!A.drag) return false;
    const p = groundAt(e);
    if (!p) return true;
    A.handles[A.drag.j] = p;
    A.drag.moved = true;
    applyHandles(); build();
    return true;
  }
  function onUp() {
    if (!A.drag) return false;
    if (!A.drag.moved) A.undo.pop();
    A.drag = null;
    V.controls.enabled = true;
    renderWorldTab();
    return true;
  }
  function click(e) {
    if (!A.data) return;
    if (A.drawing) {
      const p = groundAt(e);
      if (p) { A.drawing.pts.push(p); build(); renderWorldTab(); }
      return;
    }
    if (A.handover) {
      const h = hitLine(e);
      const from = segs().find(s => s.name === A.handover);
      A.handover = null;
      if (h && from) {
        const t = segs()[h.object.userData.seg];
        if (t === from) toast('Pick a different segment');
        else if (t.required) toast(`${t.name} is needed by the game too: pick another segment`);
        else handOver(from, t);
      }
      build(); renderWorldTab();
      return;
    }
    if (A.linking) {
      const h = hitLine(e);
      A.linking = false;
      const s = selSeg();
      if (h && s && h.object.userData.seg !== A.sel) {
        const t = segs()[h.object.userData.seg];
        if (!s.next.includes(t.name)) { snapshot(); s.next.push(t.name); A.dirty = true; }
      }
      build(); renderWorldTab();
      return;
    }
    if (A.handles && hitHandle(e) >= 0) { A.active = hitHandle(e); build(); return; }
    if (e.ctrlKey && A.handles) { insertHandle(e); return; }
    if (e.shiftKey && A.handles) { extendLine(e); return; }
    const h = hitLine(e);
    if (h) {
      const i = h.object.userData.seg;
      if (i !== A.sel) { A.sel = i; A.lane = h.object.userData.lane; loadHandles(); }
      else if (h.object.userData.lane !== A.lane) { A.lane = h.object.userData.lane; loadHandles(); }
    } else { A.sel = -1; A.handles = null; }
    build(); renderWorldTab();
  }
  function insertHandle(e) {
    const p = groundAt(e); if (!p || !A.handles || A.handles.length < 2) return;
    // between the two handles whose segment passes nearest
    let best = 1, bd = Infinity;
    for (let i = 1; i < A.handles.length; i++) {
      const a = A.handles[i - 1], b = A.handles[i];
      const ab = [b[0] - a[0], b[1] - a[1]], L2 = ab[0] ** 2 + ab[1] ** 2 || 1e-9;
      const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1]) / L2));
      const d = Math.hypot(p[0] - a[0] - t * ab[0], p[1] - a[1] - t * ab[1]);
      if (d < bd) { bd = d; best = i; }
    }
    snapshot();
    A.handles.splice(best, 0, p); A.active = best;
    applyHandles(); build(); renderWorldTab();
  }

  function extendLine(e) {
    // Shift+click: the selected line carries on to the clicked point from its nearer end
    const p = groundAt(e); if (!p || !A.handles || !A.handles.length) return;
    const a = A.handles[0], b = A.handles[A.handles.length - 1];
    const atEnd = Math.hypot(p[0] - b[0], p[1] - b[1]) <= Math.hypot(p[0] - a[0], p[1] - a[1]);
    snapshot();
    if (atEnd) { A.handles.push(p); A.active = A.handles.length - 1; } else { A.handles.unshift(p); A.active = 0; }
    applyHandles(); build(); renderWorldTab();
  }

  /* ------------------------------------------------------------ operations */
  function deleteHandle() {
    if (!A.handles || A.active < 0 || A.handles.length <= 2) return;
    snapshot();
    A.handles.splice(A.active, 1); A.active = -1;
    applyHandles(); build(); renderWorldTab();
  }
  function startDraw(replace) {
    A.drawing = { pts: [], replace };
    A.sel = -1; A.handles = null;
    build(); renderWorldTab();
    toast(replace ? 'Click along your road from the start to the end, then Enter' : 'Click along the road, then Enter');
  }
  function finishDraw() {
    const D = A.drawing; A.drawing = null;
    if (!D || D.pts.length < 2) { build(); renderWorldTab(); return; }
    snapshot();
    const pts = sampleLine(D.pts);
    const width = +A.opts.width || 12, type = +A.opts.type;
    if (D.replace) {
      // the whole graph replaced by the drawing, cut into as many pieces as the game
      // program needs named segments (they keep those names, in order along the road)
      const req = [...(A.data.required || [])].sort((a, b) => +a.match(/\d+$/)[0] - +b.match(/\d+$/)[0]);
      const k = Math.max(A.opts.loop ? 2 : 1, req.length);
      const total = pts.reduce((s, p, i) => i ? s + Math.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) : 0, 0);
      const pieces = [];
      let cur = [pts[0]], acc = 0, target = total / k;
      for (let i = 1; i < pts.length; i++) {
        acc += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
        cur.push(pts[i]);
        if (acc >= target * (pieces.length + 1) && pieces.length < k - 1 && i < pts.length - 1) { pieces.push(cur); cur = [pts[i]]; }
      }
      pieces.push(cur);
      while (pieces.length < k) {              // short drawings: split the longest piece
        let li = 0; pieces.forEach((p, i) => { if (p.length > pieces[li].length) li = i; });
        const p = pieces[li];
        if (p.length < 3) { const a = p[0], b = p[p.length - 1]; p.splice(1, 0, [0, 1, 2].map(j => (a[j] + b[j]) / 2)); }
        const m = Math.floor(p.length / 2);
        pieces.splice(li, 1, p.slice(0, m + 1), p.slice(m));
      }
      let nn = 0; const names = pieces.map((_, i) => req[i] || `ShTrackNode${Math.max(0, ...req.map(r => +r.match(/\d+$/)[0])) + (++nn)}`);
      A.data.segments = pieces.map((p, i) => ({
        name: names[i], type, civil: 0, enemy: 0, width, changed: true, rebound: true,
        next: i + 1 < pieces.length ? [names[i + 1]] : (A.opts.loop ? [names[0]] : []),
        lanes: [{ name: '', points: p }], bounds: edgesOf(p, width), required: req.includes(names[i]),
      }));
      A.sel = 0;
    } else {
      const name = nextName();
      const s = { name, type, civil: 0, enemy: 0, width, changed: true, rebound: true, next: [], lanes: [{ name: '', points: pts }], bounds: edgesOf(pts, width), required: false };
      const a = pts[0], b = pts[pts.length - 1];
      for (const o of segs()) {           // join the ends it was drawn from / to
        const oe = o.lanes[0].points[o.lanes[0].points.length - 1], os = o.lanes[0].points[0];
        if (Math.hypot(oe[0] - a[0], oe[1] - a[1], oe[2] - a[2]) < LINK_DIST) o.next.push(name);
        if (Math.hypot(os[0] - b[0], os[1] - b[1], os[2] - b[2]) < LINK_DIST) s.next.push(o.name);
      }
      A.data.segments.push(s);
      A.sel = A.data.segments.length - 1;
    }
    A.lane = 0; A.dirty = true;
    loadHandles(); build(); renderWorldTab();
  }
  function reverseSeg() {
    const s = selSeg(); if (!s) return;
    snapshot();
    for (const ln of s.lanes) ln.points.reverse();
    if (s._handles) for (const k in s._handles) s._handles[k].reverse();
    // links turn round too: what came before now follows
    const before = segs().filter(o => o.next.includes(s.name));
    for (const o of before) o.next = o.next.filter(n => n !== s.name);
    const after = s.next.map(n => segs().find(o => o.name === n)).filter(Boolean);
    s.next = before.map(o => o.name);
    for (const o of after) if (!o.next.includes(s.name)) o.next.push(s.name);
    s.changed = true; s.rebound = s.lanes.length === 1 || s.rebound;
    s.bounds = edgesOf(s.lanes[0].points, s.width);
    A.dirty = true; loadHandles(); build(); renderWorldTab();
  }
  function splitSeg() {
    const s = selSeg(); if (!s || s.lanes.length !== 1 || A.active <= 0 || A.active >= A.handles.length - 1) return;
    snapshot();
    const h1 = A.handles.slice(0, A.active + 1), h2 = A.handles.slice(A.active);
    const name = nextName();
    const t = { name, type: s.type, civil: s.civil, enemy: s.enemy, width: s.width, changed: true, rebound: true,
                next: s.next, lanes: [{ name: '', points: sampleLine(h2) }], required: false, _handles: { 0: h2 } };
    t.bounds = edgesOf(t.lanes[0].points, t.width);
    s.next = [name]; s._handles = { 0: h1 }; s.lanes[0].points = sampleLine(h1); s.changed = true; s.rebound = true;
    s.bounds = edgesOf(s.lanes[0].points, s.width);
    A.data.segments.splice(A.sel + 1, 0, t);
    A.dirty = true; loadHandles(); build(); renderWorldTab();
  }
  function handOver(from, t) {
    // a needed segment deleted: the picked segment takes its name (and so its job), the
    // links that pointed at the picked one follow the new name
    snapshot();
    const oldName = t.name, name = from.name;
    A.data.segments = segs().filter(s => s !== from);
    for (const o of segs()) {
      o.next = o.next.filter(n => n !== name).map(n => (n === oldName ? name : n));
      o.next = [...new Set(o.next)];
    }
    t.name = name; t.required = true; t.changed = true; t.rebound = t.lanes.length === 1 || t.rebound;
    t.lanes.forEach(l => { l.name = ''; });
    A.sel = segs().indexOf(t); A.dirty = true;
    loadHandles();
    toast(`${oldName} is now ${name}; the old ${name} is deleted`);
  }
  function deleteSeg() {
    const s = selSeg(); if (!s) return;
    if (s.required) {
      const why = (A.data.why || {})[s.name] || 'something in the level';
      if (!confirm(`The game program looks up ${s.name} by name (${why}), so the level needs a segment with that name.

To delete it, click the segment that should take over this job next: it is renamed ${s.name}. (Esc cancels.)`)) return;
      A.handover = s.name;
      renderWorldTab();
      toast(`Click the segment that becomes ${s.name}`);
      return;
    }
    snapshot();
    const name = s.name;
    A.data.segments.splice(A.sel, 1);
    for (const o of segs()) o.next = o.next.filter(n => n !== name);
    A.sel = -1; A.handles = null; A.dirty = true;
    build(); renderWorldTab();
  }
  async function save() {
    const body = segs().map(s => ({ name: s.name, type: s.type, civil: s.civil, enemy: s.enemy, width: s.width,
      next: s.next, changed: !!s.changed, rebound: !!s.rebound,
      lanes: s.lanes.map(l => ({ name: l.name, points: l.points })) }));
    const r = await call('ai_save', A.code, body);
    if (!r || r.error) return;
    const keepSel = A.sel;
    A.data = r; A.dirty = false; A.undo = []; A.redo = [];
    A.sel = keepSel < segs().length ? keepSel : -1; loadHandles();
    build(); renderWorldTab();
    toast(`AI lines saved: ${segs().length} segments`);
    if (typeof refreshState === 'function') refreshState();
    ctx.onSaved && ctx.onSaved(r);
  }

  async function exportObj() {
    if (A.dirty && !confirm('The file holds the saved lines: save your changes first to include them. Export the saved lines anyway?')) return;
    const r = await call('ai_export_obj', A.code);
    if (r && r.saved) toast(`Exported ${r.lines} lines to ${r.saved}`);
  }
  async function importObj() {
    if (A.dirty && !confirm('Importing saves the level\u2019s lines straight away: your unsaved changes here are lost. Go on?')) return;
    const replace = confirm('Replace all?\n\nOK = only the lines in the file are kept (segments the file lacks are removed, except those the game needs).\nCancel = update the segments the file names and add its new lines; the rest stay.');
    const r = await call('ai_import_obj', A.code, replace);
    if (!r || r.cancelled || r.error) return;
    const p = r.report;
    A.data = r; A.dirty = false; A.undo = []; A.redo = []; A.sel = -1; A.handles = null;
    build(); renderWorldTab();
    toast(`AI lines imported: ${p.updated.length} updated, ${p.added.length} new` + (p.dropped.length ? `, ${p.dropped.length} removed` : '') + (p.ignored.length ? ` (${p.ignored.length} objects without a line skipped)` : ''));
    if (typeof refreshState === 'function') refreshState();
    ctx.onSaved && ctx.onSaved(r);
  }

  /* ------------------------------------------------------------ keys */
  function key(e) {
    if (V.pickMode !== 'ai') return false;
    const k = e.key.toLowerCase();
    const mine = () => { e.preventDefault(); e.stopPropagation(); return true; };
    if (k === 'enter' && A.drawing) { finishDraw(); return mine(); }
    if (k === 'escape') {
      if (A.drawing) { A.drawing = null; } else if (A.handover) { A.handover = null; } else if (A.linking) { A.linking = false; } else { A.sel = -1; A.handles = null; }
      build(); renderWorldTab(); return mine();
    }
    if (k === 'backspace' && A.drawing) { A.drawing.pts.pop(); build(); renderWorldTab(); return mine(); }
    if (k === 'delete') { deleteHandle(); return mine(); }
    if (e.ctrlKey && k === 'z') { restore(A.undo, A.redo); return mine(); }
    if (e.ctrlKey && (k === 'y' || (e.shiftKey && k === 'z'))) { restore(A.redo, A.undo); return mine(); }
    if (k === 'f' && selSeg()) {
      const P = selSeg().lanes[A.lane].points;
      const c = P[Math.floor(P.length / 2)];
      focusOn(new THREE.Vector3(c[0], c[1], c[2]), 250);
      return mine();
    }
    return false;
  }

  /* ------------------------------------------------------------ panel */
  function panel() {
    const box = el('div', {});
    if (!A.data) { box.append(el('p', { class: 'dim' }, A.code ? 'This level has no AI lines file.' : 'Loading…')); return box; }
    const n = segs().length;
    box.append(el('p', { class: 'hint' },
      `${n} road segments. Blue = road, cyan = water, orange = traffic jam; the marks point the way the AI drives. ` +
      'Click a line to select it, then drag its white handles along the ground (Ctrl+click on it adds a handle, Shift+click carries the line on from its nearer end, Del removes the orange one). ' +
      'Green = the segments it leads to, red = the ones leading into it.'));
    box.append(el('p', { class: 'hint' },
      'Traffic and enemies: a placed enemy or traffic vehicle (Objects) drives along the segment nearest it – use "Snap to AI line" on it in the Objects list to put it right on one. ' +
      'How much traffic and how many traffic-spawned enemies a segment gets is its Traffic / Enemies setting below (the vehicle types come from the level’s Traffic tab).'));
    const chkB = el('input', { type: 'checkbox' }); chkB.checked = A.showBank;
    chkB.onchange = () => { A.showBank = chkB.checked; build(); };
    box.append(el('label', { class: 'chk', title: 'Lines the level uses for spline movers, targets and the intro flyover (not edited here)' }, chkB, 'Show the other lines (movers, intro camera)'));

    box.append(el('div', { class: 'row gap', style: 'margin:6px 0' },
      el('button', { class: 'primary', disabled: !A.dirty, onclick: save }, 'Save AI lines'),
      el('button', { disabled: !A.dirty, onclick: () => load(A.code, true) }, 'Discard'),
      el('button', { disabled: !A.undo.length, onclick: () => restore(A.undo, A.redo) }, 'Undo'),
      el('button', { disabled: !A.redo.length, onclick: () => restore(A.redo, A.undo) }, 'Redo')));
    const s = selSeg();
    if (s) {
      const sec = el('div', { class: 'wsec' }, el('h4', {}, `${s.name}` + (s.required ? ' · needed by the game' : '')));
      if (s.required) sec.append(el('p', { class: 'small dim' }, `The game uses it for: ${(A.data.why || {})[s.name] || 'the level'}. Deleting it hands the name to another segment you pick.`));
      if (A.handover) sec.append(el('p', { class: 'small', style: 'color:var(--warn,#e8b84a)' }, `Click the segment that becomes ${A.handover} (Esc cancels)`));
      const ts = el('select', {}); TYPES.forEach(([v, l]) => ts.append(el('option', { value: v }, l)));
      ts.value = s.type; ts.onchange = () => { snapshot(); s.type = +ts.value; A.dirty = true; build(); renderWorldTab(); };
      const sw = el('input', { type: 'number', min: 2, max: 200, step: 0.5, value: s.width, style: 'width:64px' });
      sw.onchange = () => { snapshot(); s.width = Math.max(2, +sw.value || 12); s.changed = true; s.rebound = true; s.bounds = edgesOf(s.lanes[0].points, s.width); A.dirty = true; build(); renderWorldTab(); };
      const dens = (key, label, title) => {
        const d = el('select', { title }); [[0, 'Off'], [1, '1'], [2, '2'], [3, '3'], [4, '4']].forEach(([v, l]) => d.append(el('option', { value: v }, l)));
        d.value = s[key]; d.onchange = () => { snapshot(); s[key] = +d.value; A.dirty = true; };
        return el('label', { class: 'small' }, label + ' ', d);
      };
      sec.append(el('div', { class: 'row gap' }, el('label', { class: 'small' }, 'Kind ', ts), el('label', { class: 'small' }, 'Width ', sw)),
        el('div', { class: 'row gap' }, dens('civil', 'Traffic', 'How much civilian traffic spawns on this segment (as stored in the file)'),
          dens('enemy', 'Enemies', 'How many traffic-spawned enemies (as stored in the file)')));
      if (s.lanes.length > 1) {
        sec.append(el('div', { class: 'row gap' }, el('span', { class: 'small dim' }, 'Lane'),
          ...s.lanes.map((l, k) => el('button', { class: k === A.lane ? 'on' : '', onclick: () => { A.lane = k; loadHandles(); build(); renderWorldTab(); } }, String(k + 1)))));
      }
      const nx = el('div', { class: 'row gap', style: 'flex-wrap:wrap' }, el('span', { class: 'small dim' }, 'Leads to'));
      if (!s.next.length) nx.append(el('span', { class: 'small' }, 'nothing (a dead end)'));
      for (const t of s.next) nx.append(el('span', { class: 'tag' }, t, el('button', { class: 'x', title: 'Remove this link', onclick: () => { snapshot(); s.next = s.next.filter(x => x !== t); A.dirty = true; build(); renderWorldTab(); } }, '×')));
      nx.append(el('button', { class: A.linking ? 'on' : '', onclick: () => { A.linking = !A.linking; renderWorldTab(); toast('Click the segment this one leads to'); } }, A.linking ? 'Click a line…' : 'Link to…'));
      sec.append(nx);
      sec.append(el('p', { class: 'small dim' }, `${A.handles ? A.handles.length : 0} handles · ${s.lanes[A.lane].points.length} game points` +
        (A.active >= 0 ? ` · handle ${A.active + 1} active` : '')));
      sec.append(el('div', { class: 'row gap', style: 'flex-wrap:wrap' },
        el('button', { onclick: reverseSeg, title: 'The AI drives it the other way; its links turn round too' }, 'Reverse'),
        el('button', { onclick: splitSeg, disabled: !(s.lanes.length === 1 && A.active > 0 && A.handles && A.active < A.handles.length - 1), title: 'Cut it in two at the active (orange) handle' }, 'Split at handle'),
        el('button', { onclick: deleteHandle, disabled: !(A.active >= 0 && A.handles && A.handles.length > 2) }, 'Delete handle (Del)'),
        el('button', { class: 'danger', onclick: deleteSeg, title: s.required ? 'The game looks this segment up by name: you pick the segment that takes over its name' : 'Remove the segment and its links' }, 'Delete segment')));
      box.append(sec);
    }
    // drawing
    const wIn = el('input', { type: 'number', min: 2, max: 200, step: 1, value: A.opts.width, style: 'width:64px' });
    wIn.onchange = () => { A.opts.width = Math.max(2, +wIn.value || 12); };
    const tSel = el('select', {}); TYPES.slice(0, 7).forEach(([v, l]) => tSel.append(el('option', { value: v }, l)));
    tSel.value = A.opts.type; tSel.onchange = () => { A.opts.type = +tSel.value; };
    const loopC = el('input', { type: 'checkbox' }); loopC.checked = A.opts.loop; loopC.onchange = () => { A.opts.loop = loopC.checked; };
    if (A.drawing) {
      box.append(el('div', { class: 'wsec' }, el('h4', {}, A.drawing.replace ? 'Drawing the new road' : 'Drawing a road'),
        el('p', {}, `${A.drawing.pts.length} points. Click along the road; Backspace removes the last; Enter finishes; Esc cancels.`),
        el('div', { class: 'row gap' },
          el('button', { class: 'primary', disabled: A.drawing.pts.length < 2, onclick: finishDraw }, 'Finish (Enter)'),
          el('button', { onclick: () => { A.drawing = null; build(); renderWorldTab(); } }, 'Cancel (Esc)'))));
    }
    box.append(el('div', { class: 'wsec' }, el('h4', {}, 'Draw'),
      el('div', { class: 'row gap' }, el('label', { class: 'small' }, 'Width ', wIn), el('label', { class: 'small' }, 'Kind ', tSel)),
      el('label', { class: 'chk', title: 'Replace all: the end of the road leads back to its start (a circuit, like the Proving Grounds)' }, loopC, 'Loop back to the start (Replace all)'),
      el('div', { class: 'row gap', style: 'margin-top:6px' },
        el('button', { disabled: !!A.drawing, onclick: () => startDraw(false), title: 'Add a road segment. Starting or ending it near another segment\'s end links them.' }, 'Draw a road'),
        el('button', { disabled: !!A.drawing, onclick: () => {
          if (confirm(`Replace every AI line of ${A.code} with one new road you draw?\n\nFor a level with your own model. The game program looks up ${(A.data.required || []).length} segments of this level by name (start positions, enemies, barrels); your road is cut into that many pieces, which keep those names in order along it.`)) startDraw(true);
        }, title: 'For a custom level: throw the old lines away and draw the road the AI should follow' }, 'Replace all…')),
      el('p', { class: 'hint' }, 'Width = the road edges the AI keeps inside. Draw along the middle of the road, in the direction cars drive.')));

    box.append(el('div', { class: 'wsec' }, el('h4', {}, 'Blender'),
      el('div', { class: 'row gap' },
        el('button', { onclick: exportObj, title: 'One object per road segment, a polyline drawn the way the AI drives (Y up, like the level OBJ export)' }, 'Export lines OBJ…'),
        el('button', { onclick: importObj, title: 'Objects named like a segment replace its line; new objects become new segments' }, 'Import lines OBJ…')),
      el('p', { class: 'hint' }, 'Export the level OBJ too and import both into Blender: the lines sit on the road. Edit them as curves or edges, keep the object names, export OBJ with Y up (a curve is written as edges when the exporter converts it to a mesh) and import here. New objects become new road segments, linked to ends within 40 units; the points are re-spaced like the game\u2019s and dropped onto the road.')));
    box.append(el('p', { class: 'hint' }, 'Saved lines go in the level\'s .AI file; Revert level puts the original back. Enemies and traffic drive along these lines and the game tracks your progress on them, so test in game after big changes.'));
    return box;
  }

  return {
    group: A.group, A,
    load, build, panel, key, click, onDown, onMove, onUp, scaleHandles, selectByName,
    enter(code) { A.group.visible = true; load(code); },
    leave() { A.group.visible = false; A.drawing = null; A.linking = false; A.handover = null; },
    reset() { A.code = null; A.data = null; dispose(); },
    _finishDraw: finishDraw, _startDraw: startDraw, _save: save, _sample: sampleLine,
  };
}
