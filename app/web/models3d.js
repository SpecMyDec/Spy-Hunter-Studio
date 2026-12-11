/* Models & Animations page: any model from any level (or the menus) with its
   vkJointAnimation clips, played on the model's own transform hierarchy. */
import * as THREE from 'three';
import { OrbitControls } from './OrbitControls.js';

const M = {
  inited: false, src: null, cat: null, model: null, rig: null, anim: null, animIdx: -1,
  playing: false, t: 0, speed: 1, loop: true, onlyAnimated: false, q: '', showWheels: true,
};
const b64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0)).buffer;
const jkey = s => s.replace(/^_+/, '').toLowerCase();

/* ---------------------------------------------------------------- viewer */
function initViewer() {
  const host = document.getElementById('mdlView');
  const r = new THREE.WebGLRenderer({ antialias: true });
  r.setPixelRatio(window.devicePixelRatio);
  host.append(r.domElement);
  M.renderer = r;
  M.scene = new THREE.Scene();
  M.scene.background = new THREE.Color(window.themeColor ? themeColor('viewer-bg', '#24282d') : 0x24282d);
  window.addEventListener('themechange', () => { M.scene.background = new THREE.Color(themeColor('viewer-bg', '#24282d')); });
  M.camera = new THREE.PerspectiveCamera(45, 1, 0.05, 5000);
  M.camera.up.set(0, 0, 1);
  M.controls = new OrbitControls(M.camera, r.domElement);
  M.controls.enableDamping = true;
  const lookBtn = () => {      // the 3D view's 'Turn the camera with' choice (view3d.js)
    let right = false;
    try { right = localStorage.getItem('satcom.lookButton') === 'right'; } catch (e) { /* no storage */ }
    M.controls.mouseButtons = { LEFT: right ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY,
                                RIGHT: right ? THREE.MOUSE.ROTATE : THREE.MOUSE.PAN };
  };
  lookBtn();
  window.addEventListener('lookbuttonchange', lookBtn);
  M.scene.add(new THREE.HemisphereLight(0xffffff, 0x404850, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6); sun.position.set(3, -4, 6); M.scene.add(sun);
  M.grid = new THREE.GridHelper(20, 20, 0x556070, 0x3a4048); M.grid.rotation.x = Math.PI / 2; M.scene.add(M.grid);
  M.root = new THREE.Group(); M.scene.add(M.root);
  M.texLoader = new THREE.TextureLoader();
  new ResizeObserver(resize).observe(host);
  resize();
  let last = performance.now();
  const loop = now => {
    requestAnimationFrame(loop);          // schedule first: an error below must not stop the viewer
    const dt = Math.min(0.1, (now - last) / 1000); last = now;
    try {
      if (M.playing && M.anim && M.rig) {
        M.t += dt * M.speed / M.anim.duration;
        if (M.t >= 1) { if (M.loop) M.t %= 1; else { M.t = 1; M.playing = false; updatePlayBtn(); } }
        applyAnim(); syncSlider();
      }
      M.controls.update();
      r.render(M.scene, M.camera);
    } catch (e) { M.playing = false; console.error(e); }
  };
  requestAnimationFrame(loop);
}
function resize() {
  const host = document.getElementById('mdlView');
  const w = host.clientWidth, h = host.clientHeight;
  if (!w || !h) return;
  M.renderer.setSize(w, h);
  M.camera.aspect = w / h; M.camera.updateProjectionMatrix();
}
function setStatus(s) { const e = document.getElementById('mdlStatus'); e.textContent = s; e.style.display = s ? '' : 'none'; }

/* ---------------------------------------------------------------- model */
function texture(url) {
  if (!url) return null;
  const t = M.texLoader.load(url);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
  return t;
}
function clearModel() {
  for (const c of [...M.root.children]) {
    M.root.remove(c);
    c.geometry && c.geometry.dispose();
    if (c.material) { c.material.map && c.material.map.dispose(); c.material.dispose(); }
  }
  M.rig = null;
}
async function loadModel(name) {
  M.model = name; renderModelList();
  M.playing = false; M.anim = null; M.animIdx = -1; M.base = null;     // the old clip belongs to the old model
  const ticket = (M.loadTicket = (M.loadTicket || 0) + 1);
  setStatus('Loading ' + name + '…');
  let d;
  try { d = await call('anim_model', modelSrc(name), name); } finally { setStatus(''); }
  if (ticket !== M.loadTicket) return;      // another model was picked meanwhile
  clearModel();
  const texCache = {};
  const nodes = d.nodes.map(n => {
    const local = new THREE.Matrix4().fromArray(n.local);
    const p = new THREE.Vector3(), q = new THREE.Quaternion(), s = new THREE.Vector3();
    local.decompose(p, q, s);
    return { name: n.name, key: jkey(n.name || ''), parent: n.parent, rest: local, restP: p, restQ: q, restS: s,
             local: local.clone(), world: new THREE.Matrix4() };
  });
  const meshes = [];
  for (const p of d.parts) {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(b64(p.pos)), 3));
    geo.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(b64(p.uv)), 2));
    geo.setIndex(new THREE.BufferAttribute(new Uint32Array(b64(p.idx)), 1));
    geo.computeVertexNormals();   // the stored s8 normals give random dark triangles
    geo.computeBoundingSphere();
    const map = p.tex ? (texCache[p.tex] ||= texture(d.textures[p.tex])) : null;
    const mat = new THREE.MeshLambertMaterial({ map, color: map ? 0xffffff : 0xb0b8c0, side: THREE.DoubleSide,
      alphaTest: map && d.alpha[p.tex] === 'cut' ? 0.35 : 0 });
    if (map && d.alpha[p.tex] === 'blend') { mat.transparent = true; mat.depthWrite = false; mat.alphaTest = 0.02; }
    if (/invisible|shadow/i.test(p.tex)) { mat.transparent = true; mat.opacity = 0.0; mat.depthWrite = false; }
    const mesh = new THREE.Mesh(geo, mat);
    mesh.matrixAutoUpdate = false;
    mesh.userData = { node: p.node, rest: p.rest ? new THREE.Matrix4().fromArray(p.rest) : null, wheel: !!p.wheel };
    M.root.add(mesh); meshes.push(mesh);
  }
  // which named part each node sits under (for showing one mode of a multi-mode model)
  for (const n of nodes) {
    const chain = [];
    for (let k = nodes.indexOf(n); k >= 0; k = nodes[k].parent) chain.push(nodes[k].key);
    n.chain = chain;
  }
  M.rig = { nodes, meshes, wheels: d.wheels };
  M.rig.modes = nodes.some(n => n.key === 'car_boat') && nodes.some(n => n.key === 'bike_jetski');
  document.getElementById('mdlWheelsRow').style.display = d.wheels ? '' : 'none';
  document.getElementById('mdlModeRow').style.display = M.rig.modes ? '' : 'none';
  const fit = (M.cat.models.find(m => m.name === name) || {}).anims || [];
  // base pose: parts that only carry placeholder matrices get their real place from the
  // model's biggest animation, so pose the model with its first frame
  if (fit.length) {
    // every animation of the model, biggest first; each part takes its first frame from the
    // first animation that drives it (the spy car's guns are only in the gun / escape clips)
    const order = [...fit].sort((a, b) => M.cat.anims[b].joints.length - M.cat.anims[a].joints.length);
    const covered = new Set();
    M.base = [];
    for (const i of order) {
      const a = await animCall(i);
      if (ticket !== M.loadTicket) return;
      for (const tr of tracksFor(a.joints)) if (!covered.has(tr.node)) { covered.add(tr.node); M.base.push(tr); }
    }
  }
  applyAnim();
  frameModel();
  renderAnimList();
  if (fit.length) selectAnim(fit[0], false); else renderAnimBar();
}
function modelSrc(name) {
  if (M.src !== 'ALL') return M.src;
  const m = M.cat.models.find(x => x.name === name);
  return m ? m.src : M.src;
}
function animCall(i) {        // anim_data for catalog id i
  const a = M.cat.anims[i];
  return M.src === 'ALL' ? call('anim_data', a.src, a.li) : call('anim_data', M.src, i);
}
function tracksFor(joints) {
  const byKey = {};
  for (const j of joints) (byKey[jkey(j.name)] ||= []).push(j);
  const tracks = [];
  M.rig.nodes.forEach((n, idx) => { const js = byKey[n.key]; if (n.key && js) tracks.push({ node: idx, j: js[0] }); });
  return tracks;
}
function modeFor(animName) {
  const sel = document.getElementById('mdlMode').value;
  if (sel !== 'auto') return sel;
  const a = (animName || '').toLowerCase();
  if (/escape/.test(a)) return 'all';
  if (/bike|jetski/.test(a)) return 'bike';
  return 'car';
}
function hiddenNode(n) {
  if (n.chain.some(k => /_lod$/.test(k))) return true;               // low-detail copies
  if (n.chain.some(k => /brake_on$/.test(k))) return true;           // brake lights: show the "off" state
  if (M.rig.modes) {
    const mode = modeFor(M.anim && M.anim.name);
    if (mode === 'car' && n.chain.includes('bike_jetski')) return true;
    if (mode === 'bike' && n.chain.includes('car_boat')) return true;
  }
  return false;
}
function frameModel() {
  const box = new THREE.Box3();
  for (const m of M.rig.meshes) if (m.visible) { m.geometry.computeBoundingBox(); box.union(m.geometry.boundingBox.clone().applyMatrix4(m.matrix)); }
  if (box.isEmpty()) return;
  const c = box.getCenter(new THREE.Vector3()), sz = box.getSize(new THREE.Vector3()).length() || 1;
  M.controls.target.copy(c);
  M.camera.position.copy(c).add(new THREE.Vector3(sz * 0.9, -sz * 1.1, sz * 0.55));
  M.camera.near = sz / 200; M.camera.far = sz * 50; M.camera.updateProjectionMatrix();
  M.grid.position.set(c.x, c.y, box.min.z);
  M.grid.scale.setScalar(Math.max(0.5, sz / 10));
}

