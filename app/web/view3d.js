/* Satcom - 3D level view/editor (three.js r160).
   Works in game coordinates directly (Z up). Shares the level state (LV, blocks,
   selection) with the 2D map in app.js.

   Click picks: Objects (spawns/targets...), Surfaces (level geometry), Water (paint cells),
   AI lines (the road graph the AI drives on: ailines.js).
   Keys in the view: G move, R rotate, Shift+S scale, F frame, Del delete, Ctrl+D duplicate,
   Ctrl+Z / Ctrl+Y undo/redo (geometry), Ctrl+C / Ctrl+V copy/paste surfaces,
   Enter places a preview (library model / collision shape), Esc cancels. WASD/QE fly. */
import * as THREE from 'three';
import { OrbitControls } from './OrbitControls.js';
import { TransformControls } from './TransformControls.js';
import { createAI } from './ailines.js';

const V = {
  inited: false, visible: false, key: null, loading: false,
  renderer: null, scene: null, camera: null, controls: null, gizmo: null,
  world: new THREE.Group(), markers: new THREE.Group(), track: new THREE.Group(),
  props: new THREE.Group(), waterG: new THREE.Group(),
  groups: [], data: null,
  pickMode: 'objects', snap: true,
  show: { models: true, props: true, water: true, coll: false, track: true },
  selField: -1,
  sel: new Map(),            // surface mesh id -> {gi, start, n}
  highlight: null, gizmoTarget: new THREE.Object3D(), M0: null,
  keys: new Set(), clock: new THREE.Clock(), dirtyMarkers: true,
  mdl: null, templates: {}, texLoader: null, texCache: {},
  waterData: null, waterDirty: new Set(), brush: 1, held: 0,
  placing: null,             // {kind:'shape'|'model', obj, args}
  lib: null, busy: false,
};

const SURF_COLORS = {
  '0': 0x9aa4ac, '2': 0x6f6f78, '3': 0xb5653d, '4': 0x4f8fbf, '5': 0xc9a35a, '6': 0x5fae4f, '7': 0x8a5a2b,
  '8': 0xa58d6a, '9': 0xb0b040, '11': 0xd8c7a0, '12': 0x3fb5a5, '13': 0x7a7a8a, '14': 0x9a8f80, '15': 0xd06fd0,
  '16': 0x6fa0d0, '17': 0x705080, '-1': 0x2050ff, '-2': 0xff3040,
};

/* ---------------------------------------------------------------- setup */
function init() {
  const host = document.getElementById('view3d');
  const r = new THREE.WebGLRenderer({ antialias: true, logarithmicDepthBuffer: true });
  r.setPixelRatio(window.devicePixelRatio || 1);
  r.setClearColor(0x6f8fb0);
  host.append(r.domElement);
  V.renderer = r;
  V.scene = new THREE.Scene();
  V.scene.fog = new THREE.Fog(0x6f8fb0, 1500, 6000);
  V.ambient = new THREE.AmbientLight(0xffffff, 1.6); V.scene.add(V.ambient);
  V.sunLight = new THREE.DirectionalLight(0xffffff, 1.6); V.sunLight.position.set(0.4, -0.6, 1); V.scene.add(V.sunLight);
  V.camera = new THREE.PerspectiveCamera(60, 1, 0.5, 20000);
  V.camera.up.set(0, 0, 1);
  V.camera.position.set(0, -300, 200);
  V.controls = new OrbitControls(V.camera, r.domElement);
  V.controls.enableDamping = true;
  V.controls.dampingFactor = 0.15;
  V.controls.screenSpacePanning = false;
  V.controls.maxPolarAngle = Math.PI * 0.98;
  applyLookButton(V.controls);
  window.addEventListener('lookbuttonchange', () => { applyLookButton(V.controls); helpText(); });
  helpText();
  V.scene.add(V.world, V.track, V.markers, V.props, V.waterG, V.gizmoTarget);
  V.gizmo = new TransformControls(V.camera, r.domElement);
  V.gizmo.setSize(0.9);
  V.gizmo.addEventListener('dragging-changed', e => { V.controls.enabled = !e.value; onGizmoDrag(e.value); });
  V.gizmo.addEventListener('objectChange', onGizmoChange);
  V.scene.add(V.gizmo);
  V.texLoader = new THREE.TextureLoader();
  V.ai = createAI({ V, ray, setRay, raycastWorld, groundZ, renderWorldTab, focusOn,
                    onSaved: r => { LV.data.splines = r.segments.flatMap(sg => sg.lanes.map(l => l.points)).concat(r.bank || []); buildTrack(); if (window.reloadExtras) window.reloadExtras(); } });
  V.ai.group.visible = false;
  V.scene.add(V.ai.group);

  new ResizeObserver(resize).observe(host);
  let down = null, painting = false;
  r.domElement.addEventListener('pointerdown', e => {
    down = [e.clientX, e.clientY];
    if (V.ai.onDown(e)) { down = null; return; }
    if (V.pickMode === 'water' && e.button === 0 && !V.gizmo.axis) { painting = true; V.controls.enabled = false; waterSnapshot(); paintWater(e); }
  });
  r.domElement.addEventListener('pointermove', e => { if (painting) paintWater(e); else V.ai.onMove(e); });
  // Shift + left drag: box select (taken before the orbit controls see the press)
  const boxEl = el('div', { class: 'boxsel' });
  host.append(boxEl);
  host.addEventListener('pointerdown', e => {
    if (!e.shiftKey || e.button !== 0 || e.target !== r.domElement) return;
    if (V.placing || V.pickMode === 'ai' || V.pickMode === 'water' || V.pickMode === 'prefabs' || V.gizmo.axis) return;
    e.stopPropagation(); e.preventDefault();
    down = null;
    V.box = { x0: e.clientX, y0: e.clientY, x1: e.clientX, y1: e.clientY };
    r.domElement.focus();
  }, true);
  window.addEventListener('pointermove', e => {
    if (!V.box) return;
    V.box.x1 = e.clientX; V.box.y1 = e.clientY;
    const hr = host.getBoundingClientRect();
    Object.assign(boxEl.style, { display: 'block', left: Math.min(V.box.x0, V.box.x1) - hr.left + 'px', top: Math.min(V.box.y0, V.box.y1) - hr.top + 'px',
      width: Math.abs(V.box.x1 - V.box.x0) + 'px', height: Math.abs(V.box.y1 - V.box.y0) + 'px' });
  });
  window.addEventListener('pointerup', e => {
    if (!V.box) return;
    const B = V.box; V.box = null; boxEl.style.display = 'none';
    if (Math.abs(B.x1 - B.x0) + Math.abs(B.y1 - B.y0) < 5) pick(e);     // a Shift+click: add / remove one
    else boxSelect(B.x0, B.y0, B.x1, B.y1);
  }, true);
  window.addEventListener('pointerup', e => {
    if (V.box) return;
    if (V.ai.onUp(e)) return;
    if (painting) { painting = false; V.controls.enabled = true; return; }
    if (e.target !== r.domElement) return;
    if (!down || Math.abs(e.clientX - down[0]) + Math.abs(e.clientY - down[1]) > 4 || e.button !== 0) return;
    if (V.gizmo.dragging || V.gizmo.axis) return;
    pick(e);
  });
  r.domElement.addEventListener('dblclick', e => {
    const hit = raycastWorld(e);
    if (hit) focusOn(hit.point, null);
  });
  r.domElement.tabIndex = 0;
  r.domElement.addEventListener('keydown', onKey);
  r.domElement.addEventListener('wheel', lookWheel, { capture: true, passive: false });
  r.domElement.addEventListener('keyup', e => V.keys.delete(e.key.toLowerCase()));
  r.domElement.addEventListener('blur', () => V.keys.clear());
  // mouse buttons held over the view: Shift+S then flies back fast instead of switching to scale
  r.domElement.addEventListener('pointerdown', e => { V.held |= 1 << e.button; }, true);
  window.addEventListener('pointerup', e => { V.held &= ~(1 << e.button); }, true);
  window.addEventListener('blur', () => { V.held = 0; });
  V.inited = true;
  loop();
}

window.addEventListener('keydown', e => { if (e.key === 'Control') setCtrl(true); });
window.addEventListener('keyup', e => { if (e.key === 'Control') setCtrl(false); });
window.addEventListener('blur', () => setCtrl(false));
function setCtrl(on) {
  V.ctrl = on;
  if (V.gizmo) V.gizmo.setRotationSnap(on ? SNAP * Math.PI / 180 : null);
}
function onKey(e) {
  if (V.ai && V.ai.key(e)) return;
  const k = e.key.toLowerCase();
  const surf = V.pickMode === 'surfaces';
  const mine = () => { e.preventDefault(); e.stopPropagation(); };
  if (e.ctrlKey && k === 'a') { mine(); if (!selectAll3d()) selectAllObjects(); return; }
  if (e.ctrlKey && k === 'z') { mine(); if (surf) worldEdit('undo', {}); else if (V.pickMode === 'water') undoWater(); return; }
  if (e.ctrlKey && (k === 'y' || (e.shiftKey && k === 'z'))) { mine(); if (surf) worldEdit('redo', {}); return; }
  if (e.ctrlKey && k === 'c' && surf) { mine(); copySel(); return; }
  if (e.ctrlKey && k === 'v' && surf) { mine(); pasteClip(); return; }
  if (e.ctrlKey && k === 'd' && surf) { mine(); if (V.sel.size) worldEdit('duplicate', { ids: [...V.sel.keys()], offset: [10, 0, 0] }); return; }
  if (k === 'delete' && surf) { mine(); deleteSel(); return; }
  if (V.pickMode === 'props' && V.propSel && V.propSel.size && k === 'delete') { mine(); deletePropSelection(); return; }
  if (V.pickMode === 'props' && V.selProp && e.ctrlKey && k === 'd') { mine(); duplicateProp(); return; }
  if (e.shiftKey && k === 'p') { mine(); startPrefab(); return; }
  if (k === 'escape') {
    mine();
    if (V.prefabPlacing) { V.prefabPlacing = null; renderWorldTab(); return; }
    if (V.mixed) { dropMixed(); renderWorldTab(); return; }
    if (V.placing) cancelPlacing(); else if (surf) { clearSurfaceSel(); renderWorldTab(); } else V.gizmo.detach();
    return;
  }
  if (k === 'enter' && V.placing) { mine(); commitPlacing(); return; }
  if (k === 'g' && !e.ctrlKey) { V.gizmo.setMode('translate'); return; }
  if (k === 'r' && !e.ctrlKey) { setRotate(); return; }
  if (k === 's' && e.shiftKey && !V.held) { V.gizmo.setMode('scale'); V.gizmo.showX = V.gizmo.showY = V.gizmo.showZ = true; return; }
  if (k === 'f') { frameSelection(); return; }
  if (k === 'l' && !e.ctrlKey) { setLook(!V.look); return; }
  if (['w', 'a', 's', 'd', 'q', 'e', 'shift'].includes(k)) V.keys.add(k);
}
function setRotate() {
  V.gizmo.setMode('rotate');
  V.gizmo.showX = V.gizmo.showY = V.gizmo.showZ = true;      // objects: heading Z, pitch X, roll Y
}

function resize() {
  const host = document.getElementById('view3d');
  const w = host.clientWidth, h = host.clientHeight;
  if (!w || !h) return;
  V.renderer.setSize(w, h, false);
  V.renderer.domElement.style.width = w + 'px';
  V.renderer.domElement.style.height = h + 'px';
  V.camera.aspect = w / h;
  V.camera.updateProjectionMatrix();
}

/* a texture the game scrolls (vkPS2Shader rates: U, V per second, degrees per second):
   its own copy, moved every frame in loop() like vkPS2Shader::update does */
const SCROLLERS = [];
function scrollTexture(t, rates) {
  const c = t.clone(); c.needsUpdate = true;
  c.userData.scroll = rates; c.center.set(0, 0);
  SCROLLERS.push(c);
  if (SCROLLERS.length > 400) SCROLLERS.splice(0, SCROLLERS.length - 400);
  return c;
}
function runScrollers() {
  const t = performance.now() / 1000;
  const wrap = v => v - Math.trunc(v);
  for (const c of SCROLLERS) {
    const [u, v, r] = c.userData.scroll;
    c.offset.set(wrap(u * t), wrap(v * t));
    if (r) c.rotation = (r * t % 360) * Math.PI / 180;
  }
}
function loop() {
  requestAnimationFrame(loop);
  if (!V.visible) return;
  if (SCROLLERS.length) runScrollers();
  const dt = Math.min(0.1, V.clock.getDelta());
  fly(dt);
  if (V.dirtyMarkers) { V.dirtyMarkers = false; buildMarkers(); }
  if (V.introPlay) introStep();
  else if (V.look) lookTarget();
  V.controls.update();
  if (V.sky) V.sky.position.copy(V.camera.position);
  if (V.pickMode === 'ai') V.ai.scaleHandles();
  V.renderer.render(V.scene, V.camera);
}

/* which mouse button turns the camera (orbit / look around); the other one moves it. Kept in
   localStorage and shared with the Models & Animations viewer (lookbuttonchange event). */
const LOOK_BTN_KEY = 'satcom.lookButton';
function lookButton() {
  try { return localStorage.getItem(LOOK_BTN_KEY) === 'right' ? 'right' : 'left'; } catch (e) { return 'left'; }
}
function applyLookButton(c) {
  const right = lookButton() === 'right';
  c.mouseButtons = { LEFT: right ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY,
                     RIGHT: right ? THREE.MOUSE.ROTATE : THREE.MOUSE.PAN };
}
function setLookButton(b) {
  try { localStorage.setItem(LOOK_BTN_KEY, b); } catch (e) { /* no storage: this run only */ }
  window.dispatchEvent(new Event('lookbuttonchange'));
  renderWorldTab();
}
function helpText() {
  const h = document.getElementById('help3d'); if (!h) return;
  const first = h.firstChild;
  if (!first || first.nodeType !== 3) return;
  first.textContent = lookButton() === 'right' ? 'Right-drag turn · left-drag move · wheel zoom · ' : 'Left-drag turn · right-drag move · wheel zoom · ';
}

const LOOK_D = 1;          // look-around mode: the orbit point sits this far ahead of the camera
function lookTarget() {
  const d = new THREE.Vector3(); V.camera.getWorldDirection(d);
  V.controls.target.copy(V.camera.position).addScaledVector(d, LOOK_D);
}
function setLook(on) {
  V.look = !!on;
  const d = new THREE.Vector3(); V.camera.getWorldDirection(d);
  if (V.look) lookTarget();
  else V.controls.target.copy(V.camera.position).addScaledVector(d, 60);   // orbit a point ahead again
  V.controls.minDistance = V.look ? LOOK_D * 0.5 : 0;
  renderWorldTab();
  toast(V.look ? 'Look around: dragging turns the camera on the spot; wheel moves forward/back; WASD/QE fly (L to switch off)'
               : 'Orbit: dragging circles around the point ahead');
}
function lookWheel(e) {
  if (!V.look) return;
  e.preventDefault(); e.stopImmediatePropagation();
  const d = new THREE.Vector3(); V.camera.getWorldDirection(d);
  const step = (e.shiftKey ? 60 : 15) * Math.sign(-e.deltaY);
  V.camera.position.addScaledVector(d, step);
  lookTarget();
}

function fly(dt) {
  if (!V.keys.size) return;
  const dist = V.look ? 60 : V.camera.position.distanceTo(V.controls.target);
  const sp = Math.max(40, dist) * (V.keys.has('shift') ? 3 : 1) * dt;
  const fwd = new THREE.Vector3(); V.camera.getWorldDirection(fwd); fwd.z = 0; fwd.normalize();
  const right = new THREE.Vector3().crossVectors(fwd, V.camera.up).normalize();
  const mv = new THREE.Vector3();
  if (V.keys.has('w')) mv.add(fwd);
  if (V.keys.has('s')) mv.sub(fwd);
  if (V.keys.has('d')) mv.add(right);
  if (V.keys.has('a')) mv.sub(right);
  if (V.keys.has('e')) mv.z += 1;
  if (V.keys.has('q')) mv.z -= 1;
  if (!mv.lengthSq()) return;
  mv.normalize().multiplyScalar(sp);
  V.camera.position.add(mv); V.controls.target.add(mv);
}

/* ---------------------------------------------------------------- helpers */
const b64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0)).buffer;
const rowsOf = m => { const e = m.elements; return [[e[0], e[1], e[2], e[3]], [e[4], e[5], e[6], e[7]], [e[8], e[9], e[10], e[11]], [e[12], e[13], e[14], e[15]]]; };
const fromRows = rows => new THREE.Matrix4().fromArray(rows.flat());   // our row-vector matrix -> three
/* memory budget readout (membudget.py), top right of the viewport */
let memTimer = null;
function memRefresh() {
  clearTimeout(memTimer);
  memTimer = setTimeout(async () => {
    const box = document.getElementById('v3mem');
    if (!box || !V.visible || !LV.data) { if (box) box.style.display = 'none'; return; }
    const r = await call('level_memory', LV.data.code, LV.data.mp);
    if (!r || r.error) { box.style.display = 'none'; return; }
    const MB = n => (n / 1048576).toFixed(1);
    const pct = Math.min(100, 100 * r.used / r.budget);
    box.className = 'v3mem ' + r.state;
    box.innerHTML = '';
    box.append(el('div', {}, el('b', {}, `Memory ${MB(r.used)} / ${MB(r.budget)} MB`), el('span', { class: 'dim' }, r.free >= 0 ? ` · ${MB(r.free)} free` : ` · ${MB(-r.free)} over`)),
      el('div', { class: 'bar' }, el('div', { style: `width:${pct}%` })));
    box.title = `Estimated game memory for this level as saved (±0.3 MB).
Level archive (geometry, textures${r.water ? ', water' : ''}): ${MB(r.static)} MB
Models, ${r.bots} traffic/enemy vehicles and the rest: ${MB(r.dynamic)} MB
` +
      (r.state === 'over' ? 'Under 1.2 MB free: the level will probably not finish loading.' : r.state === 'tight' ? '1.2-2 MB free: tight; test it in game.' : '2 MB or more free.') +
      (r.ram128 ? '\n128 MB RAM is on (Build page).' : '\nToo full? Turn on 128 MB RAM on the Build page (PCSX2 only).') + '\nLarge object lists and props are not counted.';
    box.style.display = '';
  }, 400);
}
function setStatus(s) { const e = document.getElementById('v3status'); if (e) { e.textContent = s; e.style.display = s ? '' : 'none'; } }
function texture(dataUrl, key) {
  if (!dataUrl) return null;
  if (V.texCache[key]) return V.texCache[key];
  const t = V.texLoader.load(dataUrl);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
  return (V.texCache[key] = t);
}
function disposeGroup(g, keepShared = false) {
  for (const c of [...g.children]) {
    g.remove(c);
    if (keepShared) continue;
    c.traverse(o => {
      o.geometry && o.geometry.dispose();
      if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach(m => m.dispose());
    });
  }
}