/* ---------------------------------------------------------------- animation */
async function selectAnim(i, play = true) {
  M.animIdx = i;
  const a = await animCall(i);
  const fr = a.frames || [0, 0];
  const frames = Math.max(1, fr[1] - fr[0]);
  if (!M.rig) return;
  const tracks = tracksFor(a.joints);
  M.anim = { name: a.name, frames, duration: frames / 30, tracks, joints: a.joints.length, hit: tracks.length };
  M.t = 0; M.playing = play;
  renderAnimList(); renderAnimBar(); applyAnim();
}
function sample(keys, t, w) {
  if (!keys.length) return null;
  if (t <= keys[0][0]) return keys[0].slice(1);
  const last = keys[keys.length - 1];
  if (t >= last[0]) return last.slice(1);
  let k = 1;
  while (k < keys.length && keys[k][0] < t) k++;
  const a = keys[k - 1], b = keys[k];
  const f = (t - a[0]) / Math.max(1e-6, b[0] - a[0]);
  if (w === 4) {   // quaternion: slerp
    const qa = new THREE.Quaternion(a[1], a[2], a[3], a[4]), qb = new THREE.Quaternion(b[1], b[2], b[3], b[4]);
    const q = qa.slerp(qb, f);
    return [q.x, q.y, q.z, q.w];
  }
  return a.slice(1).map((v, i) => v + (b[i + 1] - v) * f);
}
function applyAnim() {
  if (!M.rig) return;
  for (const n of M.rig.nodes) n.local.copy(n.rest);
  // per animated node: start from its stored pose, then the base pose's keys, then the clip's
  const pose = new Map();
  const layers = [];
  if (M.base) layers.push([M.base, 0]);
  if (M.anim) layers.push([M.anim.tracks, M.t]);
  for (const [tracks, time] of layers) {
    for (const tr of tracks) {
      const n = M.rig.nodes[tr.node];
      if (!n) continue;
      let ps = pose.get(tr.node);
      if (!ps) { ps = { p: n.restP.clone(), q: n.restQ.clone(), s: n.restS.clone() }; pose.set(tr.node, ps); }
      const r = sample(tr.j.rot, time, 4), t = sample(tr.j.pos, time, 3), sc = sample(tr.j.scale, time, 3);
      // the game's matrices are row-vector: a quaternion's matrix there is the
      // transpose of three's, so three needs the conjugate (checked on 310 keys)
      if (r) ps.q.set(-r[0], -r[1], -r[2], r[3]);
      if (t) ps.p.set(t[0], t[1], t[2]);
      if (sc) ps.s.set(sc[0], sc[1], sc[2]);
    }
  }
  for (const [idx, ps] of pose) M.rig.nodes[idx].local.compose(ps.p, ps.q, ps.s);
  updatePose();
}
function updatePose() {
  const nodes = M.rig.nodes;
  for (const n of nodes) {
    if (n.parent >= 0) n.world.multiplyMatrices(nodes[n.parent].world, n.local);
    else n.world.copy(n.local);
  }
  for (const m of M.rig.meshes) {
    const u = m.userData;
    if (u.node >= 0) m.matrix.copy(nodes[u.node].world); else if (u.rest) m.matrix.copy(u.rest); else m.matrix.identity();
    m.visible = !(u.wheel && !M.showWheels) && !(u.node >= 0 && hiddenNode(nodes[u.node]));
    m.matrixWorldNeedsUpdate = true;
  }
}