/* ---------------------------------------------------------------- level load */
async function loadLevel(force = false) {
  const key = `${LV.data.code}:${LV.data.mp}`;
  if ((V.key === key && !force) || V.loading) return;
  V.loading = true;
  const keepCam = V.key === key;
  memRefresh();
  setStatus('Loading level geometry…');
  try {
    const d = await call('level_geometry', LV.data.code, LV.data.mp);
    buildWorld(d);
    if (V.key !== key) {
      V.texCache = {};
      buildTrack();
      V.ai.reset();
      if (V.pickMode === 'ai') { V.track.visible = false; V.ai.enter(LV.data.code); }
      setStatus('Loading models and water…');
      const [m, w] = await Promise.all([call('level_models', LV.data.code, LV.data.mp), call('level_water', LV.data.code, LV.data.mp)]);
      V.mdl = m; V.templates = {}; V.waterData = w; V.waterDirty.clear(); V.waterUndo = [];
      buildProps(); buildWater(); buildSky();
    } else {
      // a forced reload after a prop edit (add, duplicate, delete): the props and models
      // change too, not only the geometry (they used to stay as they were until the level
      // was opened again)
      setStatus('Loading models…');
      V.mdl = await call('level_models', LV.data.code, LV.data.mp);
      V.templates = {};
      buildProps();
      V.dirtyMarkers = true;
      if (window.reloadExtras) window.reloadExtras();
    }
    V.key = key;
    V.dirtyMarkers = true;
    if (!keepCam) { const c = camLoad(key); if (c) camApply(c); else frameAll(); }
    setStatus('');
    renderWorldTab();
  } finally { V.loading = false; }
}

/* the camera per level (story/2-player): kept when a level is reloaded (save, revert,
   switching away and back) and in localStorage for the next start */
V.cams = {};
function camSave(key) {
  if (!key || !V.camera) return;
  const c = { p: V.camera.position.toArray(), t: V.controls.target.toArray() };
  V.cams[key] = c;
  try { localStorage.setItem('satcom.cam.' + key, JSON.stringify(c)); } catch (e) { /* no storage */ }
}
function camLoad(key) {
  if (V.cams[key]) return V.cams[key];
  try { return JSON.parse(localStorage.getItem('satcom.cam.' + key) || 'null'); } catch (e) { return null; }
}
function camApply(c) {
  if (!c || !c.p || !c.t) return;
  V.camera.position.fromArray(c.p); V.controls.target.fromArray(c.t);
  V.camera.lookAt(V.controls.target); V.controls.update(); V.camera.updateMatrixWorld();
}
window.addEventListener('beforeunload', () => camSave(V.key));

function buildWorld(d) {
  disposeGroup(V.world);
  V.groups = [];
  V.sel.clear(); updateHighlight();
  for (const g of d.groups) {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(b64(g.pos)), 3));
    geo.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(b64(g.uv)), 2));
    geo.setAttribute('color', new THREE.BufferAttribute(new Uint8Array(b64(g.col)), 4, true));
    geo.setIndex(new THREE.BufferAttribute(new Uint32Array(b64(g.idx)), 1));
    geo.computeBoundingSphere();
    const m = d.materials[g.mat];
    const tn = (m.textures[0] || '').split('/').pop().toLowerCase();
    const map = texture(d.textures[tn], 'w:' + tn);
    const mat = new THREE.MeshBasicMaterial({ map, vertexColors: true, side: THREE.DoubleSide, alphaTest: map && d.alpha[tn] === 'cut' ? 0.35 : 0 });
    if (map && d.alpha[tn] === 'blend') { mat.transparent = true; mat.depthWrite = false; mat.alphaTest = 0.02; mat.polygonOffset = true; mat.polygonOffsetFactor = -1; }
    if (!map && tn) { mat.transparent = true; mat.opacity = 0.3; mat.depthWrite = false; }
    const surf = String(m.surface);
    const cmat = new THREE.MeshBasicMaterial({ color: SURF_COLORS[surf] ?? 0xaaaaaa, vertexColors: true, side: THREE.DoubleSide,
      transparent: m.surface < 0, opacity: m.surface === -1 ? 0.25 : (m.surface === -2 ? 0.55 : 1), depthWrite: m.surface >= 0 });
    const mesh = new THREE.Mesh(geo, V.show.coll ? cmat : mat);
    mesh.userData = { group: V.groups.length, mat, cmat };
    V.world.add(mesh);
    V.groups.push({ mesh, ranges: g.meshes, mat: g.mat });
  }
  V.data = d;
  delete V.data.groups;
  applySun(d.sun);
}
/* models (vehicles, targets, props) lit like the game lights them: the level's sun (Level
   tab > Sun): ambient + diffuse x (facing the sun); its direction points from the sun to the
   ground. The scenery is drawn with its own vertex colours, as in the game. */
function applySun(sun) {
  if (!V.ambient) return;
  if (!sun) { V.ambient.color.setRGB(1, 1, 1); V.ambient.intensity = 1.6; V.sunLight.color.setRGB(1, 1, 1); V.sunLight.intensity = 1.6; V.sunLight.position.set(0.4, -0.6, 1); return; }
  const k = Math.PI;      // three.js's Lambert divides light by pi
  V.ambient.color.setRGB(...sun.ambient); V.ambient.intensity = k;
  V.sunLight.color.setRGB(...sun.diffuse); V.sunLight.intensity = k;
  const [x, y, z] = sun.direction;
  V.sunLight.position.set(-x, -y, -z); V.sunLight.target.position.set(0, 0, 0);
}

function buildTrack() {
  disposeGroup(V.track);
  const mat = new THREE.LineBasicMaterial({ color: 0x4a6aff, transparent: true, opacity: 0.8, depthTest: false });
  for (const s of LV.data.splines) {
    const g = new THREE.BufferGeometry().setFromPoints(s.map(p => new THREE.Vector3(p[0], p[1], p[2] + 1.5)));
    const l = new THREE.Line(g, mat); l.renderOrder = 1; V.track.add(l);
  }
  V.track.visible = V.show.track;
}

/* ---------------------------------------------------------------- models */
function makeTemplate(name, src) {
  const pk = src.models ? src.models[name] : src;
  if (!pk) return null;
  const grp = new THREE.Group();
  for (const p of pk.parts) {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(b64(p.pos)), 3));
    geo.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(b64(p.uv)), 2));
    geo.setIndex(new THREE.BufferAttribute(new Uint32Array(b64(p.idx)), 1));
    geo.computeVertexNormals();   // the stored s8 normals give random dark triangles
    geo.computeBoundingSphere();
    let map = texture(src.textures[p.tex], 'm:' + p.tex);
    if (map && p.scroll) map = scrollTexture(map, p.scroll);   // waterfalls, fountains: as the game moves them
    const mat = new THREE.MeshLambertMaterial({ map, color: map ? 0xffffff : 0xb0b8c0, side: THREE.DoubleSide,
      alphaTest: map && src.alpha[p.tex] ? 0.35 : 0 });
    if (/invisible/.test(p.tex)) { mat.transparent = true; mat.opacity = 0; mat.depthWrite = false; }
    grp.add(new THREE.Mesh(geo, mat));
  }
  return grp;
}
function template(name) {
  if (!(name in V.templates)) V.templates[name] = V.mdl ? makeTemplate(name, V.mdl) : null;
  return V.templates[name];
}
function modelsFor(b) {
  if (!V.mdl) return [];
  const t = getField(b, 'Type');
  return (t && V.mdl.types[`${b.kind}|${t}`]) || [];
}
function buildSky() {
  if (V.sky) { V.scene.remove(V.sky); V.sky = null; }
  if (!V.mdl || !V.mdl.sky) return;
  const t = makeTemplate('__sky__', V.mdl);
  t.traverse(o => {
    if (!o.material) return;
    const m = new THREE.MeshBasicMaterial({ map: o.material.map, side: THREE.DoubleSide, depthTest: false, depthWrite: false, fog: false });
    o.material.dispose(); o.material = m; o.renderOrder = -10;
  });
  t.rotation.z = (V.mdl.sky_rot || 0) * Math.PI / 180;      // the Level tab's sky turn
  V.sky = t; V.scene.add(t);
}
function buildProps() {
  disposeGroup(V.props, true);
  if (!V.mdl) return;
  for (const inst of V.mdl.instances) {
    const t = template(inst.model);
    if (!t) continue;
    const o = t.clone();
    o.matrixAutoUpdate = false;
    o.matrix.copy(fromRows(inst.m));
    o.userData = { prop: inst };
    V.props.add(o);
  }
  V.props.visible = V.show.props;
}

/* ---------------------------------------------------------------- water */
function buildWater() {
  disposeGroup(V.waterG);
  if (!V.waterData) return;
  const cell = V.waterData.cell || 16;
  V.waterData.bodies.forEach((w, bi) => {
    if (!w.maskArr) w.maskArr = new Uint8Array(b64(w.mask));
    const pos = [];
    for (let j = 0; j < w.H; j++) for (let i = 0; i < w.W; i++) {
      if (!w.maskArr[j * w.W + i]) continue;
      const x0 = i * cell, y0 = j * cell, x1 = x0 + cell, y1 = y0 + cell;
      pos.push(x0, y0, 0, x1, y0, 0, x1, y1, 0, x0, y0, 0, x1, y1, 0, x0, y1, 0);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    const [r, g, b, a] = w.color;
    const mat = new THREE.MeshBasicMaterial({ color: new THREE.Color(r * 0.55, g * 0.75, Math.min(1, b * 1.15)), transparent: true,
      opacity: Math.min(0.85, Math.max(0.45, a * 0.75)), side: THREE.DoubleSide, depthWrite: false });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.matrixAutoUpdate = false; mesh.matrix.copy(fromRows([w.m.slice(0, 4), w.m.slice(4, 8), w.m.slice(8, 12), w.m.slice(12, 16)]));
    mesh.renderOrder = 2; mesh.userData = { water: bi };
    V.waterG.add(mesh);
    if (V.pickMode === 'water') {   // grid outline of the editable area
      const box = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.PlaneGeometry(w.W * cell, w.H * cell).translate(w.W * cell / 2, w.H * cell / 2, 0)),
        new THREE.LineBasicMaterial({ color: 0x9fe8ff }));
      box.matrixAutoUpdate = false; box.matrix.copy(mesh.matrix); V.waterG.add(box);
    }
  });
  V.waterG.visible = V.show.water || V.pickMode === 'water';
}
function paintWater(e) {
  if (!V.waterData) return;
  setRay(e);
  const cell = V.waterData.cell || 16;
  let best = null;
  V.waterData.bodies.forEach((w, bi) => {
    const M = fromRows([w.m.slice(0, 4), w.m.slice(4, 8), w.m.slice(8, 12), w.m.slice(12, 16)]);
    const inv = M.clone().invert();
    const o = ray.ray.origin.clone().applyMatrix4(inv), d = ray.ray.direction.clone().transformDirection(inv);
    if (Math.abs(d.z) < 1e-6) return;
    const t = -o.z / d.z; if (t <= 0) return;
    const p = o.add(d.multiplyScalar(t));
    const i = Math.floor(p.x / cell), j = Math.floor(p.y / cell);
    // outside the grid: how far (in cells) - painting there grows the nearest area
    const out = Math.max(0, -i, i - (w.W - 1)) + Math.max(0, -j, j - (w.H - 1));
    const dist = t + out * 1e6;
    if (!best || dist < best.dist) best = { bi, i, j, dist, out };
  });
  if (!best) return;
  const val = e.altKey ? 0 : 1, r = (V.brush - 1) / 2;
  if (best.out) {
    if (!val || best.out > WATER_GROW_MAX) return;   // removing outside: nothing there
    const g = growWater(best.bi, best.i - r, best.j - r, best.i + r, best.j + r);
    if (!g) return;
    best.i += g[0]; best.j += g[1];
  }
  const w = V.waterData.bodies[best.bi];
  let changed = false;
  for (let j = best.j - r; j <= best.j + r; j++) for (let i = best.i - r; i <= best.i + r; i++) {
    if (i < 0 || j < 0 || i >= w.W || j >= w.H) continue;
    if (w.maskArr[j * w.W + i] !== val) { w.maskArr[j * w.W + i] = val; changed = true; }
  }
  if (changed) { V.waterDirty.add(best.bi); V.waterSel = best.bi; buildWater(); renderWorldTab(); }
}
/* a water body's grid made bigger to hold cells (i0..i1, j0..j1 in its current grid):
   new rows/columns on the low side move the matrix origin back along the local axes.
   -> [di, dj] the shift of old cell indices, or null when it would get too big */
const WATER_GROW_MAX = 64, WATER_SIDE_MAX = 400;
function growWater(bi, i0, j0, i1, j1) {
  const w = V.waterData.bodies[bi], cell = V.waterData.cell || 16;
  const pad = 2;
  const addL = i0 < 0 ? -i0 + pad : 0, addD = j0 < 0 ? -j0 + pad : 0;
  const addR = i1 >= w.W ? i1 - w.W + 1 + pad : 0, addU = j1 >= w.H ? j1 - w.H + 1 + pad : 0;
  const W = w.W + addL + addR, H = w.H + addD + addU;
  if (W > WATER_SIDE_MAX || H > WATER_SIDE_MAX) { toast(`That water area would be over ${WATER_SIDE_MAX} cells wide`, true); return null; }
  const m = new Uint8Array(W * H);
  for (let j = 0; j < w.H; j++) m.set(w.maskArr.subarray(j * w.W, (j + 1) * w.W), (j + addD) * W + addL);
  const M = w.m.slice();
  // rows of the matrix: x axis (0..2), y axis (4..6), translation (12..14)
  for (let k = 0; k < 3; k++) M[12 + k] -= (addL * M[k] + addD * M[4 + k]) * cell;
  Object.assign(w, { W, H, m: M, maskArr: m, grown: true });
  return [addL, addD];
}
/* the height of each water area: the surface is the area's local z = 0, so its height is
   the matrix translation z (every shipped area is flat). The whole area moves. */
function setWaterHeight(bi, z) {
  const w = V.waterData.bodies[bi];
  if (!isFinite(z) || Math.abs(z - w.m[14]) < 1e-4) return;
  waterSnapshot();
  w.m = w.m.slice(); w.m[14] = z; w.grown = true;   // grown: W, H and the matrix are saved
  V.waterDirty.add(bi); V.waterSel = bi;
  buildWater(); renderWorldTab();
}
/* delete a water area: every one of its cells off (the area stays in the file, empty; the
   game draws nothing there and nothing floats on it). Undo and Save water as for painting. */
function deleteWaterArea(bi) {
  const w = V.waterData.bodies[bi];
  if (!w.maskArr.some(c => c)) { toast(`Area ${bi + 1} has no water already`); return; }
  if (!confirm(`Delete water area ${bi + 1} (${w.maskArr.reduce((a, c) => a + (c ? 1 : 0), 0)} cells)?\n\nIts water goes; Undo takes it back until you leave, and Save water keeps it.`)) return;
  waterSnapshot();
  w.maskArr = new Uint8Array(w.W * w.H);
  V.waterDirty.add(bi); V.waterSel = bi;
  buildWater(); renderWorldTab();
  toast(`Water area ${bi + 1} emptied: Save water to keep it`);
}
function waterHeights() {
  const rows = V.waterData.bodies.map((w, bi) => {
    const inp = el('input', { type: 'number', step: 0.5, value: +w.m[14].toFixed(2), style: 'width:80px',
      title: 'Height of this water area’s surface (the whole area moves)' });
    inp.onchange = () => setWaterHeight(bi, parseFloat(inp.value));
    const nudge = d => el('button', { class: 'small', title: (d > 0 ? 'Raise' : 'Lower') + ' by 1 (Shift+click: 5)', onclick: e => setWaterHeight(bi, w.m[14] + d * (e.shiftKey ? 5 : 1)) }, d > 0 ? '▲' : '▼');
    const look = el('button', { class: 'small', title: 'Point the camera at this area', onclick: () => {
      const cell = V.waterData.cell || 16;
      const M = fromRows([w.m.slice(0, 4), w.m.slice(4, 8), w.m.slice(8, 12), w.m.slice(12, 16)]);
      const c = new THREE.Vector3(w.W * cell / 2, w.H * cell / 2, 0).applyMatrix4(M);
      const r = Math.max(w.W, w.H) * cell;
      V.camera.position.set(c.x - r * 0.4, c.y - r * 0.4, c.z + r * 0.5); V.controls.target.copy(c); V.controls.update();
      V.waterSel = bi; renderWorldTab();
    } }, 'Show');
    const empty = !w.maskArr || !w.maskArr.some(c => c);
    const del = el('button', { class: 'small danger', disabled: empty, title: 'Delete this water area (all its cells off)', onclick: () => deleteWaterArea(bi) }, 'Delete');
    return el('div', { class: 'row gap', style: 'align-items:center' + (V.waterSel === bi ? ';font-weight:bold' : '') },
      el('span', { class: 'small', style: 'min-width:90px' }, `Area ${bi + 1} (${w.W}×${w.H})` + (empty ? ' · empty' : '')), inp, nudge(-1), nudge(1), look, del);
  });
  return el('div', { style: 'margin-top:8px' }, el('div', { class: 'small dim' }, 'Height of each area (Delete empties an area)'), ...rows);
}
function waterSnapshot() {
  // one undo step per stroke: every body's cells and which bodies were unsaved
  if (!V.waterData) return;
  V.waterUndo = V.waterUndo || [];
  V.waterUndo.push({ bodies: V.waterData.bodies.map(w => ({ W: w.W, H: w.H, m: w.m.slice(), grown: w.grown, maskArr: w.maskArr.slice() })), dirty: new Set(V.waterDirty) });
  if (V.waterUndo.length > 50) V.waterUndo.shift();
}
function undoWater() {
  const st = (V.waterUndo || []).pop();
  if (!st) return;
  st.bodies.forEach((b, bi) => { Object.assign(V.waterData.bodies[bi], b); });
  V.waterDirty = st.dirty;
  buildWater(); renderWorldTab();
}
async function saveWater() {
  for (const bi of V.waterDirty) {
    const w = V.waterData.bodies[bi];
    let s = ''; w.maskArr.forEach(c => s += String.fromCharCode(c));
    const r = w.grown ? await call('water_save', LV.data.code, bi, btoa(s), w.W, w.H, w.m)
      : await call('water_save', LV.data.code, bi, btoa(s));
    if (r && r.error) return;
    w.grown = false;
  }
  V.waterDirty.clear(); V.waterUndo = []; refreshState(); renderWorldTab(); toast('Water saved');
}