/* ---------------------------------------------------------------- UI */
function renderModelList() {
  const box = document.getElementById('mdlList'); box.innerHTML = '';
  if (!M.cat) return;
  const q = M.q.toLowerCase();
  const items = M.cat.models.filter(m => (!M.onlyAnimated || m.anims.length) && (!q || m.label.toLowerCase().includes(q)));
  document.getElementById('mdlCount').textContent = `${M.cat.models.length} models · ${M.cat.anims.length} animations`;
  for (const m of items) {
    box.append(el('div', { class: 'aurow' + (m.name === M.model ? ' sel' : ''), onclick: () => loadModel(m.name) },
      el('span', { class: 'grow' }, m.label, m.level && M.src === 'ALL' ? el('span', { class: 'dim small' }, '  · ' + m.level) : null),
      m.anims.length ? el('span', { class: 'badge' }, `▶ ${m.anims.length}`) : null,
      el('span', { class: 'dim small' }, `${m.verts}`)));
  }
  if (!items.length) box.append(el('p', { class: 'dim pad' }, 'No models match.'));
}
function renderAnimList() {
  const box = document.getElementById('mdlAnims'); box.innerHTML = '';
  if (!M.cat || !M.model) { box.append(el('p', { class: 'dim pad' }, 'Pick a model.')); return; }
  const fit = (M.cat.models.find(m => m.name === M.model) || {}).anims || [];
  if (!fit.length) box.append(el('p', { class: 'dim pad' }, 'No animation in this archive drives this model.'));
  for (const i of fit) {
    const a = M.cat.anims[i];
    box.append(el('div', { class: 'aurow' + (i === M.animIdx ? ' sel' : ''), onclick: () => selectAnim(i) },
      el('button', { class: 'play', onclick: ev => { ev.stopPropagation(); selectAnim(i); } }, '▶'),
      el('span', { class: 'grow' }, a.name.replace(/\.vkanim$/i, '')),
      el('span', { class: 'dim small' }, `${a.joints.length} parts · ${(Math.max(1, a.frames[1] - a.frames[0]) / 30).toFixed(1)} s`)));
  }
}
function renderAnimBar() {
  const on = !!M.anim;
  document.getElementById('mdlAnimName').textContent = on ? `${M.anim.name}  ·  moves ${M.anim.hit} of ${M.anim.joints} parts` : 'No animation';
  ['mdlPlay', 'mdlSlider', 'mdlSpeed', 'mdlRestart', 'mdlExpOne'].forEach(id => document.getElementById(id).disabled = !on);
  const fit = (M.cat && M.model && (M.cat.models.find(m => m.name === M.model) || {}).anims) || [];
  document.getElementById('mdlExpModel').disabled = !fit.length;
  document.getElementById('mdlExpAll').disabled = !(M.cat && M.cat.models.some(m => m.anims.length));
  updatePlayBtn(); syncSlider();
}
async function exportAnim(which) {
  if (!M.model) return;
  setStatus('Exporting…');
  let r;
  const local = which === 'all' || M.src !== 'ALL' ? which : M.cat.anims[which].li;
  try { r = await call('anim_export', modelSrc(M.model), M.model, local); } finally { setStatus(''); }
  if (!r || r.cancelled) return;
  if (r.error) return toast(r.error, true);
  toast(`Saved ${r.anims} animation${r.anims === 1 ? '' : 's'} with the model: ${r.path}`);
}
async function exportEvery() {
  setStatus('Exporting every animated model of every level…');
  let r;
  try { r = await call('anim_export_every', null); } finally { setStatus(''); }
  if (!r || r.cancelled) return;
  if (r.error) return toast(r.error, true);
  toast(`Saved ${r.files} models with ${r.anims} animations to ${r.path}` + (r.failed && r.failed.length ? ` (${r.failed.length} failed: ${r.failed[0]})` : ''), !!(r.failed && r.failed.length));
}
function updatePlayBtn() { document.getElementById('mdlPlay').textContent = M.playing ? '❚❚ Pause' : '▶ Play'; }
function syncSlider() {
  const s = document.getElementById('mdlSlider');
  s.value = Math.round(M.t * 1000);
  const fr = M.anim ? Math.round(M.t * M.anim.frames) : 0;
  document.getElementById('mdlTime').textContent = M.anim ? `frame ${fr} / ${M.anim.frames}  ·  ${(M.t * M.anim.duration).toFixed(2)} s` : '';
}