/* ---------------------------------------------------------------- object markers */
/* An object's HPR as the game turns it (vkMatrix::makeHPR): heading about Z, pitch about X,
   roll about Y, in that nesting - three.js Euler order ZXY. */
function setHPR(o, hpr) {
  o.rotation.set((hpr[1] || 0) * Math.PI / 180, (hpr[2] || 0) * Math.PI / 180, (hpr[0] || 0) * Math.PI / 180, 'ZXY');
}
const SNAP = 22.5;          // Ctrl while turning: 22.5 degree steps
const MARK = 0.25;          // marker size (a quarter of the first versions')
const GEO = {
  ball: new THREE.SphereGeometry(2.6 * MARK, 14, 10),
  cone: new THREE.ConeGeometry(2.2 * MARK, 7 * MARK, 12),
  box: new THREE.BoxGeometry(3 * MARK, 3 * MARK, 3 * MARK),
  pin: new THREE.CylinderGeometry(0.1, 0.1, 1, 6).rotateX(Math.PI / 2).translate(0, 0, 0.5),
};
const matCache = {};
function colMat(hex, sel) {
  const k = hex + (sel ? 's' : '');
  return matCache[k] || (matCache[k] = new THREE.MeshBasicMaterial({ color: sel ? 0xffffff : hex, depthTest: !sel, transparent: sel }));
}
const selBoxMat = new THREE.LineBasicMaterial({ color: 0xffffff, depthTest: false, transparent: true });

function buildMarkers() {
  for (const c of [...V.markers.children]) { V.markers.remove(c); if (c.userData.own) c.geometry.dispose(); }
  if (!LV.data) return;
  const lineMat = new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.5 });
  LV.blocks.forEach((b, bi) => {
    if (LV.hidden.has(dispKind(b))) return;
    const sel = LV.multi.has(bi);
    const col = new THREE.Color(blockColor(b)).getHex();
    let main = null, L = null, R = null;
    b.fields.forEach((f, fi) => {
      if (!POINT_KEYS.includes(f[0])) return;
      const p = parseXYZ(f[1]); if (!p) return;
      const v = new THREE.Vector3(p[0], p[1], p[2] || 0);
      let m = null;
      if (f[0] === 'XYZ') {
        main = v;
        const hpr = parseXYZ(getField(b, 'HPR'));
        const names = V.show.models ? modelsFor(b) : [];
        if (names.length && names.every(n => template(n))) {
          m = new THREE.Group();
          for (const n of names) m.add(template(n).clone());
          m.position.copy(v);
          if (hpr) setHPR(m, hpr);
          m.traverse(o => { o.userData = { bi, fi }; });
          if (sel) {
            const bx = new THREE.Box3().setFromObject(m);
            const h = new THREE.Box3Helper(bx); h.material = selBoxMat; h.userData = { line: true, own: true }; V.markers.add(h);
          }
        } else if (hpr && b.kind !== 'Target' && b.kind !== 'Pfx') {
          m = new THREE.Mesh(GEO.cone, colMat(col, sel));
          m.position.copy(v).add(new THREE.Vector3(0, 0, 2));
          setHPR(m, hpr);                          // cone points +Y at heading 0
        } else {
          m = new THREE.Mesh(GEO.ball, colMat(col, sel));
          m.position.copy(v).add(new THREE.Vector3(0, 0, 2));
        }
      } else if (/Trig/.test(f[0])) {
        m = new THREE.Mesh(GEO.box, colMat(col, sel)); m.scale.setScalar(sel ? 1 : 0.7);
        m.position.copy(v).add(new THREE.Vector3(0, 0, 2));
      } else {
        m = new THREE.Mesh(GEO.ball, colMat(col, sel)); m.scale.setScalar(0.7);
        m.position.copy(v).add(new THREE.Vector3(0, 0, 2));
        if (f[0] === 'LeftXYZ') L = v; if (f[0] === 'RightXYZ') R = v;
      }
      m.userData = { bi, fi };
      if (sel) m.renderOrder = 5;
      V.markers.add(m);
      if (!(m instanceof THREE.Group)) {
        const pole = new THREE.Mesh(GEO.pin, colMat(col, false));
        pole.position.copy(v); pole.scale.set(1, 1, 2); pole.userData = { bi, fi };
        V.markers.add(pole);
      }
    });
    const pts = [];
    if (L && R) pts.push([L, R]);
    if (sel && main) b.fields.forEach(f => { if (/Trig|EXYZ/.test(f[0])) { const p = parseXYZ(f[1]); if (p) pts.push([main, new THREE.Vector3(p[0], p[1], p[2] || 0)]); } });
    for (const [a, c] of pts) {
      const g = new THREE.BufferGeometry().setFromPoints([a.clone().setZ(a.z + 2), c.clone().setZ(c.z + 2)]);
      const l = new THREE.Line(g, (L && R && a === L) ? new THREE.LineBasicMaterial({ color: col }) : lineMat);
      l.userData = { line: true, own: true }; V.markers.add(l);
    }
  });
  placeGizmo();
}

/* ---------------------------------------------------------------- picking */
const ray = new THREE.Raycaster();
function setRay(e) {
  const r = V.renderer.domElement.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), V.camera);
}
function raycastWorld(e) {
  setRay(e);
  const h = ray.intersectObjects(V.world.children, false);
  return h[0] || null;
}
function pick(e) {
  if (V.placing) return;
  if (V.pickMode === 'ai') { V.ai.click(e); return; }
  if (V.pickMode === 'prefabs') { placePrefabAt(e); return; }
  if (e.ctrlKey && V.pickMode !== 'surfaces') { ctrlDuplicate(e); return; }
  if (V.mixed) dropMixed();
  dropEverything();
  setRay(e);
  if (V.allMode) {
    // whatever is nearest under the cursor: an object marker, a prop or a surface
    const cands = [];
    const hm = V.markers.visible ? ray.intersectObjects(V.markers.children.filter(c => !c.userData.line), true)[0] : null;
    if (hm && hm.object.userData.bi !== undefined) cands.push(['objects', hm.distance - 3]);   // markers win close calls
    const hp = V.props.visible ? ray.intersectObjects(V.props.children, true)[0] : null;
    if (hp) cands.push(['props', hp.distance]);
    const hs = ray.intersectObjects(V.world.children, false)[0];
    if (hs) cands.push(['surfaces', hs.distance]);
    cands.sort((a, b) => a[1] - b[1]);
    const want = cands.length ? cands[0][0] : V.pickMode;
    if (want !== V.pickMode) switchSub(want);
  }
  if (V.pickMode === 'objects') {
    const hits = ray.intersectObjects(V.markers.children.filter(c => !c.userData.line), true);
    if (hits.length) {
      const { bi, fi } = hits[0].object.userData;
      if (bi === undefined) return;
      V.selField = fi;
      if (e.shiftKey || e.metaKey) { select(bi, false, 'toggle'); V.dirtyMarkers = true; return; }
      if (LV.sel !== bi) { if (LV.multi.has(bi)) { LV.sel = bi; renderObjList(); renderEditor(); updateSelInfo(); V.dirtyMarkers = true; } else select(bi); }
      else V.dirtyMarkers = true;
      return;
    }
    if (LV.sel >= 0 && !e.shiftKey) { select(-1); V.gizmo.detach(); }
    return;
  }
  if (V.pickMode === 'props') {
    const h = ray.intersectObjects(V.props.children, true)[0];
    let o = h && h.object;
    while (o && !o.userData.prop) o = o.parent;
    if (o && e.shiftKey && V.propSel) {
      if (V.propSel.has(o)) V.propSel.delete(o); else V.propSel.add(o);
      if (V.selProp && !V.propSel.has(V.selProp)) V.propSel.add(V.selProp);
      showPropSel(); return;
    }
    selectProp(o || null);
    return;
  }
  if (V.pickMode !== 'surfaces') return;
  const hit = ray.intersectObjects(V.world.children, false)[0];
  const add = e.shiftKey || e.ctrlKey;
  if (!hit) { if (!add) { clearSurfaceSel(); renderWorldTab(); } return; }
  const gi = hit.object.userData.group;
  const G = V.groups[gi];
  const vi = hit.object.geometry.index.getX(hit.faceIndex * 3);
  const r = G.ranges.find(([, s, n]) => vi >= s && vi < s + n);
  if (!r) return;
  if (!add) V.sel.clear();
  if (add && V.sel.has(r[0])) V.sel.delete(r[0]); else V.sel.set(r[0], { gi, start: r[1], n: r[2] });
  updateHighlight();
  renderWorldTab();
}

/* ---------------------------------------------------------------- Ctrl+click: a copy at the cursor */
async function ctrlDuplicate(e) {
  const nObj = LV.sel >= 0 ? LV.multi.size : 0;
  const nProp = V.pickMode === 'props' && V.propSel ? V.propSel.size : 0;
  if (V.mixed || nObj + nProp !== 1) return;                 // only with exactly one selected
  const hit = raycastWorld(e);
  if (!hit) return;
  const q = hit.point;
  if (nProp === 1) {
    const o = [...V.propSel][0];
    const at = new THREE.Vector3().setFromMatrixPosition(o.matrix);
    const r = await call('prop_duplicate', LV.data.code, LV.data.mp, o.userData.prop.moff, [q.x - at.x, q.y - at.y, q.z - at.z]);
    if (!r || r.error) return;
    selectProp(null); await loadLevel(true); refreshState();
    const n = V.props.children.find(c => c.userData.prop && c.userData.prop.moff === r.moff);
    if (n) selectProp(n);
    toast('Prop copied to the cursor');
    return;
  }
  const b = LV.blocks[LV.sel];
  const base = parseXYZ(getField(b, 'XYZ')) || parseXYZ(getField(b, 'LeftXYZ'));
  if (!base) return;
  const d = [q.x - base[0], q.y - base[1], q.z - (base[2] || 0)];
  const c = { kind: b.kind, index: -1, pre: '\n', fields: b.fields.map(f => [...f]) };
  for (const f of c.fields) if (POINT_KEYS.includes(f[0])) {
    const p = parseXYZ(f[1]);
    if (p) { p[0] += d[0]; p[1] += d[1]; if (p.length > 2) p[2] += d[2]; f[1] = p.map(fmt6).join(' '); }
  }
  const at = LV.sel + 1;
  LV.blocks.splice(at, 0, c);
  renumber();
  select(at);                                                // the copy is selected, the original not
  lvSetDirty(true); V.dirtyMarkers = true;
  toast(`${b.kind} copied to the cursor (Save level keeps it)`);
}

/* ---------------------------------------------------------------- box select (Shift + drag) */
function projectTo(v, r) {
  const n = v.clone().project(V.camera);
  if (n.z > 1 || n.z < -1) return null;
  return [r.left + (n.x + 1) / 2 * r.width, r.top + (1 - n.y) / 2 * r.height];
}
function boxSelect(x0, y0, x1, y1) {
  const r = V.renderer.domElement.getBoundingClientRect();
  const [lx, hx, ly, hy] = [Math.min(x0, x1), Math.max(x0, x1), Math.min(y0, y1), Math.max(y0, y1)];
  const inside = v => { const s = projectTo(v, r); return s && s[0] >= lx && s[0] <= hx && s[1] >= ly && s[1] <= hy; };
  const objs = [];
  if (V.markers.visible) LV.blocks.forEach((b, bi) => {
    if (LV.hidden.has(dispKind(b))) return;
    for (const f of b.fields) if (POINT_KEYS.includes(f[0])) {
      const p = parseXYZ(f[1]);
      if (p && inside(new THREE.Vector3(p[0], p[1], (p[2] || 0) + 2))) { objs.push(bi); return; }
    }
  });
  const props = V.props.visible ? V.props.children.filter(o => o.userData.prop && inside(new THREE.Vector3().setFromMatrixPosition(o.matrix))) : [];
  if (V.mixed) dropMixed();
  if (!objs.length && !props.length) { toast('Nothing inside the box'); return; }
  if (!props.length) {
    if (V.pickMode !== 'objects') switchSub('objects');
    LV.xsel = null; LV.multi = new Set(objs); LV.sel = objs[objs.length - 1]; LV.anchor = LV.sel;
    renderObjList(); renderEditor(); updateSelInfo(); drawMap(); V.dirtyMarkers = true;
  } else if (!objs.length) {
    if (V.pickMode !== 'props') switchSub('props');
    V.propSel = new Set(props); showPropSel();
  } else {
    // objects and props together: one gizmo at their centre moves (and turns) all of them
    if (V.pickMode !== 'objects') switchSub('objects');
    LV.xsel = null; LV.multi = new Set(objs); LV.sel = objs[objs.length - 1]; LV.anchor = LV.sel;
    V.propSel = new Set(props); V.mixed = true;
    clearPropBoxes();
    for (const o of props) {
      const bx = new THREE.BoxHelper(o, 0xffd23f); bx.material.depthTest = false; bx.renderOrder = 10;
      V.scene.add(bx); V.propBoxes.push(bx);
    }
    renderObjList(); renderEditor(); updateSelInfo(); drawMap(); V.dirtyMarkers = true;
    attachMixedGizmo();
    renderWorldTab();
  }
  toast(`Selected ${objs.length} object${objs.length === 1 ? '' : 's'}` + (props.length ? ` and ${props.length} prop${props.length === 1 ? '' : 's'}` : '') + '. Shift+P makes a prefab of them.');
}
function mixedPoints() {
  const pts = [];
  for (const bi of LV.multi) {
    const b = LV.blocks[bi]; if (!b) continue;
    const p = parseXYZ(getField(b, 'XYZ')) || parseXYZ(getField(b, 'LeftXYZ'));
    if (p) pts.push(new THREE.Vector3(p[0], p[1], p[2] || 0));
  }
  for (const o of V.propSel || []) pts.push(new THREE.Vector3().setFromMatrixPosition(o.matrix));
  return pts;
}
function attachMixedGizmo() {
  const pts = mixedPoints();
  if (!pts.length) { V.gizmo.detach(); return; }
  const c = pts.reduce((a, p) => a.add(p), new THREE.Vector3()).multiplyScalar(1 / pts.length);
  V.gizmoTarget.position.copy(c); V.gizmoTarget.quaternion.identity(); V.gizmoTarget.scale.set(1, 1, 1);
  V.gizmoTarget.updateMatrixWorld();
  if (V.gizmo.mode === 'scale') V.gizmo.setMode('translate');
  V.gizmo.attach(V.gizmoTarget);
}
function dropMixed() {
  V.mixed = false; V.mix0 = null;
  clearPropBoxes(); V.propSel = new Set();
  V.gizmo.detach();
}
function mixedDrag(start) {
  V.gizmoTarget.updateMatrixWorld();
  if (start) {
    V.M0 = V.gizmoTarget.matrixWorld.clone();
    V.mix0 = { blocks: [...LV.multi].map(bi => [bi, LV.blocks[bi].fields.map(f => [...f])]),
               props: new Map([...V.propSel].map(o => [o, o.matrix.clone()])) };
    return;
  }
  if (!V.M0 || !V.mix0) return;
  V.M0 = null;
  V.propM0 = V.mix0.props;
  commitProps().then(() => { if (V.mixed) attachMixedGizmo(); });
  V.mix0 = null;
  lvSetDirty(true); renderEditor(); renderObjList(); drawMap();
}
function mixedChange() {
  if (!V.M0 || !V.mix0) return;
  V.gizmoTarget.updateMatrixWorld();
  const W = V.gizmoTarget.matrixWorld.clone().multiply(V.M0.clone().invert());
  for (const [o, m0] of V.mix0.props) { o.matrix.copy(propDragMatrix(m0)); o.updateMatrixWorld(true); }
  const dh = Math.atan2(W.elements[1], W.elements[0]) * 180 / Math.PI;     // the turn about Z
  for (const [bi, f0] of V.mix0.blocks) {
    const b = LV.blocks[bi]; if (!b) continue;
    b.fields.forEach((f, k) => {
      if (POINT_KEYS.includes(f[0])) {
        const p = parseXYZ(f0[k][1]); if (!p) return;
        const v = new THREE.Vector3(p[0], p[1], p[2] || 0).applyMatrix4(W);
        f[1] = [v.x, v.y, v.z].map(fmt6).join(' ');
      } else if (f[0] === 'HPR' && V.gizmo.mode === 'rotate') {
        const h = parseXYZ(f0[k][1]); if (!h) return;
        h[0] = ((h[0] + dh + 180) % 360 + 360) % 360 - 180;
        f[1] = h.map(fmt6).join(' ');
      }
    });
  }
  updatePropBoxes();
  V.dirtyMarkers = true;
}

/* ---------------------------------------------------------------- prefabs */
function startPrefab() {
  const objs = LV.sel >= 0 ? [...LV.multi] : [];
  const props = (V.mixed || V.pickMode === 'props') && V.propSel ? [...V.propSel] : [];
  if (objs.length + props.length < 2) { toast('Select more than one object first (Shift+click, or Shift+drag a box)', true); return; }
  V.prefabDraft = { objs, props };
  renderWorldTab();
  document.querySelector('#sideTabs [data-tab="world"]')?.click();
  setTimeout(() => { const i = document.getElementById('prefabName'); if (i) { i.focus(); i.select(); } }, 50);
}
async function createPrefab(name) {
  const D = V.prefabDraft; if (!D) return;
  const pts = [];
  const items = [];
  for (const bi of D.objs) { const b = LV.blocks[bi]; if (!b) continue; const p = parseXYZ(getField(b, 'XYZ')) || parseXYZ(getField(b, 'LeftXYZ')); if (p) pts.push(p); }
  for (const o of D.props) { const t = new THREE.Vector3().setFromMatrixPosition(o.matrix); pts.push([t.x, t.y, t.z]); }
  if (!pts.length) return;
  const c = [0, 1, 2].map(k => pts.reduce((a, p) => a + (p[k] || 0), 0) / pts.length);
  for (const bi of D.objs) {
    const b = LV.blocks[bi]; if (!b) continue;
    items.push({ type: 'object', kind: b.kind, fields: b.fields.map(f => {
      if (!POINT_KEYS.includes(f[0])) return [...f];
      const p = parseXYZ(f[1]); if (!p) return [...f];
      return [f[0], p.map((v, k) => fmt6(v - (c[k] || 0))).join(' ')];
    }) });
  }
  for (const o of D.props) {
    const m = o.matrix.clone();
    m.elements[12] -= c[0]; m.elements[13] -= c[1]; m.elements[14] -= c[2];
    items.push({ type: 'prop', code: LV.data.code, model: o.userData.prop.model, m: rowsOf(m) });
  }
  const r = await call('prefab_save', name || 'New Prefab', items);
  if (!r || r.error) return;
  V.prefabDraft = null;
  V.prefabs = r.prefabs;
  toast(`Prefab "${name}" made (${items.length} pieces): find it under Click picks \u2192 Prefabs`);
  window.V3D.setPickMode('prefabs');
}
async function placePrefabAt(e) {
  const P = V.prefabPlacing; if (!P) return;
  const hit = raycastWorld(e); if (!hit) return;
  const q = [hit.point.x, hit.point.y, hit.point.z];
  const blocks = [];
  for (const it of P.items) if (it.type === 'object') {
    blocks.push({ kind: it.kind, index: -1, pre: '\n', fields: it.fields.map(f => {
      if (!POINT_KEYS.includes(f[0])) return [...f];
      const p = parseXYZ(f[1]); if (!p) return [...f];
      return [f[0], p.map((v, k) => fmt6(v + (q[k] || 0))).join(' ')];
    }) });
  }
  const props = P.items.filter(it => it.type === 'prop');
  if (blocks.length) {
    const at = LV.blocks.length;
    LV.blocks.push(...blocks);
    renumber();
    LV.multi = new Set(blocks.map((_b, k) => at + k)); LV.sel = at + blocks.length - 1;
    lvSetDirty(true); renderObjList(); renderEditor(); updateSelInfo(); drawMap(); V.dirtyMarkers = true;
  }
  if (props.length) {
    setStatus(`Placing ${props.length} prop${props.length === 1 ? '' : 's'}\u2026`);
    try {
      for (const it of props) {
        const m = fromRows(it.m);
        m.elements[12] += q[0]; m.elements[13] += q[1]; m.elements[14] += q[2];
        await call('prop_add', LV.data.code, LV.data.mp, it.code, it.model, rowsOf(m), false);
      }
    } finally { setStatus(''); }
    await loadLevel(true); refreshState();
  }
  toast(`"${P.name}" placed` + (blocks.length ? ` (${blocks.length} objects: Save level keeps them)` : '') + '. Click again for another copy, Esc to stop.');
}
function prefabsPanel() {
  const sec = section('Prefabs');
  const list = el('div', { class: 'proplist' });
  const fill = () => {
    list.innerHTML = '';
    const all = V.prefabs || [];
    if (!all.length) list.append(el('p', { class: 'hint' }, 'No prefabs yet. Select several objects and props (Shift+click, or Shift+drag a box), then Shift+P.'));
    for (const pf of all) {
      const nO = pf.items.filter(i => i.type === 'object').length, nP = pf.items.length - nO;
      list.append(el('div', { class: 'row gap proprow' + (V.prefabPlacing && V.prefabPlacing.name === pf.name ? ' on' : '') },
        el('span', { class: 'link', style: 'flex:1', title: 'Click, then click in the world to place a copy', onclick: () => { V.prefabPlacing = pf; renderWorldTab(); toast(`Click in the world to place "${pf.name}"; Esc to stop`); } },
          `${pf.name}`, el('span', { class: 'dim small' }, `  ${nO} objects \u00b7 ${nP} props`)),
        el('button', { class: 'danger', title: 'Delete this prefab', onclick: async () => {
          if (!confirm(`Delete the prefab "${pf.name}"?`)) return;
          const r = await call('prefab_delete', pf.name);
          if (r && !r.error) { V.prefabs = r.prefabs; if (V.prefabPlacing && V.prefabPlacing.name === pf.name) V.prefabPlacing = null; renderWorldTab(); }
        } }, '\u00d7')));
    }
  };
  if (!V.prefabs) call('prefab_list').then(r => { V.prefabs = (r && r.prefabs) || []; fill(); }); else fill();
  sec.append(list, el('p', { class: 'hint' }, V.prefabPlacing ? `Placing "${V.prefabPlacing.name}": click in the world for a copy at that spot; Esc to stop. Objects need Save level; props are saved straight away (models from other levels are copied in).`
    : 'Pick a prefab, then click in the world to place copies. Prefabs are kept for every level.'));
  return sec;
}

/* ---------------------------------------------------------------- props (placed _ext models) */
function selectProp(o) {
  if (V.propBox) { V.scene.remove(V.propBox); V.propBox = null; }
  clearPropBoxes();
  V.propSel = new Set(o ? [o] : []);
  V.selProp = o;
  syncPropList();
  if (!o) { V.gizmo.detach(); renderWorldTab(); return; }
  attachPropGizmo();
  V.propBox = new THREE.BoxHelper(o, 0xffd23f); V.propBox.material.depthTest = false; V.propBox.renderOrder = 10;
  V.scene.add(V.propBox);
  renderWorldTab();
}
/* The gizmo for the selected props: at their centre, on the world axes (not a prop's own
   turn), so one or many props move, turn and scale together. */
function propCentre() {
  const c = new THREE.Vector3(); let n = 0;
  for (const o of V.propSel || []) { c.add(new THREE.Vector3().setFromMatrixPosition(o.matrix)); n++; }
  return n ? c.multiplyScalar(1 / n) : c;
}
function attachPropGizmo() {
  if (!V.propSel || !V.propSel.size) { V.gizmo.detach(); return; }
  V.gizmoTarget.position.copy(propCentre());
  V.gizmoTarget.quaternion.identity(); V.gizmoTarget.scale.set(1, 1, 1);
  V.gizmoTarget.updateMatrixWorld();
  V.gizmo.attach(V.gizmoTarget);
}
/* A prop's matrix now, from its matrix when the drag began. Move and turn: the gizmo's change
   about the centre. Scale: the positions spread from the centre and every prop grows along
   its own axes (so a turned prop is not skewed). */
function propDragMatrix(m0) {
  const G = V.gizmoTarget; G.updateMatrixWorld();
  if (V.gizmo.mode === 'scale') {
    const c = new THREE.Vector3().setFromMatrixPosition(V.M0);
    const p = new THREE.Vector3().setFromMatrixPosition(m0).sub(c).multiply(G.scale).add(c);
    return m0.clone().multiply(new THREE.Matrix4().makeScale(G.scale.x, G.scale.y, G.scale.z)).setPosition(p);
  }
  return G.matrixWorld.clone().multiply(V.M0.clone().invert()).multiply(m0);
}
async function commitProps() {
  const M0 = V.propM0; V.propM0 = null;
  if (!M0) return;
  const items = [];
  for (const [o, m0] of M0) {
    const W = o.matrix.clone().multiply(m0.clone().invert());
    items.push([o.userData.prop.moff, o.userData.prop.twin ?? null, rowsOf(W)]);
  }
  try {
    await call('prop_transform_many', LV.data.code, LV.data.mp, items);
  } catch (e) {      // not saved: put them back
    for (const [o, m0] of M0) { o.matrix.copy(m0); o.updateMatrixWorld(true); }
  }
  for (const o of M0.keys()) o.userData.prop.m = rowsOf(o.matrix);
  attachPropGizmo(); updatePropBoxes();
  refreshState(); renderWorldTab();
  if (window.reloadExtras) window.reloadExtras();       // the Objects list shows the new places
  toast(items.length > 1 ? `${items.length} props moved (saved)` : 'Prop moved (saved)');
}
function updatePropBoxes() {
  if (V.propBox) V.propBox.update();
  for (const b of V.propBoxes || []) b.update();
}
/* The Objects list shows the same props as selected (and forgets deleted ones). */
function syncPropList() {
  if (window.syncPropSel) window.syncPropSel([...(V.propSel || [])].map(o => o.userData.prop.moff));
}
async function deletePropSelection() {
  if (V.propSel && V.propSel.size > 1) return deleteManyProps();
  if (V.selProp) return deleteProp();
}
/* Props added here (from the Library, duplicated, or moved): not where the shipped level
   has them. A list to find, select and delete them. */
function addedPropsSection() {
  const objs = V.props.children.filter(o => o.userData.prop && o.userData.prop.added);
  const sec = section(`Props added or moved (${objs.length})`);
  if (!objs.length) {
    sec.append(el('p', { class: 'hint' }, 'Props you add from the Library, duplicate or move are listed here.'));
    return sec;
  }
  const byModel = new Map();
  for (const o of objs) {
    const n = o.userData.prop.model.split(/[\\/]/).pop();
    if (!byModel.has(n)) byModel.set(n, []);
    byModel.get(n).push(o);
  }
  const list = el('div', { class: 'proplist' });
  for (const [n, os] of [...byModel].sort((a, b) => a[0].localeCompare(b[0]))) {
    list.append(el('div', { class: 'small dim', style: 'margin-top:4px' }, `${n} \u00d7 ${os.length}`));
    os.forEach((o, i) => {
      const p = new THREE.Vector3().setFromMatrixPosition(o.matrix);
      list.append(el('div', { class: 'row gap proprow' + (V.selProp === o ? ' on' : '') },
        el('button', { class: 'grow', title: 'Select it and fly there', onclick: () => {
          if (V.pickMode !== 'props') window.V3D.setPickMode('props');
          selectProp(o); focusOn(p.clone(), 60);
        } }, `#${i + 1}  ${p.x.toFixed(0)}, ${p.y.toFixed(0)}, ${p.z.toFixed(0)}`),
        el('button', { class: 'danger', title: 'Delete this prop', onclick: async () => { selectProp(o); await deleteProp(); } }, '\u00d7')));
    });
  }
  sec.append(list, el('p', { class: 'hint' }, 'Grouped by model; the numbers are where each one stands. A moved prop of the level counts as added (it is no longer where the level had it).'));
  return sec;
}
async function commitProp(Wcol) {
  const o = V.selProp; if (!o) return;
  const inst = o.userData.prop;
  await call('prop_transform', LV.data.code, LV.data.mp, inst.moff, inst.twin, rowsOf(Wcol));
  inst.m = rowsOf(o.matrix);
  refreshState(); renderWorldTab();
}
function hideProp() {
  const o = V.selProp; if (!o) return;
  const p = new THREE.Vector3().setFromMatrixPosition(o.matrix);
  const W = new THREE.Matrix4().makeTranslation(p.x, p.y, p.z).multiply(new THREE.Matrix4().makeScale(0.001, 0.001, 0.001)).multiply(new THREE.Matrix4().makeTranslation(-p.x, -p.y, -p.z));
  o.matrix.premultiply(W); o.updateMatrixWorld(true);
  commitProp(W).then(() => { toast('Prop hidden (shrunk to nothing). Undo by scaling it back up or reverting the D.PCK file on Home.'); selectProp(null); });
}

async function deleteProp() {
  const o = V.selProp; if (!o) return;
  const inst = o.userData.prop;
  const r = await API.prop_delete(LV.data.code, LV.data.mp, inst.moff);
  if (r && r.error) {
    // props inside groups cannot be taken out of the list: shrink it to nothing instead
    const p = new THREE.Vector3().setFromMatrixPosition(o.matrix);
    const W = new THREE.Matrix4().makeTranslation(p.x, p.y, p.z).multiply(new THREE.Matrix4().makeScale(0.001, 0.001, 0.001)).multiply(new THREE.Matrix4().makeTranslation(-p.x, -p.y, -p.z));
    await call('prop_transform', LV.data.code, LV.data.mp, inst.moff, inst.twin, rowsOf(W));
    o.matrix.premultiply(W); o.updateMatrixWorld(true); inst.m = rowsOf(o.matrix);
    selectProp(null); refreshState();
    toast('That prop is part of a group and cannot be removed from it, so it was hidden (shrunk to nothing) instead');
    return;
  }
  selectProp(null); await loadLevel(true); refreshState(); renderWorldTab();
  toast('Prop deleted');
}
async function duplicateProp() {
  const o = V.selProp; if (!o) return;
  const inst = o.userData.prop;
  const box = new THREE.Box3().setFromObject(o);
  const w = Math.max(2, (box.max.x - box.min.x) * 1.2);
  await call('prop_duplicate', LV.data.code, LV.data.mp, inst.moff, [w, 0, 0]);
  selectProp(null); await loadLevel(true); refreshState(); renderWorldTab();
  toast('Prop duplicated (placed beside the original)');
}

/* ---------------------------------------------------------------- All mode, select all, multi props */
function switchSub(m) { window.V3D._switch(m); }
function selectAll3d() {
  if (!V.visible) return false;
  if (V.allMode) { selectEverything(); return true; }
  if (V.pickMode === 'objects') { selectAllObjects(); V.dirtyMarkers = true; return true; }
  if (V.pickMode === 'surfaces') {
    V.sel.clear();
    V.groups.forEach((G, gi) => { for (const r of G.ranges) V.sel.set(r[0], { gi, start: r[1], n: r[2] }); });
    updateHighlight(); renderWorldTab();
    toast(`Selected all ${V.sel.size} surfaces`);
    return true;
  }
  if (V.pickMode === 'props') {
    if (!V.props.visible) { V.show.props = true; V.props.visible = true; }
    selectProp(null);
    V.propSel = new Set(V.props.children.filter(o => o.userData.prop));
    showPropSel();
    toast(`Selected all ${V.propSel.size} props`);
    return true;
  }
  toast('Nothing to select in Water mode');
  return true;
}
function selectEverything() {
  selectAllObjects();
  V.sel.clear();
  V.groups.forEach((G, gi) => { for (const r of G.ranges) V.sel.set(r[0], { gi, start: r[1], n: r[2] }); });
  updateHighlight();
  if (!V.props.visible) { V.show.props = true; V.props.visible = true; }
  clearPropBoxes(); V.gizmo.detach(); V.selProp = null;
  V.propSel = new Set(V.props.children.filter(o => o.userData.prop));
  V.everything = true; V.dirtyMarkers = true;
  renderWorldTab();
  toast(`Selected everything: ${LV.multi.size} objects, ${V.sel.size} surfaces, ${V.propSel.size} props`);
}
function dropEverything() {
  if (!V.everything) return;
  V.everything = false; V.sel.clear(); updateHighlight(); V.propSel = new Set();
}
function resizeControls(note) {
  const cur = (LV.data && LV.data.size) || 1;
  const f = el('input', { type: 'number', value: cur === 1 ? 2 : cur, min: 0.2, max: 10, step: 0.1, style: 'width:70px' });
  const both = el('input', { type: 'checkbox' }); both.checked = true;
  return el('div', {},
    el('p', { class: cur === 1 ? 'small dim' : 'small' }, cur === 1 ? 'Now: original size' : `Now: x${+cur.toFixed(3)} of the original`),
    el('div', { class: 'row gap' }, el('label', { class: 'small', title: 'Size compared with the original level: 2 = twice as big, 1 = back to normal' }, 'New size x', f),
      el('label', { class: 'small' }, both, ' also the 2-player version')),
    el('p', { class: 'hint' }, note + ' The size is always measured against the original, so pressing it twice does not stack.'),
    el('button', { class: 'primary', onclick: () => resizeLevel(+f.value, both.checked) }, 'Scale everything'));
}
async function resizeLevel(f, both) {
  if (!(f >= 0.2 && f <= 10)) return toast('Use a size between 0.2 and 10', true);
  const cur = (LV.data && LV.data.size) || 1;
  if (Math.abs(f - cur) < 1e-3) return toast(`The level is already x${f}`, true);
  if (LV.dirty && !confirm('This level has unsaved object changes. Scaling works on the saved files, so those changes will be lost. Continue?')) return;
  if (!confirm(`Make the whole level x${f} the original size (now x${+cur.toFixed(3)})? Geometry, collision, water, props, every object (spawns, triggers, gates), the AI driving lines and the level-intro camera all move together about the start position. (Proving Grounds: about the world centre, and the target and barrel positions the game program keeps for it are scaled too.) Revert level undoes it.`)) return;
  setStatus(`Scaling level to x${f}…`);
  let r;
  try { r = await call('level_scale', LV.data.code, f, both); } finally { setStatus(''); }
  if (!r || r.error) return toast((r && r.error) || 'Scaling failed', true);
  V.everything = false;
  lvSetDirty(false);
  const d = await call('level_load', LV.data.code, LV.data.mp);
  setLevel(d, false); refreshState();
  toast(`Level is now x${f}: ` + r.report.join('; '));
}
function clearPropBoxes() {
  for (const b of (V.propBoxes || [])) V.scene.remove(b);
  V.propBoxes = [];
}
function showPropSel() {
  clearPropBoxes();
  V.gizmo.detach();
  if (V.propSel.size <= 1) { selectProp([...V.propSel][0] || null); return; }
  if (V.propBox) { V.scene.remove(V.propBox); V.propBox = null; }
  V.selProp = null;
  for (const o of V.propSel) {
    const b = new THREE.BoxHelper(o, 0xffd23f); b.material.depthTest = false; b.renderOrder = 10;
    V.scene.add(b); V.propBoxes.push(b);
  }
  attachPropGizmo();
  syncPropList();
  renderWorldTab();
}
async function deleteManyProps() {
  const ids = [...V.propSel].map(o => o.userData.prop.moff);
  if (ids.length > 3 && !confirm(`Delete ${ids.length} props from this level?`)) return;
  const r = await call('prop_delete_many', LV.data.code, LV.data.mp, ids);
  selectProp(null); await loadLevel(true); refreshState(); renderWorldTab();
  toast(`Deleted ${r.deleted} props` + (r.skipped ? ` (${r.skipped} inside groups were left; use Hide all for those)` : ''));
}
async function hideManyProps() {
  const list = [...V.propSel];
  setStatus(`Hiding ${list.length} props…`);
  try {
    for (const o of list) {
      const p = new THREE.Vector3().setFromMatrixPosition(o.matrix);
      const W = new THREE.Matrix4().makeTranslation(p.x, p.y, p.z).multiply(new THREE.Matrix4().makeScale(0.001, 0.001, 0.001)).multiply(new THREE.Matrix4().makeTranslation(-p.x, -p.y, -p.z));
      await call('prop_transform', LV.data.code, LV.data.mp, o.userData.prop.moff, o.userData.prop.twin, rowsOf(W));
      o.matrix.premultiply(W); o.updateMatrixWorld(true);
    }
  } finally { setStatus(''); }
  selectProp(null); refreshState();
  toast(`Hid ${list.length} props (shrunk to nothing)`);
}