async function loadSource(src) {
  M.src = src; M.model = null; M.anim = null; M.animIdx = -1;
  if (M.rig) clearModel();
  document.getElementById('mdlList').innerHTML = '<p class="dim pad">Reading models…</p>';
  M.cat = await call('anim_catalog', src);
  renderModelList(); renderAnimList(); renderAnimBar();
  const first = M.cat.models.find(m => m.anims.length) || M.cat.models[0];
  if (first) loadModel(first.name);
}

async function initModelsPage() {
  if (M.inited) return; M.inited = true;
  initViewer();
  const r = await call('anim_sources');
  const sel = document.getElementById('mdlSrc');
  sel.append(el('option', { value: 'ALL' }, 'All levels (every model)'));
  for (const s of r.sources) sel.append(el('option', { value: s.id }, s.label));
  sel.value = r.sources[0].id;
  sel.addEventListener('change', () => loadSource(sel.value));
  document.getElementById('mdlSearch').addEventListener('input', e => { M.q = e.target.value; renderModelList(); });
  document.getElementById('mdlOnlyAnim').addEventListener('change', e => { M.onlyAnimated = e.target.checked; renderModelList(); });
  document.getElementById('mdlWheels').addEventListener('change', e => { M.showWheels = e.target.checked; if (M.rig) updatePose(); });
  document.getElementById('mdlPlay').addEventListener('click', () => {
    if (!M.anim) return;
    if (!M.playing && M.t >= 1) M.t = 0;
    M.playing = !M.playing; updatePlayBtn();
  });
  document.getElementById('mdlRestart').addEventListener('click', () => { M.t = 0; applyAnim(); syncSlider(); });
  document.getElementById('mdlSlider').addEventListener('input', e => { M.t = e.target.value / 1000; M.playing = false; updatePlayBtn(); applyAnim(); syncSlider(); });
  document.getElementById('mdlSpeed').addEventListener('change', e => { M.speed = +e.target.value; });
  document.getElementById('mdlLoop').addEventListener('change', e => { M.loop = e.target.checked; });
  document.getElementById('mdlFrame').addEventListener('click', () => M.rig && frameModel());
  document.getElementById('mdlRest').addEventListener('click', () => { M.anim = null; M.animIdx = -1; M.playing = false; applyAnim(); renderAnimList(); renderAnimBar(); });
  document.getElementById('mdlMode').addEventListener('change', () => { if (M.rig) updatePose(); });
  document.getElementById('mdlExpOne').addEventListener('click', () => { if (M.animIdx >= 0) exportAnim(M.animIdx); });
  document.getElementById('mdlExpModel').addEventListener('click', () => exportAnim('all'));
  document.getElementById('mdlExpAll').addEventListener('click', exportEvery);
  await loadSource(sel.value);
}
function stepAnim(dir) {
  const fit = (M.cat && M.model && (M.cat.models.find(m => m.name === M.model) || {}).anims) || [];
  if (!fit.length) return;
  const k = fit.indexOf(M.animIdx);
  const n = k < 0 ? (dir > 0 ? 0 : fit.length - 1) : Math.min(fit.length - 1, Math.max(0, k + dir));
  if (fit[n] === M.animIdx) return;
  selectAnim(fit[n]).then(() => {
    const row = document.querySelector('#mdlAnims .aurow.sel');
    if (row) row.scrollIntoView({ block: 'nearest' });
  });
}
window.addEventListener('keydown', e => {
  const page = document.getElementById('page-models');
  if (!page || !page.classList.contains('active')) return;
  if (['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
  if (e.key === 'ArrowDown') { e.preventDefault(); stepAnim(1); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); stepAnim(-1); }
});
pageInit.models = initModelsPage;
window.MDL = { M, loadSource, loadModel, selectAnim };