/* ---------------------------------------------------------------- surface list */
function surfaceList() {
  const all = [];
  V.groups.forEach((G, gi) => {
    const m = V.data.materials[G.mat];
    const tex = (m.textures[0] || '(no texture)').split('/').pop();
    const surf = V.data.surfaces[m.surface] ?? m.surface;
    for (const r of G.ranges) all.push({ id: r[0], gi, start: r[1], n: r[2], tex, surf, mat: G.mat, collide: r[3] });
  });
  all.sort((a, b) => a.id - b.id);
  const q = (V.surfQ || '').toLowerCase();
  const shown = all.filter(x => !q || `${x.id} ${x.tex} ${x.surf}`.toLowerCase().includes(q));
  const search = el('input', { placeholder: 'Filter by number, texture or collision type\u2026', value: V.surfQ || '' });
  search.oninput = () => { V.surfQ = search.value; const nb = surfaceList(); V.surfListEl.replaceWith(nb); search.focus(); };
  const list = el('div', { class: 'objlist surflist' });
  const LIMIT = 600;
  for (const x of shown.slice(0, LIMIT)) {
    list.append(el('div', {
      class: 'it' + (V.sel.has(x.id) ? ' sel' : ''), title: `material ${x.mat} \u00b7 ${x.n} vertices${x.collide ? '' : ' \u00b7 no collision'}`,
      onclick: e => {
        if (e.shiftKey && V.surfAnchor !== undefined) {
          const a = shown.findIndex(y => y.id === V.surfAnchor), b = shown.findIndex(y => y.id === x.id);
          const [lo, hi] = a < b ? [a, b] : [b, a];
          if (!e.ctrlKey) V.sel.clear();
          for (const y of shown.slice(lo, hi + 1)) V.sel.set(y.id, { gi: y.gi, start: y.start, n: y.n });
        } else if (e.ctrlKey) {
          if (V.sel.has(x.id)) V.sel.delete(x.id); else V.sel.set(x.id, { gi: x.gi, start: x.start, n: x.n });
          V.surfAnchor = x.id;
        } else {
          V.sel.clear(); V.sel.set(x.id, { gi: x.gi, start: x.start, n: x.n }); V.surfAnchor = x.id;
        }
        updateHighlight(); renderWorldTab();
      },
      ondblclick: () => { frameSelection(); },
    }, el('span', { class: 'k' }, `#${x.id}`), el('span', { class: 't' }, x.tex), el('span', { class: 'dim small', style: 'margin-left:auto' }, `${x.surf}`)));
  }
  const sec = section(`All surfaces (${all.length})`, search,
    el('p', { class: 'hint' }, 'Click selects, Ctrl+click adds, Shift+click selects the range, double-click frames. Ctrl+A selects all.' + (shown.length > LIMIT ? ` Showing the first ${LIMIT} of ${shown.length}; filter to narrow down.` : '')),
    list);
  V.surfListEl = sec;
  return sec;
}

/* ---------------------------------------------------------------- objects gizmo */
function selectedPointField() {
  if (LV.sel < 0) return -1;
  const b = LV.blocks[LV.sel];
  if (V.selField >= 0 && b.fields[V.selField] && POINT_KEYS.includes(b.fields[V.selField][0])) return V.selField;
  const i = b.fields.findIndex(f => f[0] === 'XYZ');
  return i >= 0 ? i : b.fields.findIndex(f => POINT_KEYS.includes(f[0]));
}
function placeGizmo() {
  if (V.pickMode !== 'objects' || V.placing || V.mixed) return;
  const fi = selectedPointField();
  if (fi < 0) { V.gizmo.detach(); return; }
  const b = LV.blocks[LV.sel];
  const p = parseXYZ(b.fields[fi][1]);
  if (!p) { V.gizmo.detach(); return; }
  if (!V.gizmo.dragging) {
    V.gizmoTarget.position.set(p[0], p[1], (p[2] || 0) + 2);
    const hpr = parseXYZ(getField(b, 'HPR'));
    setHPR(V.gizmoTarget, hpr && b.fields[fi][0] === 'XYZ' ? hpr : [0, 0, 0]);
    V.gizmoTarget.scale.set(1, 1, 1);
  }
  if (V.gizmo.mode === 'scale') V.gizmo.setMode('translate');
  if (V.gizmo.object !== V.gizmoTarget) V.gizmo.attach(V.gizmoTarget);
}
function groundZ(x, y, fromZ) {
  ray.set(new THREE.Vector3(x, y, fromZ + 400), new THREE.Vector3(0, 0, -1));
  ray.far = 2000;
  const h = ray.intersectObjects(V.world.children, false);
  ray.far = Infinity;
  if (!h.length) return null;
  let best = h[0];
  for (const x of h) if (Math.abs(x.point.z - fromZ) < Math.abs(best.point.z - fromZ)) best = x;
  return best.point.z;
}
function onGizmoDrag(start) {
  if (V.placing) return;
  if (V.mixed) { mixedDrag(start); return; }
  if (V.pickMode === 'props' && V.propSel && V.propSel.size) {
    V.gizmoTarget.updateMatrixWorld();
    if (start) { V.M0 = V.gizmoTarget.matrixWorld.clone(); V.propM0 = new Map([...V.propSel].map(o => [o, o.matrix.clone()])); }
    else if (V.M0) { V.M0 = null; commitProps(); }
    return;
  }
  if (V.pickMode === 'surfaces') {
    if (start) { V.gizmoTarget.updateMatrixWorld(); V.M0 = V.gizmoTarget.matrixWorld.clone(); }
    else if (V.M0) commitSurfaceTransform();
    return;
  }
  if (!start) { renderEditor(); renderObjList(); drawMap(); }
}
function onGizmoChange() {
  if (V.placing) return;
  if (V.mixed) { mixedChange(); return; }
  if (V.pickMode === 'props') {
    if (V.propM0 && V.M0) {
      for (const [o, m0] of V.propM0) { o.matrix.copy(propDragMatrix(m0)); o.updateMatrixWorld(true); }
      updatePropBoxes();
    }
    return;
  }
  if (V.pickMode === 'surfaces') {
    if (V.highlight && V.M0) {
      V.gizmoTarget.updateMatrixWorld();
      V.highlight.matrix.copy(V.gizmoTarget.matrixWorld.clone().multiply(V.M0.clone().invert()));
    }
    return;
  }
  const fi = selectedPointField(); if (fi < 0) return;
  const b = LV.blocks[LV.sel];
  const f = b.fields[fi];
  if (V.gizmo.mode === 'rotate') {
    const hf = b.fields.find(x => x[0] === 'HPR');
    if (hf && f[0] === 'XYZ') {
      const e = new THREE.Euler().setFromQuaternion(V.gizmoTarget.quaternion, 'ZXY');
      const deg = r => {
        let d = r * 180 / Math.PI;
        if (V.ctrl) d = Math.round(d / SNAP) * SNAP;               // Ctrl: world steps of 22.5
        return ((d + 180) % 360 + 360) % 360 - 180;
      };
      hf[1] = [deg(e.z), deg(e.x), deg(e.y)].map(fmt6).join(' ');
      lvSetDirty(true); V.dirtyMarkers = true;
    }
    return;
  }
  const p = V.gizmoTarget.position;
  let z = p.z - 2;
  if (V.snap && V.gizmo.axis && !V.gizmo.axis.includes('Z')) {
    const gz = groundZ(p.x, p.y, z);
    if (gz !== null) z = gz;
  }
  const old = parseXYZ(f[1]) || [p.x, p.y, z];
  f[1] = [p.x, p.y, z].map(fmt6).join(' ');
  if (LV.multi.size > 1) {
    // the other selected objects follow by the same amount (and this one's other points)
    const dx = p.x - old[0], dy = p.y - old[1], dz = z - (old[2] || 0);
    for (const g of b.fields) if (g !== f && POINT_KEYS.includes(g[0])) {
      const q = parseXYZ(g[1]); if (q) { q[0] += dx; q[1] += dy; if (q.length > 2) q[2] += dz; g[1] = q.map(fmt6).join(' '); }
    }
    moveSelectedBy(dx, dy, dz, LV.sel);
  }
  lvSetDirty(true);
  V.dirtyMarkers = true;
}

/* ---------------------------------------------------------------- surface selection + edits */
function clearSurfaceSel() { V.everything = false; V.sel.clear(); updateHighlight(); }
function updateHighlight() {
  if (V.highlight) { V.scene.remove(V.highlight); V.highlight.geometry.dispose(); V.highlight = null; }
  if (V.pickMode === 'surfaces' && !V.placing) V.gizmo.detach();
  if (!V.sel.size) return;
  const pos = [], idx = [];
  for (const [, { gi, start, n }] of V.sel) {
    const src = V.groups[gi].mesh.geometry;
    const base = pos.length / 3;
    const pa = src.attributes.position.array;
    for (let i = start * 3; i < (start + n) * 3; i++) pos.push(pa[i]);
    const ia = src.index.array;
    for (let i = 0; i < ia.length; i += 3) {
      if (ia[i] >= start && ia[i] < start + n) idx.push(ia[i] - start + base, ia[i + 1] - start + base, ia[i + 2] - start + base);
    }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  geo.setIndex(idx);
  geo.computeBoundingBox();
  const hl = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: 0xffd23f, wireframe: true, depthTest: false, transparent: true, opacity: 0.9 }));
  hl.renderOrder = 10; hl.matrixAutoUpdate = false;
  V.scene.add(hl);
  V.highlight = hl;
  if (V.pickMode === 'surfaces' && !V.placing) {
    const c = new THREE.Vector3(); geo.boundingBox.getCenter(c);
    V.gizmoTarget.position.copy(c); V.gizmoTarget.rotation.set(0, 0, 0); V.gizmoTarget.scale.set(1, 1, 1);
    V.gizmo.attach(V.gizmoTarget);
  }
}
async function worldEdit(op, args, keepSel = false) {
  if (V.busy) return;
  V.busy = true;
  setStatus('Saving…');
  try {
    const r = await call('world_edit', LV.data.code, LV.data.mp, op, args);
    if (r && r.warning) setTimeout(() => toast(r.warning, true), 600);
    // the editor may move edited surfaces to the end of the level (material order), so use its new ids
    const ids = keepSel ? ((r && r.ids && r.ids.length) ? r.ids : [...V.sel.keys()]) : [];
    await loadLevel(true);
    if (keepSel) {
      V.sel.clear();
      for (const id of ids) for (let gi = 0; gi < V.groups.length; gi++) {
        const rg = V.groups[gi].ranges.find(x => x[0] === id);
        if (rg) V.sel.set(id, { gi, start: rg[1], n: rg[2] });
      }
      updateHighlight();
    }
    refreshState();
    renderWorldTab();
    return r;
  } finally { V.busy = false; setStatus(''); }
}
async function commitSurfaceTransform() {
  V.gizmoTarget.updateMatrixWorld();
  const W = V.gizmoTarget.matrixWorld.clone().multiply(V.M0.clone().invert());
  V.M0 = null;
  if (!V.sel.size) return;
  const e = W.elements;
  const moved = Math.abs(e[12]) + Math.abs(e[13]) + Math.abs(e[14]) + Math.abs(e[0] - 1) + Math.abs(e[5] - 1) + Math.abs(e[10] - 1) + Math.abs(e[1]) + Math.abs(e[4]);
  if (moved < 1e-5) return;
  await worldEdit('transform', { ids: [...V.sel.keys()], matrix: rowsOf(W) }, true);
  toast('Surfaces transformed (saved, collision rebuilt)');
}
function deleteSel() {
  if (!V.sel.size) return;
  const n = V.sel.size;
  worldEdit('delete', { ids: [...V.sel.keys()] }).then(() => toast(`Deleted ${n} surface${n > 1 ? 's' : ''}`));
}
function copySel() {
  if (!V.sel.size) return toast('Select surfaces first', true);
  V.highlight.geometry.computeBoundingBox();
  const c = new THREE.Vector3(); V.highlight.geometry.boundingBox.getCenter(c);
  const clip = { code: LV.data.code, mp: LV.data.mp, ids: [...V.sel.keys()], center: [c.x, c.y, V.highlight.geometry.boundingBox.min.z] };
  try { localStorage.setItem('shs_clip', JSON.stringify(clip)); } catch (_) {}
  V.clip = clip;
  toast(`Copied ${clip.ids.length} surfaces from ${clip.code}. Fly somewhere (any level) and press Ctrl+V.`);
  renderWorldTab();
}
function getClip() {
  if (V.clip) return V.clip;
  try { return JSON.parse(localStorage.getItem('shs_clip') || 'null'); } catch (_) { return null; }
}
async function pasteClip() {
  const clip = getClip(); if (!clip) return toast('Nothing copied yet', true);
  const t = V.controls.target;
  const gz = groundZ(t.x, t.y, t.z + 50);
  const M = new THREE.Matrix4().makeTranslation(t.x - clip.center[0], t.y - clip.center[1], (gz ?? t.z) - clip.center[2]);
  await worldEdit('paste', { code: clip.code, mp: clip.mp, src_ids: clip.ids, matrix: rowsOf(M) });
  toast(`Pasted ${clip.ids.length} surfaces at the view centre. Select them to move them.`);
}

/* ---------------------------------------------------------------- placing (shapes, library models) */
function viewCentreGround() {
  const t = V.controls.target;
  const gz = groundZ(t.x, t.y, t.z + 50);
  return new THREE.Vector3(t.x, t.y, gz ?? t.z);
}
function shapeGeometry(kind, sx, sy, sz) {
  if (kind === 'plate') sz = 0.1;
  const g = new THREE.BoxGeometry(sx, sy, sz);
  if (kind === 'ramp') {
    const p = g.attributes.position;
    for (let i = 0; i < p.count; i++) if (p.getY(i) < 0 && p.getZ(i) > 0) p.setZ(i, -sz / 2);
    p.needsUpdate = true; g.computeVertexNormals();
  }
  return g;
}
function startShape(kind) {
  cancelPlacing();
  const size = [20, 20, 6];
  const mesh = new THREE.Mesh(shapeGeometry(kind, ...size), new THREE.MeshBasicMaterial({ color: 0xff3040, transparent: true, opacity: 0.45, depthWrite: false }));
  mesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(mesh.geometry), new THREE.LineBasicMaterial({ color: 0xffffff })));
  const c = viewCentreGround(); mesh.position.set(c.x, c.y, c.z + size[2] / 2);
  V.scene.add(mesh);
  V.placing = { kind: 'shape', shape: kind, obj: mesh, size, surface: -2 };
  V.gizmo.attach(mesh); V.gizmo.setMode('translate'); V.gizmo.showX = V.gizmo.showY = V.gizmo.showZ = true;
  renderWorldTab();
  toast(`Place the ${kind}: G move, R rotate, Shift+S scale, Enter to add it.`);
}
function resizeShape() {
  const P = V.placing; if (!P || P.kind !== 'shape') return;
  P.obj.geometry.dispose(); P.obj.geometry = shapeGeometry(P.shape, ...P.size);
  P.obj.children[0].geometry.dispose(); P.obj.children[0].geometry = new THREE.EdgesGeometry(P.obj.geometry);
}
/* where a new library model goes: on what the middle of the view looks at, if that is
   near; otherwise a little in front of the camera, set on the ground below */
function inFrontOfCamera(size) {
  V.camera.updateMatrixWorld();
  const dir = new THREE.Vector3(); V.camera.getWorldDirection(dir);
  const near = Math.max(15, Math.min(150, (size || 10) * 2.5));
  ray.setFromCamera(new THREE.Vector2(0, 0), V.camera);
  const hit = ray.intersectObject(V.world, true)[0];
  if (hit && hit.distance < near * 3) return hit.point.clone();
  const p = V.camera.position.clone().addScaledVector(dir, near);
  const gz = groundZ(p.x, p.y, p.z + 20);
  if (gz !== null && gz !== undefined && gz > p.z - near) p.z = gz;
  return p;
}
async function startModel(item) {
  // picking another model before Enter: it takes the first one's place
  const prev = V.placing && V.placing.kind === 'model' ? V.placing.obj.position.clone() : null;
  cancelPlacing();
  setStatus('Loading ' + item.name + '…');
  try {
    const pk = await call('library_model', item.code, item.model);
    const t = makeTemplate(item.model, pk);
    t.position.copy(prev || inFrontOfCamera(Math.max(...(item.size || [10]))));
    V.scene.add(t);
    V.placing = { kind: 'model', item, obj: t, collide: true, surface: 0, as: 'prop', box: false };
    V.gizmo.attach(t); V.gizmo.setMode('translate'); V.gizmo.showX = V.gizmo.showY = V.gizmo.showZ = true;
    renderWorldTab(); renderLibrary();
    toast(`Placing ${item.name}: G move, R rotate, Shift+S scale, Enter to add it to the level.`);
  } finally { setStatus(''); }
}
function cancelPlacing() {
  if (!V.placing) return;
  V.gizmo.detach();
  V.scene.remove(V.placing.obj);
  V.placing = null;
  if (V.pickMode === 'surfaces') updateHighlight(); else V.dirtyMarkers = true;
  renderWorldTab(); renderLibrary();
}
async function commitPlacing() {
  const P = V.placing; if (!P) return;
  P.obj.updateMatrixWorld();
  const M = rowsOf(P.obj.matrixWorld);
  V.gizmo.detach(); V.scene.remove(P.obj); V.placing = null;
  if (P.kind === 'shape') {
    await worldEdit('shape', { kind: P.shape, matrix: M, size: P.size, surface: P.surface });
    toast(`${P.shape} added (${P.surface === -2 ? 'invisible wall' : 'surface ' + P.surface}); collision rebuilt.`);
  } else {
    if (P.as === 'prop') {
      setStatus('Adding prop…');
      try {
        const r = await call('prop_add', LV.data.code, LV.data.mp, P.item.code, P.item.model, M, P.box);
        await loadLevel(true); refreshState(); renderWorldTab();
        toast(`${P.item.name} added as a prop (in ${r.ext})${r.imported ? ', copied in from ' + P.item.code : ''}${P.box ? ' with a collision box' : ''}.`);
      } finally { setStatus(''); }
    } else {
      await worldEdit('place_model', { code: P.item.code, model: P.item.model, matrix: M, collide: P.collide, surface: P.surface });
      toast(`${P.item.name} placed into the level geometry${P.collide ? ' with collision' : ''}.`);
    }
  }
  renderLibrary();
}

/* ---------------------------------------------------------------- camera helpers */
function focusOn(point, dist) {
  const off = V.camera.position.clone().sub(V.controls.target);
  if (dist) off.setLength(dist);
  V.controls.target.copy(point);
  V.camera.position.copy(point).add(off);
}
function frameAll() {
  const [lo, hi] = V.data.bounds;
  const c = new THREE.Vector3((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2);
  const size = Math.max(hi[0] - lo[0], hi[1] - lo[1]);
  V.controls.target.copy(c);
  V.camera.position.set(c.x, c.y - size * 0.6, c.z + size * 0.6);
  V.camera.far = Math.max(20000, size * 4); V.camera.updateProjectionMatrix();
  V.scene.fog.far = Math.max(6000, size * 2.5); V.scene.fog.near = size * 0.6;
}
function frameSelection() {
  if (V.look) { V.look = false; V.controls.minDistance = 0; renderWorldTab(); }   // framing orbits the selection again
  if (V.placing) { focusOn(V.placing.obj.position.clone(), 80); return; }
  if (V.pickMode === 'surfaces' && V.highlight) { focusOn(V.gizmoTarget.position.clone(), 120); return; }
  const fi = selectedPointField();
  if (fi < 0) return;
  const p = parseXYZ(LV.blocks[LV.sel].fields[fi][1]);
  if (p) focusOn(new THREE.Vector3(p[0], p[1], p[2] || 0), 60);
}

/* ---------------------------------------------------------------- pre-mission camera
   (introcam.py): shots, each moving the camera along its 'eye' points and its aim along its
   'look' points at an even speed; cuts between shots. */
V.intro = null; V.introG = null; V.introPlay = null; V.introSel = 0;
function introPolyAt(pts, f) {
  const P = pts.map(p => new THREE.Vector3(p[0], p[1], p[2]));
  if (P.length === 1) return P[0];
  const L = [0];
  for (let i = 1; i < P.length; i++) L.push(L[i - 1] + P[i].distanceTo(P[i - 1]));
  const s = Math.min(Math.max(f, 0), 1) * L[L.length - 1];
  for (let i = 1; i < P.length; i++) {
    if (s <= L[i] || i === P.length - 1) {
      const seg = L[i] - L[i - 1];
      return P[i - 1].clone().lerp(P[i], seg > 1e-9 ? (s - L[i - 1]) / seg : 1);
    }
  }
  return P[P.length - 1];
}
async function introLoad(force) {
  const key = `${LV.data.code}:${LV.data.mp}`;
  if (V.intro && V.intro.key === key && !force) return;
  const r = await call('intro_get', LV.data.code, LV.data.mp);
  V.intro = { key, shots: r.shots || [], none: !!r.none, max: r.max_shots || 15, modded: !!r.modded, dirty: false };
  V.introSel = 0;
  introDraw(); renderWorldTab();
}
function introDraw() {
  if (V.introG) { disposeGroup(V.introG); V.scene.remove(V.introG); V.introG = null; }
  if (!V.intro || !V.intro.show) return;
  V.introG = new THREE.Group();
  V.intro.shots.forEach((sh, i) => {
    const on = i === V.introSel;
    for (const [pts, col] of [[sh.eye, on ? 0xffa030 : 0xb07030], [sh.look, on ? 0x40e0ff : 0x3090a0]]) {
      const g = new THREE.BufferGeometry().setFromPoints(pts.map(p => new THREE.Vector3(p[0], p[1], p[2])));
      const l = new THREE.Line(g, new THREE.LineBasicMaterial({ color: col, depthTest: false, transparent: true }));
      l.renderOrder = 3; V.introG.add(l);
      const dot = new THREE.Mesh(new THREE.SphereGeometry(on ? 2.2 : 1.4, 10, 8), new THREE.MeshBasicMaterial({ color: col, depthTest: false }));
      dot.position.set(...pts[0]); dot.renderOrder = 3; V.introG.add(dot);
    }
    const a = new THREE.Vector3(...sh.eye[0]), b = new THREE.Vector3(...sh.look[0]);
    const g = new THREE.BufferGeometry().setFromPoints([a, b]);
    const aim = new THREE.Line(g, new THREE.LineDashedMaterial({ color: on ? 0xffffff : 0x8090a0, dashSize: 3, gapSize: 2, depthTest: false, transparent: true }));
    aim.computeLineDistances(); aim.renderOrder = 3; V.introG.add(aim);
  });
  V.scene.add(V.introG);
}
function introView(sh, f) {
  if (V.look) { V.look = false; V.controls.minDistance = 0; }
  V.camera.position.copy(introPolyAt(sh.eye, f));
  V.controls.target.copy(introPolyAt(sh.look, f));
  V.camera.lookAt(V.controls.target); V.controls.update();
}
function introFromView() {
  const eye = V.camera.position.clone();
  const d = new THREE.Vector3(); V.camera.getWorldDirection(d);
  let tgt = V.controls.target.clone();
  if (tgt.distanceTo(eye) < 20) tgt = eye.clone().addScaledVector(d, 60);   // look-around keeps its point 1 unit ahead
  const r = v => [+v.x.toFixed(3), +v.y.toFixed(3), +v.z.toFixed(3)];
  return [r(eye), r(tgt)];
}
function introPlayStart(from, only) {
  if (!V.intro || !V.intro.shots.length) return;
  if (V.look) { V.look = false; V.controls.minDistance = 0; }
  V.controls.enableDamping = false;
  V.introPlay = { t0: performance.now(), shot: from, only };
  renderWorldTab();
}
function introStop() {
  V.introPlay = null; V.controls.enableDamping = true; renderWorldTab();
}
function introStep() {
  const P = V.introPlay, shots = V.intro.shots;
  let t = (performance.now() - P.t0) / 1000;
  let i = P.shot;
  while (i < shots.length && t > +shots[i].duration) { t -= +shots[i].duration; i++; if (P.only) break; }
  if (i >= shots.length || (P.only && i !== P.shot)) { introStop(); return; }
  const sh = shots[i], f = t / Math.max(0.01, +sh.duration);
  V.camera.position.copy(introPolyAt(sh.eye, f));
  V.controls.target.copy(introPolyAt(sh.look, f));
  if (V.introSel !== i) { V.introSel = i; introDraw(); }
}
function introEdit(fn) {
  fn(V.intro.shots); V.intro.dirty = true; introDraw(); renderWorldTab();
}
function introSection() {
  const box = section('Pre-mission camera');
  if (!V.intro || V.intro.key !== `${LV.data.code}:${LV.data.mp}`) {
    if (V.introPlay) introStop();
    if (V.introG) { V.intro = null; introDraw(); }      // another level: its paths go
    box.append(el('button', { onclick: () => introLoad(true) }, 'Edit the pre-mission camera…'),
      el('p', { class: 'hint' }, 'The flyover shown before the level starts: its shots, where the camera goes in each (track), what it looks at (target) and how long each lasts.'));
    return box;
  }
  const I = V.intro;
  if (I.none) { box.append(el('p', { class: 'dim' }, 'This level has no pre-mission camera.')); return box; }
  const total = I.shots.reduce((a, s) => a + (+s.duration || 0), 0);
  box.append(el('div', { class: 'row gap' },
    check('Show the camera paths', !!I.show, v => { I.show = v; introDraw(); }, 'Orange: where the camera goes. Blue: what it looks at. The dashed line shows the aim at the start of each shot.'),
    el('span', { class: 'dim' }, `${I.shots.length} shot${I.shots.length === 1 ? '' : 's'}, ${total.toFixed(1)} s`)));
  box.append(el('div', { class: 'row gap' },
    V.introPlay ? el('button', { onclick: introStop }, 'Stop') : el('button', { class: 'primary', onclick: () => introPlayStart(0, false) }, 'Play flyover'),
    el('button', { disabled: I.shots.length >= I.max, title: `Up to ${I.max} shots`, onclick: () => introEdit(S => {
      const [e, k] = introFromView();
      S.splice(V.introSel + 1, 0, { duration: 4, eye: [e, e], look: [k, k] });
      V.introSel = Math.min(V.introSel + 1, S.length - 1);
    }) }, 'Add shot from view')));
  I.shots.forEach((sh, i) => {
    const on = i === V.introSel;
    const dur = el('input', { type: 'number', min: '0.1', max: '600', step: '0.5', value: (+sh.duration).toFixed(2), style: 'width:5.5em' });
    dur.onchange = () => introEdit(() => { sh.duration = Math.min(600, Math.max(0.1, +dur.value || 4)); });
    const row = el('div', { class: 'introshot' + (on ? ' on' : ''), style: `border:1px solid ${on ? 'var(--accent, #6af)' : 'transparent'};border-radius:6px;padding:4px 6px;margin:4px 0` },
      el('div', { class: 'row gap', onclick: () => { if (V.introSel !== i) { V.introSel = i; introDraw(); renderWorldTab(); } } },
        el('b', {}, `Shot ${i + 1}`), dur, el('span', { class: 'dim' }, 's'),
        el('button', { title: 'Play this shot', onclick: () => introPlayStart(i, true) }, '▶'),
        el('button', { title: 'Earlier', disabled: i === 0, onclick: () => introEdit(S => { S.splice(i - 1, 0, S.splice(i, 1)[0]); V.introSel = i - 1; }) }, '↑'),
        el('button', { title: 'Later', disabled: i === I.shots.length - 1, onclick: () => introEdit(S => { S.splice(i + 1, 0, S.splice(i, 1)[0]); V.introSel = i + 1; }) }, '↓'),
        el('button', { title: 'Delete this shot', disabled: I.shots.length < 2, onclick: () => introEdit(S => { S.splice(i, 1); V.introSel = Math.min(i, S.length - 1); }) }, '✕')),
      on ? el('div', { class: 'row gap' },
        el('button', { onclick: () => introView(sh, 0) }, 'Go to start'),
        el('button', { onclick: () => introView(sh, 1) }, 'Go to end'),
        el('button', { title: 'The camera starts where the 3D view is now, looking where it looks', onclick: () => introEdit(() => {
          const [e, k] = introFromView(); sh.eye = [e, sh.eye[sh.eye.length - 1]]; sh.look = [k, sh.look[sh.look.length - 1]];
        }) }, 'Start = view'),
        el('button', { title: 'The camera ends where the 3D view is now, looking where it looks', onclick: () => introEdit(() => {
          const [e, k] = introFromView(); sh.eye = [sh.eye[0], e]; sh.look = [sh.look[0], k];
        }) }, 'End = view'),
        el('button', { title: 'Adds a point the camera passes through before the end (the 3D view now)', onclick: () => introEdit(() => {
          const [e, k] = introFromView(); sh.eye.splice(sh.eye.length - 1, 0, e); sh.look.splice(sh.look.length - 1, 0, k);
        }) }, 'Pass through view')) : null);
    box.append(row);
  });
  box.append(el('div', { class: 'row gap', style: 'margin-top:6px' },
    el('button', { class: 'primary', disabled: !I.dirty, onclick: async () => {
      const r = await call('intro_set', LV.data.code, LV.data.mp, I.shots);
      if (r.error) { toast(r.error); return; }
      I.dirty = false; I.modded = true; toast('Pre-mission camera saved'); if (window.refreshState) window.refreshState(); renderWorldTab();
    } }, 'Save camera'),
    el('button', { disabled: !I.dirty, onclick: () => introLoad(true) }, 'Discard changes'),
    el('button', { disabled: !I.modded, onclick: async () => {
      if (!confirm('Put the level\'s own pre-mission camera back?')) return;
      const r = await call('intro_revert', LV.data.code, LV.data.mp);
      if (r.error) { toast(r.error); return; }
      await introLoad(true); toast('Pre-mission camera reverted');
    } }, 'Revert to original')));
  box.append(el('p', { class: 'hint' }, 'Pick a shot, move the 3D view where the camera should be (looking at what it should see), then Start = view / End = view: ' +
    'the camera moves between them at an even speed while turning towards the target. Pass through view adds a point on the way (setting the start or end again makes the move straight). ' +
    `Each shot cuts to the next. Up to ${I.max} shots. The game shows the mission's objectives over the first shots in order and ends the flyover with PRESS X; X skips it.`));
  return box;
}

/* ---------------------------------------------------------------- World tab */
function seg(options, value, onpick) {
  const s = el('div', { class: 'seg' });
  for (const [v, label] of options) s.append(el('button', { class: v === value ? 'on' : '', onclick: () => onpick(v) }, label));
  return s;
}
function check(label, on, fn, title) {
  const i = el('input', { type: 'checkbox' }); i.checked = on; i.onchange = () => fn(i.checked);
  return el('label', { class: 'chk', title: title || '' }, i, label);
}
function surfaceSelect(value, onchange, withDefault = true) {
  const s = el('select', {});
  const SURF = V.data ? V.data.surfaces : {};
  for (const [k, v] of Object.entries(SURF).sort((a, b) => (+a[0] < 0) - (+b[0] < 0) || +a[0] - +b[0])) {
    if (!withDefault && k === '0') continue;
    s.append(el('option', { value: k }, `${v}`));
  }
  s.value = String(value);
  s.onchange = () => onchange(+s.value);
  return s;
}
function section(title, ...kids) { return el('div', { class: 'wsec' }, el('h4', {}, title), ...kids); }

function renderWorldTab() {
  const box = document.getElementById('worldInfo'); if (!box) return;
  box.innerHTML = '';
  if (!V.data) { box.append(el('p', { class: 'dim' }, 'Switch the view to 3D to load the level.')); return; }
  box.append(section('Show',
    el('div', { class: 'chks' },
      check('Models at markers', V.show.models, v => { V.show.models = v; V.dirtyMarkers = true; }, 'Draw the real vehicle / target models instead of coloured markers'),
      check('Level props', V.show.props, v => { V.show.props = v; V.props.visible = v; }, 'Signs, lampposts, waterfalls... placed by the level\'s _ext models'),
      check('Water', V.show.water, v => { V.show.water = v; V.waterG.visible = v || V.pickMode === 'water'; }),
      check('Collision view', V.show.coll, v => { V.show.coll = v; V.world.children.forEach(m => m.material = v ? m.userData.cmat : m.userData.mat); renderWorldTab(); }, 'Colour surfaces by how they collide'),
      check('Track line', V.show.track, v => { V.show.track = v; V.track.visible = v; }),
      check('Look around (L): the camera turns on the spot', !!V.look, v => setLook(v), 'Dragging turns the camera where it stands instead of circling a point; the wheel moves forward and back')),
    el('div', { class: 'row', title: 'The other button drags the camera along (pan). Also used in Models & Animations.' },
      el('span', { class: 'dim' }, 'Turn the camera with '),
      seg([['left', 'Left drag'], ['right', 'Right drag']], lookButton(), setLookButton))));
  if (V.show.coll) {
    const leg = el('div', { class: 'legend' });
    for (const [k, v] of Object.entries(V.data.surfaces)) {
      const c = '#' + (SURF_COLORS[k] ?? 0xaaaaaa).toString(16).padStart(6, '0');
      leg.append(el('span', {}, el('i', { style: `background:${c}` }), v));
    }
    box.append(leg);
  }
  box.append(section('Click picks',
    seg([['all', 'All'], ['objects', 'Objects'], ['surfaces', 'Surfaces'], ['props', 'Props'], ['water', 'Water'], ['ai', 'AI lines'], ['prefabs', 'Prefabs']], V.allMode ? 'all' : V.pickMode, m => window.V3D.setPickMode(m)),
    V.allMode ? el('p', { class: 'hint' }, `All: a click picks whatever is under the cursor (object, prop or surface) and the panel below follows it (now: ${V.pickMode}). Ctrl+A selects everything: objects, surfaces and props.`) : null,
    V.pickMode === 'objects' ? el('div', {}, check('Snap objects to the ground while dragging', V.snap, v => V.snap = v),
      el('p', { class: 'hint' }, 'Click a marker or model, then G move / R turn (heading). Edits go in the Objects list; Save level writes them.')) : ''));

  if (V.pickMode === 'ai') box.append(section('AI driving lines', V.ai.panel()));
  if (V.prefabDraft) {
    const name = el('input', { id: 'prefabName', value: 'New Prefab', style: 'width:100%' });
    name.onkeydown = ev => { ev.stopPropagation(); if (ev.key === 'Enter') createPrefab(name.value.trim() || 'New Prefab'); };
    box.append(section(`New prefab (${V.prefabDraft.objs.length} objects, ${V.prefabDraft.props.length} props)`, name,
      el('div', { class: 'row gap', style: 'margin-top:6px' },
        el('button', { class: 'primary', onclick: () => createPrefab(name.value.trim() || 'New Prefab') }, 'Create Prefab'),
        el('button', { onclick: () => { V.prefabDraft = null; renderWorldTab(); } }, 'Cancel'))));
  }
  if (V.pickMode === 'prefabs') box.append(prefabsPanel());
  if (V.mixed) box.append(section(`${LV.multi.size} objects and ${V.propSel.size} props selected`,
    el('p', { class: 'hint' }, 'G move / R turn (about Z) / move them all together; the props are saved when you let go, the objects with Save level. Shift+P makes a prefab of them. Esc drops the selection.')));

  if (V.everything) {
    box.append(section('Everything selected',
      el('p', {}, `${LV.multi.size} objects, ${V.sel.size} surfaces, ${V.propSel.size} props`),
      resizeControls('Scales the whole level about the start position, so every spawn, trigger, gate, prop and AI driving line stays in the same place on the bigger (or smaller) road. Click anywhere to drop the selection.')));
  }

  if (V.placing) {
    const P = V.placing;
    const s = section(P.kind === 'shape' ? `New ${P.shape}` : `Placing ${P.item.name}`);
    if (P.kind === 'shape') {
      const sizes = el('div', { class: 'row gap' });
      ['X', 'Y', 'Z'].forEach((a, k) => {
        const inp = el('input', { type: 'number', value: P.size[k], min: 0.1, step: 1, style: 'width:70px' });
        inp.onchange = () => { P.size[k] = Math.max(0.1, +inp.value || 1); resizeShape(); };
        sizes.append(el('label', { class: 'small' }, a + ' ', inp));
      });
      s.append(sizes, el('label', { class: 'small dim' }, 'Collision type'), surfaceSelect(P.surface, v => P.surface = v));
      s.append(el('p', { class: 'hint' }, 'Invisible wall = blocks cars but is not drawn. Pick a surface type for a solid floor/ramp (drawn with the invisible texture, so still unseen).'));
    } else {
      const asSel = el('select', {}, el('option', { value: 'prop' }, 'As a prop (its own object)'), el('option', { value: 'scenery' }, 'Baked into the scenery'));
      asSel.value = P.as; asSel.onchange = () => { P.as = asSel.value; renderWorldTab(); };
      s.append(el('label', { class: 'small dim' }, 'Place'), asSel);
      if (P.as === 'prop') {
        s.append(check('Invisible collision box around it', P.box, v => P.box = v));
        s.append(el('p', { class: 'hint' }, 'Added like the level’s own signs, lampposts and trees: a separate object you can move, duplicate or delete later in Props mode. Props have no collision of their own, so tick the box to make cars hit it. A model from another level is copied in with its textures; most work, but test the level in game after adding one.'));
      } else {
        s.append(check('Give it collision', P.collide, v => P.collide = v), el('label', { class: 'small dim' }, 'Surface'), surfaceSelect(P.surface, v => P.surface = v));
        s.append(el('p', { class: 'hint' }, 'The model is baked into the level geometry (it becomes scenery, not a moving object). Textures it needs are copied into this level.'));
      }
    }
    s.append(el('div', { class: 'row gap' }, el('button', { class: 'primary', onclick: commitPlacing }, 'Add to level (Enter)'), el('button', { onclick: cancelPlacing }, 'Cancel (Esc)')));
    box.append(s);
  }

  if (V.pickMode === 'surfaces') {
    const ids = [...V.sel.keys()];
    const s = section(ids.length ? `${ids.length} surface${ids.length > 1 ? 's' : ''} selected` : 'Surfaces');
    if (!ids.length) s.append(el('p', { class: 'hint' }, 'Click geometry to select it (Shift/Ctrl+click adds). G move, R rotate, Shift+S scale with the gizmo; Del deletes; Ctrl+D duplicates; Ctrl+C / Ctrl+V copy and paste, also between levels. Collision is rebuilt after every edit.'));
    else {
      const first = V.sel.get(ids[0]);
      const matI = V.groups[first.gi].mat;
      const msel = el('select', { style: 'width:100%' });
      V.data.materials.forEach((m, i) => msel.append(el('option', { value: i }, `${i}: ${(m.textures[0] || '(no texture)').split('/').pop()}  [${V.data.surfaces[m.surface] ?? m.surface}]`)));
      msel.value = matI;
      const prev = el('div', { class: 'big', style: 'margin:6px 0' });
      const showPrev = () => {
        const m = V.data.materials[+msel.value]; const tn = (m.textures[0] || '').split('/').pop().toLowerCase();
        prev.innerHTML = ''; if (V.data.textures[tn]) prev.append(el('img', { src: V.data.textures[tn], style: 'max-height:96px' }));
      };
      msel.onchange = showPrev; showPrev();
      const cur = V.data.materials[matI].surface;
      const csel = surfaceSelect(cur, () => {});
      s.append(el('label', { class: 'small dim' }, 'Texture / material'), msel, prev,
        el('button', { onclick: () => worldEdit('material', { ids, mat: +msel.value }, true).then(() => toast('Material applied')) }, 'Apply material'),
        el('label', { class: 'small dim', style: 'display:block;margin-top:8px' }, 'Collision'), csel,
        el('button', { onclick: () => worldEdit('collision', { ids, surface: +csel.value }, true).then(() => toast('Collision changed')) }, 'Apply collision'),
        el('div', { class: 'row gap', style: 'margin-top:8px;flex-wrap:wrap' },
          el('button', { onclick: () => V.gizmo.setMode('translate') }, 'Move (G)'),
          el('button', { onclick: setRotate }, 'Rotate (R)'),
          el('button', { onclick: () => V.gizmo.setMode('scale') }, 'Scale (Shift+S)'),
          el('button', { onclick: () => worldEdit('duplicate', { ids, offset: [10, 0, 0] }) }, 'Duplicate'),
          el('button', { onclick: copySel }, 'Copy'),
          el('button', { class: 'danger', onclick: deleteSel }, 'Delete')));
    }
    const clip = getClip();
    s.append(el('div', { class: 'row gap', style: 'margin-top:8px;flex-wrap:wrap' },
      el('button', { disabled: !clip, title: clip ? `${clip.ids.length} surfaces from ${clip.code}` : '', onclick: pasteClip }, clip ? `Paste ${clip.ids.length} from ${clip.code}` : 'Paste'),
      el('button', { disabled: !V.data.undo, onclick: () => worldEdit('undo', {}) }, `Undo (${V.data.undo})`),
      el('button', { disabled: !V.data.redo, onclick: () => worldEdit('redo', {}) }, `Redo (${V.data.redo})`)));
    box.append(s);
    box.append(surfaceList());
    box.append(section('Collision shapes',
      el('div', { class: 'row gap' },
        el('button', { onclick: () => startShape('block') }, 'Block'),
        el('button', { onclick: () => startShape('ramp') }, 'Ramp'),
        el('button', { onclick: () => startShape('plate') }, 'Plate')),
      el('p', { class: 'hint' }, 'Drops an invisible collision shape at the view centre. Turn on Collision view to see invisible walls (red) and drive-through surfaces (blue).'),
      el('button', { title: 'Rebuild every collision tree from the geometry as it is now (e.g. after an OBJ import made with an older Studio)',
        onclick: () => worldEdit('rebuild', {}).then(() => toast('All collision rebuilt from the current geometry')) }, 'Rebuild all collision')));
  }
  if (V.pickMode === 'props' && V.propSel && V.propSel.size > 1) {
    box.append(section(`${V.propSel.size} props selected`,
      el('div', { class: 'row gap', style: 'flex-wrap:wrap' },
        el('button', { class: 'danger', onclick: deleteManyProps }, 'Delete all (Del)'),
        el('button', { onclick: hideManyProps }, 'Hide all'),
        el('button', { onclick: () => selectProp(null) }, 'Clear selection')),
      el('p', { class: 'hint' }, 'Ctrl+click adds or removes a prop. G move / R rotate / Shift+S scale moves them all together on the world axes, about their centre; saved when you let go. Props inside groups cannot be deleted; Delete leaves those and Hide shrinks them instead.')));
  } else if (V.pickMode === 'props') {
    const s = section(V.selProp ? `Prop: ${V.selProp.userData.prop.model.split(/[\\/]/).pop()}` : 'Props');
    if (!V.selProp) s.append(el('p', { class: 'hint' }, 'Signs, lampposts, bridges, waterfalls… the level places with its _ext models. Click one (Ctrl+click for more), then G move / R rotate / Shift+S scale on the world axes; saved when you let go. Del deletes. Turn on "Level props" above to see them.'));
    else s.append(el('p', { class: 'dim small' }, `Placed by ${V.selProp.userData.prop.ext}`),
      el('div', { class: 'row gap', style: 'flex-wrap:wrap' },
        el('button', { onclick: () => V.gizmo.setMode('translate') }, 'Move (G)'),
        el('button', { onclick: setRotate }, 'Rotate (R)'),
        el('button', { onclick: () => V.gizmo.setMode('scale') }, 'Scale (Shift+S)'),
        el('button', { onclick: duplicateProp }, 'Duplicate (Ctrl+D)'),
        el('button', { class: 'danger', onclick: deleteProp }, 'Delete (Del)'),
        el('button', { onclick: hideProp, title: 'Shrink it to nothing (for props inside groups, which cannot be deleted)' }, 'Hide')),
      el('p', { class: 'hint' }, 'To add new props use the Library tab.'));
    box.append(s);
    box.append(addedPropsSection());
  }
  if (V.pickMode === 'water') {
    const n = V.waterData ? V.waterData.bodies.length : 0;
    box.append(section('Water',
      el('p', { class: 'hint' }, n ? `${n} water area${n > 1 ? 's' : ''} (outlined). Click or drag to add water, Alt+drag to remove. Cells are 16 units. Paint just outside an outline (up to ${WATER_GROW_MAX} cells away) and that area grows to take it; the new water is at that area's height.` : 'This level has no water file.'),
      el('div', { class: 'row gap' }, el('span', { class: 'small dim' }, 'Brush'),
        seg([[1, '1'], [3, '3'], [5, '5']], V.brush, v => { V.brush = v; renderWorldTab(); })),
      n ? waterHeights() : null,
      el('div', { class: 'row gap', style: 'margin-top:8px' },
        el('button', { class: 'primary', disabled: !V.waterDirty.size, onclick: saveWater }, 'Save water'),
        el('button', { disabled: !(V.waterUndo && V.waterUndo.length), onclick: undoWater, title: 'Take back the last stroke (Ctrl+Z)' }, 'Undo'),
        el('button', { disabled: !V.waterDirty.size, onclick: async () => { const w = await call('level_water', LV.data.code, LV.data.mp); V.waterData = w; V.waterDirty.clear(); V.waterUndo = []; buildWater(); renderWorldTab(); }, title: 'Throw away every unsaved stroke' }, 'Discard all')),
      el('p', { class: 'hint' }, 'Only the water surface is painted: the level still needs a low bed under new water for boats. A height moves its whole area.')));
  }
  if (!V.everything) box.append(section('Sun on the scenery',
    el('p', { class: 'hint' }, 'The game draws the level’s scenery with light baked into it; only vehicles and props are lit by the sun as they move. This bakes the level’s sun (Level tab > Sun) into ' + (V.sel.size ? 'the selected surfaces' : 'all the scenery') + ': faces towards the sun get its light, the rest its ambient light. It replaces the shading that is there (the game’s own levels have theirs baked by their artists); Undo or Revert level takes it back. Bake it again after changing the sun.'),
    el('button', { onclick: async () => {
      const n = V.sel.size;
      if (!confirm(`Light ${n ? n + ' selected surface' + (n === 1 ? '' : 's') : 'all the scenery of ' + LV.data.code} by the level's sun?\n\nIt replaces the shading baked into ${n ? 'them' : 'the level'} (Undo takes it back).`)) return;
      await worldEdit('sun_light', n ? { ids: [...V.sel.keys()] } : {}, true);
      toast('Scenery lit by the sun' + (n ? ` (${n} surfaces)` : ''));
    } }, V.sel.size ? 'Light selected by the sun' : 'Light scenery by the sun')));
  if (!V.everything) box.append(section('Resize level',
    resizeControls('Makes the whole level bigger or smaller (2 = twice the size) about the start position: road, collision, water, props, every object and the AI driving lines, so spawns stay in their places. Same as Click picks: All, Ctrl+A, Scale everything.')));
  box.append(section('Blender',
    el('div', { class: 'row gap' },
      el('button', { onclick: () => window.V3D.exportObj() }, 'Export OBJ…'),
      el('button', { onclick: () => window.V3D.importObj() }, 'Import OBJ…')),
    el('p', { class: 'hint' }, 'Move vertices in Blender (do not add/delete any, keep object names), export OBJ with Y forward / Z up, import here. Collision is rebuilt on import.'),
    el('div', { class: 'row gap', style: 'margin-top:8px' },
      el('button', { onclick: () => window.V3D.exportCollision() }, 'Export collision OBJ…'),
      el('button', { onclick: () => window.V3D.importCollision() }, 'Import collision OBJ…')),
    el('p', { class: 'hint' }, 'Collision mesh: one material per surface type (surf2_concrete_asphalt, surf6_grass, ...). Imported meshes are invisible and solid; the material name sets the surface (surfN_ prefix, or words like grass, dirt, metal). Materials named drive_through are left out. Keep it simple: a few thousand triangles.')));
  box.append(introSection());
  box.append(section('Unity',
    el('div', { class: 'row gap' },
      el('span', { class: 'dim' }, 'Render pipeline '),
      seg([['URP', 'URP'], ['HDRP', 'HDRP']], V.unityPipe || 'URP', v => { V.unityPipe = v; renderWorldTab(); }),
      el('button', { class: 'primary', onclick: () => window.V3D.exportUnity() }, 'Export to Unity…')),
    el('p', { class: 'hint' }, 'Writes a "Satcom" folder: copy it into your Unity project\'s Assets and Unity builds the scene ' +
      '(Levels/<level>/<level>.unity) by itself. Surfaces (with collision), props, every object with its model, prefabs, AI lines as ' +
      'Splines (Unity adds its Splines package the first time), Waypoints as 10-high trigger boxes from LeftXYZ to RightXYZ, Sounds and ' +
      'Voices as Audio Sources with the game\'s sound (Voices with a sphere trigger), Pfx as Particle Systems, StartPos tagged "StartPos", ' +
      'and TrigXYZ / BreakOffTrigXYZ as 2 x 2 x 2 trigger boxes. Set the project up for the pipeline you pick first.')));
  box.append(newLevelSection());
  box.append(el('p', { class: 'dim small' }, `${V.data.path}: ${V.data.nmeshes} surfaces, ${V.data.nverts.toLocaleString()} vertices, ${V.data.materials.length} materials` + (V.data.modded ? ' · modded' : '')));
  const grow = (V.data.size - V.data.orig_size) / 1024;
  if (Math.abs(grow) >= 1) box.append(el('p', { class: grow > 1024 ? 'warnline' : 'dim small' },
    `Archive is ${grow > 0 ? '+' : ''}${grow.toFixed(0)} KB vs the original (${(V.data.size / 1048576).toFixed(1)} MB).` + (grow > 1024 ? ' The PS2 has little memory: test in game after big additions.' : '')));
}

/* New level from a model: the slot's road and scenery replaced by an .obj */
const NL = { up: 'y', scale: 1, auto_collision: true, step_slopes: false, step_height: 1.5, blend: '', max_tex: 256, sun_light: true,
             remove_props: true, remove_water: true, clear_objects: true, collision_obj: '', keep_objects: false };
function newLevelSection() {
  const chk = (k, label, title) => {
    const c = el('input', { type: 'checkbox' }); c.checked = NL[k];
    c.addEventListener('change', () => { NL[k] = c.checked; });
    return el('label', { class: 'row gap small', title: title || '' }, c, label);
  };
  const sc = el('input', { type: 'number', min: '0.001', step: 'any', value: String(NL.scale), style: 'width:80px' });
  sc.addEventListener('change', () => { const v = parseFloat(sc.value); if (v > 0) NL.scale = v; else sc.value = NL.scale; });
  const sh = el('input', { type: 'number', min: '0.1', step: '0.1', value: String(NL.step_height), style: 'width:64px',
                           title: 'Steps up to this height (game units; the player car is about 5 long)' });
  sh.addEventListener('change', () => { const v = parseFloat(sh.value); if (v > 0) NL.step_height = v; else sh.value = NL.step_height; });
  return section('New level from a model',
    el('p', { class: 'hint' }, `Replaces ${LV.data.code}${LV.data.mp ? ' (2-player)' : ''}'s road and scenery with an .obj model (its .mtl and textures are read from beside it). The game has a fixed set of levels, so the new level takes this level's place.`),
    el('div', { class: 'row gap' }, el('span', { class: 'small dim' }, 'Up axis'),
      seg([['y', 'Y up (Blender default)'], ['z', 'Z up']], NL.up, v => { NL.up = v; renderWorldTab(); })),
    el('div', { class: 'row gap', style: 'margin-top:6px' }, el('span', { class: 'small dim' }, 'Scale'), sc,
      el('span', { class: 'small dim' }, 'game units per model unit (the player car is about 5 long)')),
    chk('sun_light', 'Light it by the level’s sun', 'The game draws the scenery with colours stored in it (only vehicles and props are lit as they move): faces towards the sun get the sun’s light, the rest its ambient light (Level tab > Sun). Off: an even soft light.'),
    chk('auto_collision', 'Auto collision', 'Every face is solid; the surface type (road, grass, dirt, metal...) is guessed from the material and texture names. Materials named *nocol* or *invisible* are not solid.'),
    el('div', { style: 'display:flex;align-items:center;gap:6px;margin-left:22px;white-space:nowrap' },
      chk('step_slopes', 'Auto slopes on steps up to',
        'Adds invisible ramps over steps, curbs and low ledges so the car can drive up and down them instead of being stopped. Taller drops and cliffs stay walls.'),
      sh, el('span', { class: 'small dim' }, 'high')),
    el('div', { class: 'row gap', style: 'margin-top:8px', title: 'Pictures bigger than this are made smaller. 512 looks sharper up close but takes 4 times the memory (watch the memory badge) and has no smaller copies for the distance, so fine patterns can shimmer far away; the game does not draw bigger textures. If the textures do not fit the memory set aside for them, the ones covering the least ground are made smaller again.' },
      el('span', { class: 'small dim' }, 'Largest texture'),
      seg([[256, '256 (default)'], [512, '512']], NL.max_tex, v => { NL.max_tex = v; renderWorldTab(); })),
    el('div', { class: 'small dim', style: 'margin-top:8px' }, 'Textures packed in a .blend'),
    el('div', { style: 'display:flex;align-items:center;gap:6px' },
      el('span', { class: 'small', style: 'flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap', title: NL.blend || '' },
        NL.blend ? NL.blend.replace(/^.*[\\/]/, '') : 'Auto (the one the .mtl names, beside the .obj)'),
      el('button', { onclick: async () => { const r = await call('pick_blend'); if (r && r.path) { NL.blend = r.path; renderWorldTab(); } } }, 'Choose…'),
      NL.blend ? el('button', { onclick: () => { NL.blend = ''; renderWorldTab(); } }, 'Auto') : ''),
    el('div', { class: 'small dim', style: 'margin-top:8px' }, 'Collision from a second .obj (optional)'),
    el('div', { style: 'display:flex;align-items:center;gap:6px' },
      el('span', { class: 'small', style: 'flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap', title: NL.collision_obj || '' },
        NL.collision_obj ? NL.collision_obj.replace(/^.*[\\/]/, '') : 'None (collision from the model itself)'),
      el('button', { onclick: async () => { const r = await call('pick_obj'); if (r && r.path) { NL.collision_obj = r.path; renderWorldTab(); } } }, 'Choose…'),
      NL.collision_obj ? el('button', { onclick: () => { NL.collision_obj = ''; renderWorldTab(); } }, 'None') : ''),
    NL.collision_obj ? el('p', { class: 'hint' }, 'The model is only drawn; the collision .obj (same up axis and scale, exported from the same Blender scene) is the only solid surface. Its material names set the surface type (grass, dirt, metal…).') : '',
    chk('keep_objects', 'Keep everything where it is (start, van, enemies, triggers)', 'Nothing in the objects list is moved or removed: use it when the model is built around the level’s existing layout.'),
    NL.keep_objects ? '' : chk('clear_objects', 'Remove enemies, targets, pickups and effects', 'The start position and the weapons van are kept and moved onto the model.'),
    chk('remove_props', "Remove this level's props (trees, signs, lamps)"),
    chk('remove_water', "Remove this level's water"),
    el('div', { class: 'row gap', style: 'margin-top:8px' },
      el('button', { class: 'primary', onclick: newLevelFromObj }, 'Choose .obj and build…'),
      reimportButton()),
    el('p', { class: 'hint' }, 'Reimport builds the level again from the same .obj (and collision .obj) after you change them in Blender: the start, spawns, water and props stay as they are. Revert level (Objects tab) brings the shipped level back.'));
}
let lastImport = { key: null, last: null };
function reimportButton() {
  const key = `${LV.data.code}:${LV.data.mp}`;
  const b = el('button', { disabled: true, title: 'No model imported into this level yet' }, 'Reimport');
  const fill = last => {
    if (!last) return;
    b.disabled = !last.exists;
    b.title = last.exists ? `Build again from ${last.obj}` + (last.collision ? ` + ${last.collision}` : '') : `${last.obj} is not there any more`;
    b.onclick = reimportObj;
  };
  if (lastImport.key === key) fill(lastImport.last);
  else call('obj_import_info', LV.data.code, LV.data.mp).then(r => { lastImport = { key, last: r && r.last }; fill(lastImport.last); });
  return b;
}
async function reimportObj() {
  if (LV.dirty && !confirm('Discard unsaved changes to this level?')) return;
  toast('Rebuilding the level from the model…');
  const r = await call('level_reimport_obj', LV.data.code, LV.data.mp);
  if (!r || r.error) return;
  finishObjBuild(r, true);
}
async function newLevelFromObj() {
  if (LV.dirty && !confirm('Discard unsaved changes to this level?')) return;
  toast('Building the level… (reading textures out of a .blend can take a few minutes)');
  const r = await call('level_new_obj', LV.data.code, LV.data.mp, { ...NL, blend: NL.blend || null, collision_obj: NL.collision_obj || null });
  if (!r || r.cancelled || r.error) return;
  lastImport = { key: null, last: null };
  finishObjBuild(r, NL.keep_objects);
}
async function finishObjBuild(r, kept) {
  const p = r.report;
  let msg = `New level: ${p.triangles.toLocaleString()} triangles, ${p.materials} materials, ${p.textures} textures`;
  if (p.blend) msg += ` (from ${p.blend})`;
  if (p.textures_reduced) msg += `, ${p.textures_reduced} shrunk to fit the PS2's memory`;
  if (p.slopes) msg += `, ${p.slopes} slopes`;
  if (p.props_removed) msg += `, ${p.props_removed} props removed`;
  if (p.objects_removed) msg += `, ${p.objects_removed} objects removed`;
  if (p.collision_mesh) msg += `, collision from ${p.collision_mesh.file}`;
  toast(msg + (kept ? '. Objects left where they were.' : '. The start was moved onto the model (move it in Objects if it landed somewhere awkward).'));
  if (p.blend_note) setTimeout(() => toast(p.blend_note, true), 2000);
  if (p.missing_textures && p.missing_textures.length)
    setTimeout(() => toast(`Textures not found (drawn plain grey): ${p.missing_textures.join(', ')}.` + (p.texture_hint ? ' ' + p.texture_hint : ''), true), 2800);
  if (r.warning) setTimeout(() => toast(r.warning, true), 5600);
  refreshState();
  const d = await call('level_load', LV.data.code, LV.data.mp);
  if (!d.error) { LV.dirty = false; window.setLevel(d, true); }
}

/* ---------------------------------------------------------------- Library tab */
async function renderLibrary() {
  const box = document.getElementById('libInfo'); if (!box) return;
  if (!V.lib) {
    box.innerHTML = '<p class="dim">Loading the library…</p>';
    V.lib = (await call('library')).items;
  }
  const q = (document.getElementById('libSearch') || {}).value || '';
  const lv = (document.getElementById('libLevel') || {}).value || '';
  const show = (document.getElementById('libShow') || {}).value || 'all';
  const sortBy = (document.getElementById('libSort') || {}).value || 'name';
  if (!document.getElementById('libSearch')) {
    box.innerHTML = '';
    const search = el('input', { id: 'libSearch', placeholder: 'Search models…' });
    const lsel = el('select', { id: 'libLevel' }, el('option', { value: '' }, 'All levels'));
    for (const l of STATE.levels) lsel.append(el('option', { value: l.code }, l.name));
    const ssel = el('select', { id: 'libShow', title: 'Which models to list' },
      el('option', { value: 'all' }, 'All models'), el('option', { value: 'props' }, 'Props (placed in levels)'),
      el('option', { value: 'vehicles' }, 'Vehicles'), el('option', { value: 'other' }, 'Everything else'));
    const osel = el('select', { id: 'libSort', title: 'Order' },
      el('option', { value: 'name' }, 'Sort by name'), el('option', { value: 'props' }, 'Most used as a prop first'),
      el('option', { value: 'size' }, 'Biggest first'));
    search.oninput = renderLibrary; lsel.onchange = renderLibrary; ssel.onchange = renderLibrary; osel.onchange = renderLibrary;
    box.append(el('div', { class: 'row gap' }, ssel, osel));
    box.append(el('p', { class: 'dim small' }, 'Every model from every level. Click one to preview it at the view centre (3D view), position it with the gizmo, then Add to level: as a prop (its own object, like the level’s signs and trees) or baked into the scenery with collision. Textures come along.'),
      el('div', { class: 'row gap' }, search, lsel), el('div', { id: 'libList', class: 'objlist liblist' }));
  }
  const list = document.getElementById('libList'); list.innerHTML = '';
  const ql = q.toLowerCase();
  let n = 0;
  const seen = new Set();
  const rank = it => (/_pieces|_wheels|_blur|_ext/i.test(it.name) ? 1 : 0);
  const big = it => Math.max(...it.size);
  const items = [...V.lib].sort((a, b) =>
    sortBy === 'props' ? (b.prop_uses - a.prop_uses) || a.name.localeCompare(b.name)
      : sortBy === 'size' ? big(b) - big(a)
        : rank(a) - rank(b) || a.name.localeCompare(b.name));
  for (const it of items) {
    if (lv && it.code !== lv) continue;
    if (show === 'props' && !it.prop_uses) continue;
    if (show === 'vehicles' && !it.vehicle) continue;
    if (show === 'other' && (it.vehicle || it.prop_uses)) continue;
    if (ql && !(it.name.toLowerCase().includes(ql))) continue;
    const key = it.name + '|' + it.verts;
    if (!lv && seen.has(key)) continue;     // the same model in several levels: list it once
    seen.add(key);
    if (++n > 400) break;
    const on = V.placing && V.placing.kind === 'model' && V.placing.item === it;
    list.append(el('div', { class: 'it' + (on ? ' sel' : ''), title: `${it.model} · ${it.level} · ${it.verts} vertices · ${it.size.join(' × ')} units`, onclick: () => {
      if (!V.visible) return toast('Switch the view to 3D first', true);
      startModel(it);
    } }, el('span', { class: 't' }, it.name.replace(/\.vk$/, '')),
      it.prop_uses ? el('span', { class: 'badge', title: `placed ${it.prop_uses} times as a prop in the game's levels` }, `prop \u00d7${it.prop_uses}`) : null,
      el('span', { class: 'dim', style: 'margin-left:auto' }, `${it.code} · ${Math.round(Math.max(...it.size))}`)));
  }
  if (!n) list.append(el('p', { class: 'dim', style: 'padding:8px' }, 'No models match.'));
}

/* ---------------------------------------------------------------- API for app.js */
window.V3D = {
  get _v() { return V; },      // for the UI tests
  async show(on) {
    V.visible = on;
    document.getElementById('view3d').hidden = !on;
    document.getElementById('map').style.display = on ? 'none' : '';
    document.getElementById('help3d').hidden = !on;
    document.getElementById('help2d').hidden = on;
    if (!on) { cancelPlacing(); return; }
    memRefresh();
    if (!V.inited) init();
    resize();
    V.renderer.domElement.focus();
    await loadLevel();
  },
  setSkyRot(deg) {
    if (V.mdl) V.mdl.sky_rot = deg;
    if (V.sky) V.sky.rotation.z = deg * Math.PI / 180;
  },
  // a new sky dome: only the sky is built again (the view, camera and selection stay)
  async skyChanged() {
    if (!V.visible || !LV.data) return;
    const m = await call('level_models', LV.data.code, LV.data.mp);
    if (!m || m.error) return;
    V.mdl = m; V.templates = {};
    buildSky();
  },
  levelChanged() {
    camSave(V.key);
    V.key = null; V.selField = -1; V.mdl = null; cancelPlacing(); clearSurfaceSel();
    if (V.visible) loadLevel(); else { V.data = null; renderWorldTab(); }
  },
  blocksChanged() { V.dirtyMarkers = true; },
  memRefresh() { memRefresh(); },
  frame() { frameSelection(); },
  setPickMode(m) {
    V.allMode = m === 'all';
    if (m === 'all') m = 'objects';
    switchSub(m);
  },
  selectAll() { return selectAll3d(); },
  // from the Objects list
  async selectAILine(name) {
    if (!V.visible) return;
    if (V.pickMode !== 'ai' || V.allMode) window.V3D.setPickMode('ai');
    await V.ai.selectByName(LV.data.code, name);
  },
  prefab: () => startPrefab(),
  hasPropSel: () => !!(V.visible && V.pickMode === 'props' && V.propSel && V.propSel.size),
  deleteProps: () => deletePropSelection(),
  async selectPropsAt(moffs) {
    if (!V.visible) return;
    for (let k = 0; k < 100 && (V.loading || !V.props.children.length); k++) await new Promise(r => setTimeout(r, 100));
    const set = new Set(moffs);
    const objs = V.props.children.filter(c => c.userData.prop && set.has(c.userData.prop.moff));
    if (V.pickMode !== 'props' || V.allMode) window.V3D.setPickMode('props');
    V.propSel = new Set(objs);
    showPropSel();
  },
  async selectPropAt(moff) {
    if (!V.visible) return;
    for (let k = 0; k < 100 && (V.loading || !V.props.children.length); k++) await new Promise(r => setTimeout(r, 100));
    const o = V.props.children.find(c => c.userData.prop && c.userData.prop.moff === moff);
    if (!o) return toast('That prop is not loaded in the 3D view yet', true);
    if (V.pickMode !== 'props' || V.allMode) window.V3D.setPickMode('props');
    selectProp(o);
    focusOn(new THREE.Vector3().setFromMatrixPosition(o.matrix), 60);
  },
  _switch(m) {
    cancelPlacing();
    if (V.mixed) dropMixed();
    V.prefabPlacing = null;
    if (V.selProp) selectProp(null);
    if (V.pickMode === 'ai' && m !== 'ai') { V.ai.leave(); V.track.visible = V.show.track; }
    V.pickMode = m; V.gizmo && V.gizmo.detach(); clearSurfaceSel();
    if (m === 'ai') { V.track.visible = false; V.ai.enter(LV.data.code); }
    if (m === 'props' && !V.show.props) { V.show.props = true; V.props.visible = true; }
    if (V.gizmo) { V.gizmo.setMode('translate'); V.gizmo.showX = V.gizmo.showY = V.gizmo.showZ = true; }
    if (m === 'objects') V.dirtyMarkers = true;
    if (V.inited) buildWater();
    renderWorldTab();
    V.renderer && V.renderer.domElement.focus();
  },
  exportCollision: async () => {
    const r = await call('collision_export', LV.data.code, LV.data.mp);
    if (r && !r.cancelled && !r.error) toast(`Exported ${r.triangles.toLocaleString()} collision triangles to ${r.saved}`);
  },
  importCollision: async () => {
    const pk = await call('collision_pick', LV.data.code, LV.data.mp);
    if (!pk || pk.cancelled || pk.error) return;
    let replace = false;
    if (pk.has_collision) {
      replace = confirm('This level already has collision.\n\nOK = overwrite it: the level\'s own surfaces become drive-through and only the imported mesh is solid.\nCancel = keep it and add the imported mesh to it.');
    }
    toast('Importing the collision mesh…');
    const r = await call('collision_import', LV.data.code, LV.data.mp, pk.path, replace);
    if (!r || r.error) return;
    toast(`Collision: ${r.report.triangles.toLocaleString()} triangles ${replace ? 'replace the level\'s own' : 'added'}` +
          (r.report.skipped ? `, ${r.report.skipped} drive-through left out` : '') + `. Level archive ${r.report.size_mb} MB.`);
    if (r.warning) setTimeout(() => toast(r.warning, true), 2500);
    refreshState();
    if (V.visible) await loadLevel(true);
  },
  exportUnity: async () => {
    toast('Exporting to Unity…');
    const r = await call('unity_export', LV.data.code, LV.data.mp, V.unityPipe || 'URP');
    if (!r || r.cancelled) return;
    if (r.error) { toast(r.error); return; }
    const c = r.counts;
    toast(`Unity export: ${c.surfaces} surfaces, ${c.props} props, ${c.objects} objects, ${c.ai_lines} AI lines, ${c.prefabs} prefabs, ${c.sounds} sounds -> ${r.saved}`);
  },
  exportObj: async () => { const r = await call('world_export_obj', LV.data.code, LV.data.mp); if (!r.cancelled) toast(`Exported ${r.meshes} surfaces to ${r.saved}`); },
  importObj: async () => {
    const r = await call('world_import_obj', LV.data.code, LV.data.mp);
    if (r.cancelled) return;
    toast(`Updated ${r.changed} surfaces` + (r.nskipped ? `, skipped ${r.nskipped} (vertex count changed)` : ''), !!r.nskipped && !r.changed);
    if (r.changed) { refreshState(); if (V.visible) await loadLevel(true); }
  },
  renderWorldTab, renderLibrary,
  isVisible: () => V.visible,
  handlesKey: () => V.visible && document.activeElement === (V.renderer && V.renderer.domElement),
  center: () => [V.controls.target.x, V.controls.target.y, V.controls.target.z],
  _V: V,     // for tests
  _ray: (fx, fy) => {
    const r = V.renderer.domElement.getBoundingClientRect();
    setRay({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy });
    const h = ray.intersectObjects(V.world.children, false);
    const m0 = V.world.children[0];
    const bs = m0 && m0.geometry.boundingSphere;
    const fresh = new THREE.Raycaster(); fresh.ray.copy(ray.ray);
    const freshHits = fresh.intersectObjects(V.world.children, false).length;
    const farInfo = String(ray.far) + '/' + typeof ray.far;
    let sphereHits = 0;
    for (const m of V.world.children) { const s = m.geometry.boundingSphere.clone().applyMatrix4(m.matrixWorld); if (ray.ray.intersectsSphere(s)) sphereHits++; }
    return JSON.stringify({ freshHits, farInfo, n: V.world.children.length, sphereHits, bs: bs && [bs.center.toArray().map(Math.round), Math.round(bs.radius)],
      mw: m0 && m0.matrixWorld.elements.map(v => +v.toFixed(1)), layers: ray.layers.mask, mlayers: m0 && m0.layers.mask, rect: [r.left, r.top, r.width, r.height], hits: h.length, d: h[0] && h[0].distance, far: ray.far, near: ray.near,
      origin: ray.ray.origin.toArray().map(Math.round), dir: ray.ray.direction.toArray().map(v => +v.toFixed(2)) });
  },
  _pick: (fx, fy, shift) => {   // click at a fraction of the view (tests)
    const r = V.renderer.domElement.getBoundingClientRect();
    pick({ clientX: r.left + r.width * fx, clientY: r.top + r.height * fy, shiftKey: !!shift, ctrlKey: false });
    return V.sel.size;
  },
};
