'use strict';
/* Satcom (Spy Hunter modding tool) front end. Talks to Python through window.pywebview.api. */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'html') e.innerHTML = v;
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined) e.append(k.nodeType ? k : document.createTextNode(k));
  return e;
};
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

let API = null;
async function call(name, ...args) {
  const r = await API[name](...args);
  if (r && r.error) { toast(r.error, true); throw new Error(r.error); }
  return r;
}
let toastT = null;
function toast(msg, err = false) {
  const t = $('#toast');
  t.textContent = msg; t.className = 'show' + (err ? ' err' : '');
  clearTimeout(toastT); toastT = setTimeout(() => t.className = '', err ? Math.max(6000, String(msg).length * 70) : 2600);
}

/* ================================================================ state / home */
let STATE = null;
function applyState(s) {
  STATE = s;
  // the theme kept in the workspace wins over this browser's copy (a new machine, a reset WebView)
  if (s.settings.theme && JSON.stringify(themeFull(s.settings.theme)) !== JSON.stringify(themeFull(THEME))) applyTheme(s.settings.theme, false);
  $('#setIso').value = s.settings.iso || '';
  if (s.engine && $('#engineInfo')) $('#engineInfo').textContent = 'Running on ' + s.engine;
  $('#setPcsx2').value = s.settings.pcsx2 || '';
  $('#setOut').value = s.settings.out_iso || '';
  if ($('#optDebugMod')) $('#optDebugMod').checked = !!s.settings.debug_mod;
  if ($('#optRam128')) $('#optRam128').checked = !!s.settings.ram128;
  if ($('#optAspect')) $('#optAspect').value = s.settings.aspect || '';
  const st = $('#isoStatus');
  st.textContent = s.iso_ok ? 'Spy Hunter (USA) disc found.' : s.iso_msg;
  st.className = 'status ' + (s.iso_ok ? 'ok' : 'bad');
  $('#modCount').textContent = `(${s.modded.length})`;
  const ml = $('#modList'); ml.innerHTML = '';
  if (!s.modded.length) ml.append(el('p', { class: 'dim' }, 'Nothing modded yet.'));
  for (const f of s.modded) {
    ml.append(el('div', { class: 'mf' }, el('span', {}, f),
      el('button', { class: 'danger', onclick: async () => { applyState(await call('revert', f)); afterRevert(f); } }, 'Revert')));
  }
  $('#topstatus').textContent = s.iso_ok ? `${s.modded.length} modded file${s.modded.length === 1 ? '' : 's'} · workspace: ${s.workspace}` : s.iso_msg;
}
async function refreshState() { applyState(await call('state')); if (window.V3D && V3D.memRefresh) V3D.memRefresh(); }
document.addEventListener('change', async e => {
  if (e.target && e.target.id === 'optRam128') {
    await call('ram128_set', e.target.checked); await refreshState();
    toast(e.target.checked ? '128 MB RAM on for the next Build (turn on "Enable 128MB RAM (Dev Console)" in PCSX2)' : '128 MB RAM off for the next Build');
    if (window.V3D && V3D.memRefresh) V3D.memRefresh();
  }
  if (e.target && e.target.id === 'optAspect') {
    await call('aspect_set', e.target.value); await refreshState();
    toast(e.target.value ? `Screen shape ${e.target.value} for the next Build` : 'The game’s 4:3 for the next Build');
  }
  if (e.target && e.target.id === 'optDebugMod') {
    applyState(await call('set_debug_mod', e.target.checked));
    toast(e.target.checked ? 'Debug mod on: it goes into the next Build' : 'Debug mod off for the next Build');
  }
});
function afterRevert(f) {
  if (LV.data && Object.values(LV.data.files).includes(f)) loadLevel();
  if (f === 'DATA/DAMAGE.TXT' && DMG.data) loadDamage();
  if (f === 'DATA/TARGET.TXT' && TGT.data) loadTargets();
  if (TEX.path === f) loadTexArchive(f);
}

/* ================================================================ navigation */
const pageInit = {};
function showPage(name) {
  $$('nav a').forEach(a => a.classList.toggle('active', a.dataset.page === name));
  $$('.page').forEach(p => p.classList.toggle('active', p.id === 'page-' + name));
  if (pageInit[name] && !pageInit[name].done) { pageInit[name].done = true; pageInit[name](); }
  if (name === 'build') renderBackups();
  if (name === 'levels') requestAnimationFrame(() => { resizeMap(); });
}

/* ================================================================ build / play */
async function build() {
  // the build only uses saved files: an open level with unsaved edits is saved first
  let saved = '';
  if (LV.dirty && LV.data) {
    await saveLevel();
    saved = `Saved your changes to ${LV.data.code}${LV.data.mp ? ' (2-player)' : ''} first.\n`;
  }
  showPage('build');
  const log = $('#buildLog');
  log.textContent = saved + 'Starting…';
  $$('#btnBuild,#btnBuild2').forEach(b => b.disabled = true);
  try {
    await call('build_start');
    for (;;) {
      await new Promise(r => setTimeout(r, 500));
      const j = await call('build_status');
      log.textContent = saved + j.log.join('\n');
      if (j.done) { toast(j.error ? 'Build failed' : 'Modded ISO built', !!j.error); break; }
    }
  } finally { $$('#btnBuild,#btnBuild2').forEach(b => b.disabled = false); renderBackups(); }
}
/* the kept earlier builds (ISO backups) */
async function renderBackups() {
  const box = $('#bakList'); if (!box) return;
  const r = await call('iso_backups');
  box.innerHTML = '';
  if (!r || r.error) return;
  if (!r.backups.length) { box.append(el('span', { class: 'dim' }, 'None yet: each build keeps the previous modded ISO here.')); return; }
  for (const b of r.backups) {
    const when = new Date(b.time * 1000).toLocaleString();
    box.append(el('div', { class: 'row gap', style: 'margin:2px 0' },
      el('span', { style: 'flex:1' }, when, el('span', { class: 'dim' }, `  ${(b.size / 1048576).toFixed(0)} MB \u00b7 ${b.name}`)),
      el('button', { onclick: async () => {
        if (!confirm(`Make the build from ${when} the modded ISO again? The current one is kept in the backups instead.`)) return;
        const x = await call('iso_backup_restore', b.path);
        if (x && !x.error) { toast('Restored: Play modded starts that build'); renderBackups(); }
      } }, 'Restore')));
  }
}
async function play(which) {
  const r = await call('play', which);
  toast('Starting PCSX2 with ' + r.iso);
}

/* ================================================================ LEVELS */
const KIND_COLORS = {
  StartPos: '#ffffff', AI: '#e0955a', Plane: '#d96bd0', Target: '#d9645a', Weapon: '#d9a94f',
  Waypoint: '#5b9dd9', SatCom: '#6fbf7a', VanDrop: '#4fd1c5', Pfx: '#f2e35b', Sound: '#8c96a0',
  Reverb: '#5f6870', Voice: '#a68fd6', Splash: '#7fb2ff',
};
const NPC_COLOR = '#9fc87a';
KIND_COLORS.Traffic = NPC_COLOR;
KIND_COLORS['AI lines'] = '#45e07a';
KIND_COLORS.Props = '#9a9aa8';
const POINT_KEYS = ['XYZ', 'TrigXYZ', 'BreakOffTrigXYZ', 'LeftXYZ', 'RightXYZ', 'EXYZ'];
const DEFAULT_HIDDEN = new Set(['Sound', 'Reverb', 'Voice', 'SatCom']);
/* The game reads an object's lines in a fixed order and drops the object when 'Enabled' is
   not where it expects it (objtxt.ORDER in the Studio): per kind, the lines before
   'Enabled' in order, then the trigger lines after it. */
const GAME_ORDER = {
  AI: [['Type', 'XYZ', 'HPR', 'Speed', 'Attack Proximity', 'Attack Distance', 'Attack Minimum Distance', 'Obsolete Distance', 'Formation', 'Objective'], ['BreakOffTrigXYZ', 'TrigXYZ', 'Trig Delay', 'Trig Radius']],
  Plane: [['Type', 'XYZ', 'Objective'], ['TrigXYZ', 'Trig Delay', 'Trig Radius']],
  Target: [['Type', 'XYZ', 'HPR', 'SplineNumber', 'Speed', 'Regen', 'Objective'], ['TrigXYZ']],
  Waypoint: [['LeftXYZ', 'RightXYZ', 'Objective', 'Height'], []],
  Reverb: [['LeftXYZ', 'RightXYZ', 'Type', 'Depth'], []],
  Voice: [['LeftXYZ', 'RightXYZ', 'Type'], []],
  Weapon: [['Type', 'XYZ', 'HPR', 'Vel', 'Timeout', 'Objective'], ['TrigXYZ']],
  Pfx: [['Type', 'XYZ', 'HPR', 'Scale', 'Objective'], ['TrigXYZ']],
  Sound: [['Type', 'Name', 'Volume', 'Pitch', 'Distance', 'Falloff', 'XYZ', 'EXYZ', 'Direction', 'Angle', 'AngleFalloff'], ['TrigXYZ']],
  Splash: [['XYZ', 'Radius', 'Depth', 'Delay'], ['TrigXYZ']],
  VanDrop: [['XYZ', 'Last'], []], SatCom: [['XYZ', 'HPR', 'Objective'], []], StartPos: [['XYZ', 'HPR'], []],
};
function gameOrder(kind, fields) {
  const o = GAME_ORDER[kind];
  if (!o || !fields.some(f => f[0] === 'Enabled')) return fields;
  const [before, after] = o;
  const head = fields.filter(f => before.includes(f[0])).sort((a, b) => before.indexOf(a[0]) - before.indexOf(b[0]));
  const other = fields.filter(f => !before.includes(f[0]) && !after.includes(f[0]) && f[0] !== 'Enabled');
  const en = fields.filter(f => f[0] === 'Enabled').slice(-1);
  const tail = [], pending = [];
  for (const f of fields.filter(f => after.includes(f[0]))) {
    if ((f[0] === 'Trig Delay' || f[0] === 'Trig Radius') && !tail.some(g => g[0] === 'TrigXYZ')) { pending.push(f); continue; }
    tail.push(f);
    if (f[0] === 'TrigXYZ' && pending.length) tail.push(...pending.splice(0));
  }
  return [...head, ...other, ...en, ...tail, ...pending];
}
const NEW_TEMPLATES = {
  AI: [['Type', 'NPC_Sports_Car'], ['XYZ', ''], ['HPR', '0.000000 0.000000 0.000000'], ['Speed', '40.000000'], ['Enabled', '1'], ['TrigXYZ', '']],
  Target: [['Type', 'Yellow_Bouy'], ['XYZ', ''], ['HPR', '0.000000 0.000000 0.000000'], ['Objective', '0'], ['Enabled', '1']],
  Weapon: [['Type', 'R_Mine'], ['XYZ', ''], ['HPR', '0.000000 0.000000 0.000000'], ['Vel', '0.000000 0.000000 0.000000'], ['Enabled', '1']],
  Plane: [['Type', 'AttackHeli'], ['XYZ', ''], ['Enabled', '1'], ['TrigXYZ', '']],
  Pfx: [['Type', 'explosion'], ['XYZ', ''], ['HPR', '0.000000 0.000000 0.000000'], ['Scale', '1.000000'], ['Enabled', '1']],
  SatCom: [['XYZ', ''], ['HPR', '0.000000 0.000000 0.000000'], ['Enabled', '1']],
  VanDrop: [['XYZ', ''], ['Last', '0'], ['Enabled', '1']],
  StartPos: [['XYZ', ''], ['HPR', '0.000000 0.000000 0.000000'], ['Enabled', '1']],
  Traffic: [['Type', 'NPC_Sports_Car'], ['XYZ', ''], ['HPR', '0.000000 0.000000 0.000000'], ['Speed', '40.000000'], ['Enabled', '1'], ['TrigXYZ', '']],
  // gates across the road (LeftXYZ to RightXYZ), as the shipped levels write them
  Waypoint: [['LeftXYZ', ''], ['RightXYZ', ''], ['Objective', '-1'], ['Height', '8.000000'], ['Enabled', '1']],
  Reverb: [['LeftXYZ', ''], ['RightXYZ', ''], ['Type', '1'], ['Depth', '0.500000'], ['Enabled', '1']],
  Voice: [['LeftXYZ', ''], ['RightXYZ', ''], ['Type', '48'], ['Enabled', '1']],
  Splash: [['XYZ', ''], ['Radius', '0.500000'], ['Depth', '1.000000'], ['Delay', '0.100000'], ['Enabled', '1']],
};
/* Reverb Type = the sound chip's reverb preset (ShAudio::SetReverb -> asRevPreset, 0 to 10;
   Depth 0 to 1); the PS2 SPU2's standard reverb modes, in their order */
const REVERB_PRESETS = ['Off', 'Room', 'Studio (small)', 'Studio (medium)', 'Studio (large)', 'Hall', 'Space', 'Echo', 'Delay', 'Pipe', 'Preset 10'];
const GATE_KINDS = new Set(['Waypoint', 'Reverb', 'Voice']);
const GATE_HALF = 10;      // a new gate is 20 units wide (the shipped ones are ~18)
// traffic = AI blocks whose Type is a civilian NPC_ vehicle; shown, filtered and added as their own kind
function isTraffic(b) { return b.kind === 'AI' && /^NPC_/.test(getField(b, 'Type') || ''); }
function dispKind(b) { return isTraffic(b) ? 'Traffic' : b.kind; }

const LV = { data: null, blocks: [], sel: -1, dirty: false, hidden: new Set(DEFAULT_HIDDEN),
  view: { cx: 0, cy: 0, scale: 1 }, drag: null, handles: [], npc: null, pfx: null, multi: new Set(), anchor: -1,
  extras: { props: [], ai: [] }, xsel: null, xmulti: new Set(), xanchor: null };

function lvSetDirty(v) { LV.dirty = v; $('#lvDirty').textContent = v ? 'Unsaved changes' : ''; }

function rebuildLevelSelect(pick) {
  // the level list changed (the 15th mission added or removed)
  const sel = $('#lvSel');
  const cur = pick || sel.value;
  sel.innerHTML = '';
  for (const l of STATE.levels) sel.append(el('option', { value: l.code }, `${l.name} (${l.code})`));
  sel.value = STATE.levels.some(l => l.code === cur) ? cur : STATE.levels[0].code;
  loadLevel();
}
async function initLevels() {
  const sel = $('#lvSel');
  for (const l of STATE.levels) sel.append(el('option', { value: l.code }, `${l.name} (${l.code})`));
  sel.addEventListener('change', () => loadLevel());
  $$('#lvMode button').forEach(b => b.addEventListener('click', () => {
    $$('#lvMode button').forEach(x => x.classList.toggle('on', x === b)); loadLevel();
  }));
  $('#lvSave').addEventListener('click', saveLevel);
  $$('#lvView button').forEach(b => b.addEventListener('click', () => {
    $$('#lvView button').forEach(x => x.classList.toggle('on', x === b));
    if (!window.V3D) return toast('The 3D view failed to load', true);
    V3D.show(b.dataset.v === '3d');
    if (b.dataset.v !== '3d') resizeMap();
  }));
  $('#lvRevert').addEventListener('click', async () => {
    if (!confirm('Put this level back to the original game? Every saved change to it is thrown away, story and 2-player: objects, traffic, effects, geometry, props, water, the AI driving lines and a resize.')) return;
    lvSetDirty(false);
    uiSound('FE_Denied');
    const d = await call('level_revert', LV.data.code, LV.data.mp);
    setLevel(d, false); refreshState();
    toast(d.reverted && d.reverted.length ? `Level back to the original (${d.reverted.length} file${d.reverted.length > 1 ? 's' : ''} reverted)` : 'Level was already the original');
  });
  $('#objSearch').addEventListener('input', renderObjList);
  $('#lvNew').addEventListener('click', async () => {
    const n = (STATE.custom_levels || []).length;
    if (confirm((n ? `Add another custom level? (you have ${n})\n\nCustom levels share mission card 15 in the game's mission menu (after Middle East): L1 / R1 on that card flips between them, each with its own title, briefing and level files.` : 'Add a custom level to the game?\n\nThe game has an unused level slot: it becomes mission card 15 in the mission menu, after Middle East, with your own title and briefing. Add more later: L1 / R1 on card 15 flips between them.') + '\n\nA new one starts as a blank mission (a start, an objective gate and the end gate) on a copy of Key West 1; give it your own road with New level from a model.\n\nOK = add a custom level.\nCancel = build a new level from a model in this level’s place instead.')) {
      const r = await call('custom_level_add', '');
      if (!r || r.error) return;
      await refreshState();
      rebuildLevelSelect(r.code);
      toast(`Custom level ${r.code} added: it is at the end of the level list`);
      return;
    }
    // the New level section lives in the World tab of the 3D view
    if (!V3D.isVisible()) { $$('#lvView button').forEach(b => b.classList.toggle('on', b.dataset.v === '3d')); V3D.show(true); }
    $$('#sideTabs button').forEach(x => x.classList.toggle('on', x.dataset.tab === 'world'));
    $$('.side .tab').forEach(t => t.classList.toggle('on', t.id === 'tab-world'));
    for (let k = 0; k < 120; k++) {
      V3D.renderWorldTab();
      const h = [...document.querySelectorAll('#worldInfo h4, #worldInfo h3')].find(x => /New level from a model/.test(x.textContent));
      if (h) { const sec = h.closest('.wsec') || h.parentElement; sec.scrollIntoView({ block: 'start', behavior: 'smooth' }); sec.classList.add('flash'); setTimeout(() => sec.classList.remove('flash'), 1600); return; }
      await new Promise(r => setTimeout(r, 250));
    }
  });
  $('#objFilter').addEventListener('click', () => { const fb = $('#objFilterBox'); fb.hidden = !fb.hidden; renderKindFilters(); });
  $('#objAdd').addEventListener('click', addObject);
  $$('#sideTabs button').forEach(b => b.addEventListener('click', () => {
    $$('#sideTabs button').forEach(x => x.classList.toggle('on', x === b));
    $$('.side .tab').forEach(t => t.classList.toggle('on', t.id === 'tab-' + b.dataset.tab));
    if (b.dataset.tab === 'lib' && window.V3D) V3D.renderLibrary();
    if (b.dataset.tab === 'world' && window.V3D) V3D.renderWorldTab();
    if (b.dataset.tab === 'lvset') renderLevelSettings();
  }));
  $('#npcAdd').addEventListener('click', () => {
    if (!LV.npc) return toast('The game never loads a random-traffic list for this level. Place traffic as objects instead: Objects tab, Add \u2192 Traffic.', true);
    LV.npc.push({ category: 'civilian', type: 'NPC_Sports_Car', count: 1 }); renderNpc(); lvSetDirty(true);
  });
  setupMap();
  await loadLevel();
}

function levelMp() { return $('#lvMode button.on').dataset.mp === '1'; }

async function loadLevel() {
  if (LV.dirty && !confirm('Discard unsaved changes to this level?')) return;
  const code = $('#lvSel').value;
  const d = await call('level_load', code, levelMp());
  setLevel(d, true);
}

/* What you drive: the spy car (default / G-6155 / type-2) and three stages - the start,
   after the 1st weapons van, after the 2nd (and later) - each the spy car or a vehicle */
function carTypes() {
  return ((LV.data.all_types || {}).AI || []).filter(t => !/^(Weapons_Van|Weapons_Boat)$/.test(t));
}
function fillStage(sel, val, withNoChange) {
  sel.innerHTML = '';
  if (withNoChange) sel.append(el('option', { value: '=' }, 'No change'));
  sel.append(el('option', { value: '' }, 'Spy car'));
  const g = el('optgroup', { label: 'Vehicles' });
  for (const t of carTypes()) g.append(el('option', { value: t }, t.replace(/_/g, ' ')));
  sel.append(g);
  sel.value = val;
  if (sel.selectedIndex < 0) sel.selectedIndex = 0;
}
async function refreshCar() {
  const s = $('#lvCar'); if (!s || !LV.data) return;
  const r = await call('player_car_get', LV.data.code);
  if (!r || r.error) return;
  s.innerHTML = '';
  s.append(el('option', { value: '0' }, `Game default (${r.default === 1 ? 'G-6155' : 'type-2'})`),
           el('option', { value: '1' }, 'G-6155 (original)'), el('option', { value: '2' }, 'Type-2 spy car'));
  s.value = String(r.car);
  const [s0, s1, s2] = r.stages.map(x => x || '');
  fillStage($('#lvStart'), s0, false);
  fillStage($('#lvVan1'), s1 === s0 ? '=' : s1, true);
  fillStage($('#lvVan2'), s2 === s1 ? '=' : s2, true);
}
async function applyCar() {
  const v0 = $('#lvStart').value;
  const v1 = $('#lvVan1').value === '=' ? v0 : $('#lvVan1').value;
  const v2 = $('#lvVan2').value === '=' ? v1 : $('#lvVan2').value;
  const stages = [v0 || null, v1 || null, v2 || null];
  const distinct = [...new Set(stages.filter(Boolean))];
  if (distinct.length > 2) { toast('At most two different vehicles per level (the spy car can always be used)', true); return refreshCar(); }
  if (distinct.length) toast(`Copying ${distinct.map(t => t.replace(/_/g, ' ')).join(' and ')} into ${LV.data.code}…`);
  const r = await call('player_car_set', LV.data.code, +$('#lvCar').value, stages);
  if (!r || r.error) return refreshCar();
  const nm = x => x ? x.replace(/_/g, ' ') : (r.effective === 1 ? 'G-6155' : 'type-2 spy car');
  const st = r.stages;
  toast(`${LV.data.code}: start in the ${nm(st[0])}` +
        (st[1] !== st[0] ? `, the ${nm(st[1])} after the 1st weapons van` : '') +
        (st[2] !== st[1] ? `, the ${nm(st[2])} after the 2nd` : ''));
  refreshCar();
  refreshState();
  if (window.V3D) V3D.levelChanged();
}
document.addEventListener('change', e => {
  if (!e.target || !LV.data) return;
  if (['lvCar', 'lvStart', 'lvVan1', 'lvVan2'].includes(e.target.id)) applyCar();
});
function setLevel(d, frame) {
  LV.data = d;
  refreshCar();
  LV.blocks = d.blocks.map(b => ({ kind: b.kind, index: b.index, pre: b.pre, fields: b.fields.map(f => [...f]) }));
  LV.npc = d.npc ? d.npc.map(r => ({ ...r })) : null;
  LV.pfx = d.pfx ? d.pfx.map(r => ({ ...r })) : null;
  LV.sel = -1; LV.multi = new Set(); LV.anchor = -1;
  lvSetDirty(false);
  LV.extras = { props: [], ai: [] }; LV.xsel = null; LV.xmulti = new Set(); LV.xanchor = null;
  renderKindFilters();
  loadExtras();
  const ak = $('#addKind'); ak.innerHTML = '';
  for (const k of Object.keys(NEW_TEMPLATES)) ak.append(el('option', { value: k }, k));
  renderObjList(); renderEditor(); renderNpc(); renderPfx();
  LV.settings = null;
  if ($('#tab-lvset').classList.contains('on')) renderLevelSettings();
  if (frame) frameAll();
  drawMap();
  if (window.V3D) V3D.levelChanged();
}

/* kinds shown / hidden: the toolbar chips and the Objects tab's Filter box share LV.hidden.
   Besides the object kinds there are the level's AI driving lines and its props. */
function kindCounts() {
  const korder = [...LV.data.kinds]; korder.splice(korder.indexOf('AI') + 1, 0, 'Traffic');
  const kinds = [...new Set(LV.blocks.map(dispKind))].sort((a, b) => korder.indexOf(a) - korder.indexOf(b));
  const out = kinds.map(k => [k, LV.blocks.filter(b => dispKind(b) === k).length]);
  if (LV.extras.ai.length) out.push(['AI lines', LV.extras.ai.length]);
  if (LV.extras.props.length) out.push(['Props', LV.extras.props.length]);
  return out;
}
function toggleKind(k, on) {
  if (on === undefined) on = LV.hidden.has(k);
  if (on) LV.hidden.delete(k); else LV.hidden.add(k);
  renderKindFilters(); drawMap(); renderObjList();
}
function renderKindFilters() {
  if (!LV.data) return;
  const kc = kindCounts();
  const kf = $('#kindFilters'); kf.innerHTML = '';
  for (const [k, n] of kc) {
    const lab = el('label', { class: LV.hidden.has(k) ? 'off' : '', title: `Show/hide ${k}` },
      el('i', { style: `background:${KIND_COLORS[k] || '#aaa'}` }), `${k} ${n}`);
    lab.addEventListener('click', () => toggleKind(k));
    kf.append(lab);
  }
  const fb = $('#objFilterBox'); if (!fb) return;
  fb.innerHTML = '';
  for (const [k, n] of kc) {
    const c = el('input', { type: 'checkbox' }); c.checked = !LV.hidden.has(k);
    c.onchange = () => toggleKind(k, c.checked);
    fb.append(el('label', { class: 'chk' }, c, el('i', { style: `background:${KIND_COLORS[k] || '#aaa'}` }), `${k} (${n})`));
  }
  fb.append(el('div', { class: 'row gap', style: 'margin-top:4px' },
    el('button', { onclick: () => { kc.forEach(([k]) => LV.hidden.delete(k)); renderKindFilters(); drawMap(); renderObjList(); } }, 'Show all'),
    el('button', { onclick: () => { kc.forEach(([k]) => LV.hidden.add(k)); renderKindFilters(); drawMap(); renderObjList(); } }, 'Hide all')));
  const n = kc.filter(([k]) => LV.hidden.has(k)).length;
  $('#objFilter').textContent = n ? `Filter (${n} hidden)` : 'Filter';
}
async function loadExtras() {
  if (!LV.data) return;
  const code = LV.data.code, mp = LV.data.mp;
  const r = await call('level_extras', code, mp);
  if (!r || r.error || !LV.data || LV.data.code !== code || LV.data.mp !== mp) return;
  LV.extras = r;
  if (LV.xsel && !extraOf(LV.xsel)) LV.xsel = null;
  if (LV.xsel) LV.xmulti = new Set([...LV.xmulti].filter(k => extraOf({ type: LV.xsel.type, key: k })));
  else LV.xmulti = new Set();
  renderKindFilters(); renderObjList(); drawMap();
  if (LV.sel < 0) { renderEditor(); updateSelInfo(); }
}
window.reloadExtras = loadExtras;
function extraOf(x) {
  if (!x) return null;
  return x.type === 'ai' ? LV.extras.ai.find(a => a.name === x.key) : LV.extras.props.find(p => p.moff === x.key);
}
function extraLabel(x, e) {
  return x.type === 'ai' ? `AI line ${e.name}` : `Prop ${LV.extras.props.indexOf(e) + 1} \u00b7 ${e.model}`;
}
function extrasListed(type) {
  // the AI lines / props as the list shows them (search and filter applied), keys in order
  const q = $('#objSearch').value.trim().toLowerCase();
  if (type === 'ai') return LV.hidden.has('AI lines') ? [] : LV.extras.ai.filter(a => !q || `ai lines ai line ${a.name} ${a.required ? 'needed by the game' : ''}`.toLowerCase().includes(q)).map(a => a.name);
  return LV.hidden.has('Props') ? [] : LV.extras.props.filter(p => !q || `props prop ${p.model} ${p.added ? 'added' : ''}`.toLowerCase().includes(q)).map(p => p.moff);
}
function selectExtra(x, center = true, mode = 'single') {
  LV.sel = -1; LV.multi = new Set(); LV.anchor = -1;
  const same = LV.xsel && LV.xsel.type === x.type;
  if (mode === 'toggle' && same) {
    if (LV.xmulti.has(x.key)) {
      LV.xmulti.delete(x.key);
      if (!LV.xmulti.size) { LV.xsel = null; LV.xanchor = null; renderObjList(); renderEditor(); updateSelInfo(); drawMap(); return; }
      if (LV.xsel.key === x.key) x = { type: x.type, key: [...LV.xmulti][LV.xmulti.size - 1] };
    } else LV.xmulti.add(x.key);
    LV.xanchor = x.key; center = false;
  } else if (mode === 'range' && same && LV.xanchor !== null) {
    const order = extrasListed(x.type);
    let a = order.indexOf(LV.xanchor), b = order.indexOf(x.key);
    if (a < 0) a = b;
    const [lo, hi] = a < b ? [a, b] : [b, a];
    LV.xmulti = new Set(order.slice(lo, hi + 1));
    center = false;
  } else {
    LV.xmulti = new Set([x.key]); LV.xanchor = x.key;
  }
  LV.xsel = x;
  const e = extraOf(x);
  if (e && center) { LV.view.cx = e.xyz[0]; LV.view.cy = e.xyz[1]; }
  renderObjList(); renderEditor(); updateSelInfo(); drawMap();
  if (e && window.V3D && V3D.isVisible() && center) {
    if (x.type === 'ai') V3D.selectAILine(e.name); else V3D.selectPropAt(e.moff);
  } else if (x.type === 'prop' && window.V3D && V3D.isVisible() && V3D.selectPropsAt) {
    V3D.selectPropsAt([...LV.xmulti]);          // the same props picked in the 3D view, to move together
  }
}
/* The 3D view picked props (or none): the Objects list follows. */
window.syncPropSel = moffs => {
  if (!LV.data) return;
  if (!moffs.length) {
    if (!LV.xsel || LV.xsel.type !== 'prop') return;
    LV.xsel = null; LV.xmulti = new Set(); LV.xanchor = null;
  } else {
    LV.sel = -1; LV.multi = new Set();
    LV.xmulti = new Set(moffs); LV.xsel = { type: 'prop', key: moffs[moffs.length - 1] }; LV.xanchor = LV.xsel.key;
  }
  renderObjList(); renderEditor(); updateSelInfo(); drawMap();
};
async function deleteExtras() {
  const type = LV.xsel.type, keys = [...LV.xmulti];
  if (type === 'ai') {
    const ai = window.V3D && V3D._V && V3D._V.ai && V3D._V.ai.A;
    if (ai && ai.dirty && !confirm('The AI lines editor (3D view) has unsaved changes; they are lost. Delete anyway?')) return;
    const needed = keys.filter(k => (extraOf({ type, key: k }) || {}).required);
    const others = keys.length - needed.length;
    let handover = false;
    if (needed.length) {
      // the game looks these up by name: deleting one hands its name to the nearest segment that stays
      const one = needed.length === 1;
      handover = confirm(`${one ? needed[0] + ' is' : needed.length + ' of them (' + needed.join(', ') + ') are'} needed by the game: its program looks ${one ? 'it' : 'them'} up by name (start positions, scripted enemies...).\n\n` +
        `OK = delete ${one ? 'it' : 'them'} too. ${one ? 'Its name is' : 'Each name is'} given to the nearest AI line that stays, so the level still loads (what the game put on the old line then uses that one).\n\n` +
        `Cancel = keep ${one ? 'it' : 'them'}` + (others ? ` and delete only the other ${others}.` : '.'));
      if (!handover && !others) return;
    }
    if (!handover && !confirm(`Delete ${others} AI line${others === 1 ? '' : 's'} and the links to them?`)) return;
    const r = await call('ai_delete', LV.data.code, keys, handover);
    if (!r || r.error) return;
    toast(`${r.deleted.length} AI line${r.deleted.length === 1 ? '' : 's'} deleted` +
      ((r.handed || []).length ? '; ' + r.handed.map(([n, t]) => `${t} is now ${n}`).join(', ') : '') +
      (r.skipped.length ? `, ${r.skipped.length} needed by the game kept (no other line to take ${r.skipped.length === 1 ? 'its name' : 'their names'})` : ''));
    LV.data.splines = r.segments.flatMap(sg => sg.lanes.map(l => l.points)).concat(r.bank || []);
    if (window.V3D && V3D._V && V3D._V.ai && V3D._V.ai.A.code === LV.data.code) V3D._V.ai.load(LV.data.code, true);
  } else {
    if (!confirm(`Delete ${keys.length} prop${keys.length === 1 ? '' : 's'}?`)) return;
    const r = await call('prop_delete_many', LV.data.code, LV.data.mp, keys);
    if (!r || r.error) return;
    toast(`${r.deleted} prop${r.deleted === 1 ? '' : 's'} deleted` + (r.skipped ? ` (${r.skipped} inside groups could not be: hide those in the 3D view)` : ''));
    if (window.V3D && V3D.isVisible()) V3D.levelChanged();
  }
  LV.xsel = null; LV.xmulti = new Set(); LV.xanchor = null;
  refreshState(); await loadExtras(); renderEditor(); updateSelInfo(); drawMap();
}
window.selectExtra = selectExtra;
function renderExtraEditor(box) {
  const x = LV.xsel, e = extraOf(x);
  if (!e) return;
  if (LV.xmulti.size > 1) {
    const what = x.type === 'ai' ? 'AI lines' : 'props';
    const needed = x.type === 'ai' ? [...LV.xmulti].filter(k => (extraOf({ type: 'ai', key: k }) || {}).required).length : 0;
    box.append(el('div', { class: 'multibar' }, el('b', {}, `${LV.xmulti.size} ${what} selected`),
      el('button', { class: 'danger', onclick: deleteExtras }, 'Delete all (Del)'),
      el('span', { class: 'dim small' }, x.type === 'ai'
        ? (needed ? `${needed} of them the game needs: Delete asks whether to give their names to the nearest lines that stay.` : 'Their links go with them.')
        : 'Ctrl+click adds or removes one, Shift+click selects everything listed between. In the 3D view they are picked too: G move / R rotate / Shift+S scale them together.')));
  }
  const go3d = async () => {
    if (!V3D.isVisible()) { $$('#lvView button').forEach(b => b.classList.toggle('on', b.dataset.v === '3d')); await V3D.show(true); }
    if (x.type === 'ai') V3D.selectAILine(e.name); else if (LV.xmulti.size > 1) V3D.selectPropsAt([...LV.xmulti]); else V3D.selectPropAt(e.moff);
  };
  if (x.type === 'ai') {
    box.append(el('h3', {}, 'AI line', el('span', { class: 'dim' }, '  ' + e.name)));
    const TY = { 1: 'Road', 2: 'Road (2)', 3: 'Road (3)', 4: 'Water', 5: 'Water (2)', 6: 'Water (3)', 7: 'Traffic jam' };
    box.append(el('p', { class: 'small' }, `${TY[e.type] || 'Kind ' + e.type} \u00b7 middle at ${e.xyz.map(v => v.toFixed(0)).join(', ')}`));
    if (e.required) box.append(el('p', { class: 'hint' }, 'The game looks this segment up by name. Deleting it in the AI lines editor hands its name to another segment you pick.'));
    box.append(el('button', { class: 'primary', onclick: go3d }, 'Edit in the 3D view'),
      el('p', { class: 'hint' }, 'AI lines are edited in the 3D view (Click picks: AI lines): drag handles, Shift+click to carry a line on, draw new roads, delete segments.'));
  } else {
    box.append(el('h3', {}, 'Prop', el('span', { class: 'dim' }, '  ' + e.model)));
    box.append(el('p', { class: 'small' }, `At ${e.xyz.map(v => v.toFixed(1)).join(', ')}` + (e.added ? ' \u00b7 added or moved here' : ' \u00b7 placed by the level')));
    box.append(el('button', { class: 'primary', onclick: go3d }, 'Select in the 3D view'),
      el('p', { class: 'hint' }, 'Props are moved, duplicated and deleted in the 3D view (Click picks: Props).'));
  }
}

/* ---------------------------------------------------------------- Level tab: music, sky,
   sun and weapons (levelmods.py; saved at once, Revert level puts them back) */
async function renderLevelSettings(force = false) {
  const box = $('#lvSettings');
  if (!LV.data) return;
  const code = LV.data.code;
  if (!LV.settings || force || LV.settings._code !== code) {
    box.innerHTML = '<p class="dim">Loading…</p>';
    const r = await call('level_settings', code);
    if (!r || r.error) { box.innerHTML = ''; box.append(el('p', { class: 'dim' }, (r && r.error) || 'Could not read the level settings')); return; }
    r._code = code; LV.settings = r;
  }
  const S = LV.settings;
  box.innerHTML = '';
  const apply = async (fn, ...args) => {
    const r = await call(fn, code, ...args);
    if (!r || r.error) return;
    r.settings._code = code; LV.settings = r.settings;
    refreshState(); renderLevelSettings();
    return r;
  };
  const sec = (t, ...kids) => el('div', { class: 'wsec' }, el('h4', {}, t), ...kids);
  const story = LV.data.mp ? ' (story and 2-player)' : '';

  if (S.mission) {
    // the 15th mission: its menu card and briefing
    const T = S.texts, inputs = {};
    const field = (key, label) => {
      const i = el('input', { value: T[key] || '', maxlength: T.rooms[key], style: 'width:100%;text-transform:uppercase' });
      inputs[key] = i;
      return el('label', { class: 'small', style: 'display:block;margin:3px 0' }, label, i);
    };
    const code = LV.data.code, many = (S.customs || []).length;
    const title = el('input', { value: T.title || '', maxlength: 40, style: 'width:100%' });
    const move = async d => { const r = await call('custom_level_move', code, d); if (r && !r.error) { await refreshState(); rebuildLevelSelect(code); toast('Order changed (the first one shows when the mission menu opens)'); } };
    box.append(sec(`Custom level ${code} · card ${T.number}${many > 1 ? ` (${T.index + 1} of ${many})` : ''}`,
      el('p', { class: 'hint' }, 'Mission card 15 in the game’s mission menu (press Up on mission 1). ' + (many > 1 ? 'Your custom levels share it: L1 / R1 (or Left / Right) on the card flips between them, and the card number shows which one (15, 16...). ' : 'Add more custom levels with New level…: L1 / R1 on card 15 then flips between them. ') + 'It is the game’s unused test-level slot, built on the Key West 1 level: Revert level gives back the blank mission (a start, an objective gate and the end gate) on a copy of Key West 1; give it your own road with New level…'),
      el('label', { class: 'small', style: 'display:block;margin:3px 0' }, 'Name in this list', title),
      field('name', 'Mission name (pause and results screens)'),
      el('div', { class: 'row gap' }, field('name1', 'Card title, line 1'), field('name2', 'line 2')),
      field('brief1', 'Briefing'), field('brief2', ''), field('brief3', ''), field('brief4', ''), field('brief5', ''),
      el('div', { class: 'row gap', style: 'margin-top:6px' },
        el('button', { class: 'primary', onclick: async () => {
          const texts = { title: title.value }; for (const k in inputs) texts[k] = inputs[k].value;
          const r = await call('custom_level_set', code, texts);
          if (r && !r.error) { uiSound('FE_Confirm3'); await refreshState(); rebuildLevelSelect(code); toast('Texts saved (they go into the next built disc)'); }
        } }, 'Save texts'),
        many > 1 ? el('button', { disabled: T.index === 0, onclick: () => move(-1), title: 'Earlier on card 15' }, '\u2191 Earlier') : null,
        many > 1 ? el('button', { disabled: T.index === many - 1, onclick: () => move(1), title: 'Later on card 15' }, '\u2193 Later') : null,
        el('button', { class: 'danger', onclick: async () => {
          if (!confirm(`Delete the custom level ${code} (${T.title || T.name})?\n\nIt goes off the level list and the disc. Its files are moved to "Deleted levels" in the workspace folder, not thrown away.`)) return;
          lvSetDirty(false);
          const r = await call('custom_level_delete', code);
          if (r && !r.error) { uiSound('FE_Denied'); applyState(r); rebuildLevelSelect((r.custom_levels || [])[0] || 'KW1'); toast(`${code} deleted` + (r.kept ? ' (files kept in "Deleted levels")' : '')); }
        } }, 'Delete this level')),
      el('p', { class: 'hint' }, 'Objectives: a Waypoint (gate) with Objective 0 to 9 completes that objective - 0 is the primary one, needed to pass the mission; Objective -1 is the end of the mission. A gate must reach from below the road surface (its LeftXYZ / RightXYZ a little under the road, Height about 8), or the car passes over it.')));
    box.append(el('p', { class: 'hint' }, 'Music, sky and weapons: custom levels use Key West 1’s (they are built by that level’s program); change them on Key West 1’s Level tab.' + (many > 1 ? ' Objectives, draw distance and the player car are shared by all custom levels (they are one mission slot in the game).' : '')));
  }

  if (!S.mission) {
  // music
  const ms = el('select', {});
  S.music_list.forEach((n, i) => ms.append(el('option', { value: i }, n.replace(/^spyhunter - /, '') + (i === S.music_default ? ' (game default)' : ''))));
  ms.value = S.music ?? S.music_default;
  ms.onchange = async () => { await apply('level_music_set', +ms.value === S.music_default ? null : +ms.value); toast('Music set'); };
  box.append(sec('Music', el('div', { class: 'row gap' }, ms),
    el('p', { class: 'hint' }, 'The track that loops through the level. The two "Eye Spy" stingers are only 8 and 16 seconds long. To use your own song, replace one of these tracks on the Audio page.')));

  // sky
  const ss = el('select', {});
  ss.append(el('option', { value: '' }, 'No sky'));
  for (const [k, label] of S.skies) ss.append(el('option', { value: k }, label + (k === S.sky_default ? ' (game default)' : '')));
  ss.value = S.sky;
  ss.onchange = async () => {
    toast('Copying the sky…');
    await apply('level_sky_set', ss.value === S.sky_default ? null : ss.value);
    toast(ss.value ? 'Sky changed' : 'Sky removed');
    if (window.V3D && V3D.isVisible()) V3D.skyChanged();      // the camera stays where it is
  };
  box.append(sec('Sky', el('div', { class: 'row gap' }, ss),
    el('p', { class: 'hint' }, `Another level's sky dome, copied into this level${story ? ' (story and 2-player archives)' : ''}. Its textures can then be replaced on the Textures page like any other.`)));
  }

  // sun
  const toHex = c => '#' + c.map(v => Math.round(Math.max(0, Math.min(1, v)) * 255).toString(16).padStart(2, '0')).join('');
  const fromHex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255);
  const split = c => { const m = Math.max(...c, 1e-6); return [c.map(v => v / m), m]; };
  const sun = S.sun;
  const [dcol, dstr] = split(sun.diffuse), [acol, astr] = split(sun.ambient);
  const dIn = el('input', { type: 'color', value: toHex(dcol) });
  const dS = el('input', { type: 'range', min: 0, max: 2, step: 0.05, value: dstr.toFixed(2) });
  const aIn = el('input', { type: 'color', value: toHex(acol) });
  const aS = el('input', { type: 'range', min: 0, max: 2, step: 0.05, value: astr.toFixed(2) });
  const d = sun.direction;
  const head0 = Math.round(((Math.atan2(-d[0], -d[1]) * 180 / Math.PI) + 360) % 360);
  const elev0 = Math.round(Math.asin(Math.max(-1, Math.min(1, -d[2]))) * 180 / Math.PI);
  const hS = el('input', { type: 'range', min: 0, max: 359, step: 1, value: head0 });
  const eS = el('input', { type: 'range', min: 5, max: 90, step: 1, value: Math.max(5, elev0) });
  const lab = (t, inp, out) => el('label', { class: 'small row gap' }, el('span', { style: 'width:110px' }, t), inp, out || '');
  const vD = el('span', { class: 'small dim' }, dstr.toFixed(2)), vA = el('span', { class: 'small dim' }, astr.toFixed(2));
  const vH = el('span', { class: 'small dim' }, head0 + '\u00b0'), vE = el('span', { class: 'small dim' }, Math.max(5, elev0) + '\u00b0');
  dS.oninput = () => { vD.textContent = (+dS.value).toFixed(2); };
  aS.oninput = () => { vA.textContent = (+aS.value).toFixed(2); };
  hS.oninput = () => { vH.textContent = hS.value + '\u00b0'; };
  eS.oninput = () => { vE.textContent = eS.value + '\u00b0'; };
  const saveSun = async () => {
    const h = +hS.value * Math.PI / 180, e = +eS.value * Math.PI / 180;
    const dir = [-Math.sin(h) * Math.cos(e), -Math.cos(h) * Math.cos(e), -Math.sin(e)];
    const diff = fromHex(dIn.value).map(v => v * +dS.value);
    const ratio = Math.max(...sun.diffuse, 1e-6);
    const spec = sun.specular.map(v => v * (+dS.value / ratio));
    await apply('level_sun_set', { direction: dir, diffuse: diff, specular: spec, ambient: fromHex(aIn.value).map(v => v * +aS.value) });
    if (window.V3D && V3D.isVisible()) V3D.levelChanged();     // models lit by the new sun
    toast('Sun light saved');
  };
  [dIn, dS, aIn, aS, hS, eS].forEach(i => { i.onchange = saveSun; });
  const sunMod = JSON.stringify(sun) !== JSON.stringify(S.sun_default);
  box.append(sec('Sun light',
    lab('Sun colour', dIn), lab('Sun strength', dS, vD), lab('Shade colour', aIn), lab('Shade strength', aS, vA),
    lab('Sun from (compass)', hS, vH), lab('Sun height', eS, vE),
    el('div', { class: 'row gap' }, el('button', { disabled: !sunMod, onclick: async () => { await apply('level_sun_set', null); if (window.V3D && V3D.isVisible()) V3D.levelChanged(); toast('Sun back to the game\u2019s'); } }, 'Game default')),
    el('p', { class: 'hint' }, 'Lights the cars, props and targets. The road and buildings have their lighting baked into their vertex colours, so the sun does not change them. Shade = the light on the sides facing away from the sun. Strength above 1 may wash colours out.')));

  // draw distance and sky turn (leveldraw.py)
  {
    const D = { ...(S.draw || { dist: 1, sky_rot: 0 }) };
    const save = async () => {
      const r = await call('level_draw_set', code, D.dist, D.sky_rot);
      if (r && !r.error) { S.draw = r.draw; refreshState(); }
    };
    const dS = el('input', { type: 'range', min: 1, max: 5, step: 0.25, value: D.dist, style: 'flex:1' });
    const dV = el('span', { class: 'small', style: 'width:42px' }, `${D.dist}x`);
    dS.oninput = () => { D.dist = +dS.value; dV.textContent = `${D.dist}x`; };
    dS.onchange = save;
    const rS = el('input', { type: 'range', min: 0, max: 359, step: 1, value: D.sky_rot, style: 'flex:1' });
    const rV = el('span', { class: 'small', style: 'width:42px' }, `${D.sky_rot}°`);
    rS.oninput = () => { D.sky_rot = +rS.value; rV.textContent = `${D.sky_rot}°`; if (window.V3D) V3D.setSkyRot(D.sky_rot); };
    rS.onchange = save;
    box.append(sec('View',
      el('div', { class: 'row gap' }, el('span', { class: 'small', style: 'width:110px' }, 'Draw distance'), dS, dV),
      el('div', { class: 'row gap' }, el('span', { class: 'small', style: 'width:110px' }, 'Sky turn'), rS, rV),
      el('div', { class: 'row gap' }, el('button', { disabled: D.dist === 1 && !D.sky_rot, onclick: async () => {
        D.dist = 1; D.sky_rot = 0; dS.value = 1; rS.value = 0; dV.textContent = '1x'; rV.textContent = '0°';
        if (window.V3D) V3D.setSkyRot(0); await save(); } }, 'Game default')),
      el('p', { class: 'hint' }, 'Draw distance: how far the level, its fog and the camera’s far clip reach (like the debug mod’s far view, which doubles it again). Far views draw more and can slow the game down; 2-player keeps the game’s. Sky turn: the sky dome turned about the up axis (the 3D view shows it). Both go into the disc when you build it.')));
  }
  // time limit and the weapons selected at the start (levelstart.py)
  {
    const T = { time: S.time, start: [...(S.start || [0, 0])] };
    const mm = el('input', { type: 'number', min: 0, max: 99, value: Math.floor(T.time / 60), style: 'width:56px' });
    const ss = el('input', { type: 'number', min: 0, max: 59, value: T.time % 60, style: 'width:56px' });
    const saveStart = async () => {
      const r = await call('level_start_set', code, T.time, T.start);
      if (r && !r.error) { Object.assign(S, r); refreshState(); toast('Saved (it goes into the game when you build the disc)'); }
    };
    const setTime = () => {
      T.time = Math.max(S.time_range[0], Math.min(S.time_range[1], (+mm.value || 0) * 60 + (+ss.value || 0)));
      mm.value = Math.floor(T.time / 60); ss.value = T.time % 60; saveStart();
    };
    mm.onchange = setTime; ss.onchange = setTime;
    const fmt = t => `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`;
    const pick = (opts, i) => {
      const sel = el('select', {});
      for (const [v, n] of opts) sel.append(el('option', { value: v }, n));
      sel.value = opts.some(o => o[0] === T.start[i]) ? T.start[i] : 0;
      sel.onchange = () => { T.start[i] = +sel.value; saveStart(); };
      return sel;
    };
    box.append(sec('Time limit and starting weapons',
      el('div', { class: 'row gap' }, el('span', { class: 'small', style: 'width:110px' }, 'Time limit'), mm, el('span', {}, ':'), ss,
        el('span', { class: 'small dim' }, `game: ${fmt(S.time_default)}`),
        el('button', { disabled: T.time === S.time_default, onclick: () => { T.time = S.time_default; mm.value = Math.floor(T.time / 60); ss.value = T.time % 60; saveStart(); } }, 'Game default')),
      el('div', { class: 'row gap', style: 'margin-top:6px' }, el('span', { class: 'small', style: 'width:110px' }, 'Start with'),
        pick(S.start_offensive, 0), pick(S.start_defensive, 1)),
      el('p', { class: 'hint' }, 'The mission clock counts down from the time limit (the load screen and the mission card show it too); at 0:00 the mission fails. Under a minute, the one-minute warning plays at the start. ' +
        'Start with: the weapons selected when the level starts (only weapons this level has; change them in Weapons below). After the bike, a respawn or a weapons van, the game goes back to the oil slick as usual.' +
        (S.mission ? ' Every custom level shares these.' : ''))));
  }
  box.append(purgeSection(sec));
  const upBox = el('div', {});
  box.append(upBox);
  renderUpgrade(upBox, code, sec);
  const objBox = el('div', {});
  box.append(objBox);
  renderObjectives(objBox, code);
  if (S.mission) { box.append(el('p', { class: 'hint' }, 'The sun is saved straight away.')); return; }
  // weapons
  const W = { ...S.weapons }, A = { ...S.ammo };
  const tbl = el('div', { class: 'wgrid' });
  for (const [key, label, opts] of S.slots) {
    const sel = el('select', {});
    if (key !== 'gun') sel.append(el('option', { value: -1 }, 'None'));
    for (const [id, n] of opts) sel.append(el('option', { value: id }, n));
    sel.value = W[key];
    sel.onchange = () => { W[key] = +sel.value; };
    let am = '';
    if (key in S.ammo_default) {
      // the game's amount is also the most the HUD's ammo dial can show (more crashes the game)
      const top = () => key === 'missile' ? (S.ammo_default.missile / (S.weapons.missile === 9 ? 4 : 1)) * (W.missile === 9 ? 4 : 1) : S.ammo_default[key];
      am = el('input', { type: 'number', min: 1, max: top(), step: 1, placeholder: String(top()), value: A[key] ?? '', style: 'width:72px', title: `Ammo, 1 to ${top()} (empty = the game\u2019s amount; the HUD dial cannot show more). The vans refill to this.` });
      am.onchange = () => { A[key] = am.value === '' ? null : Math.max(1, Math.min(top(), +am.value)); am.value = A[key] ?? ''; };
      if (key === 'missile') sel.addEventListener('change', () => { am.max = top(); am.placeholder = String(top()); if (A.missile) { A.missile = Math.min(A.missile, top()); am.value = A.missile; } });
    }
    const dflt = S.weapons_default[key];
    tbl.append(el('span', { class: 'small' }, label), sel, am, el('span', { class: 'small dim' }, dflt < 0 ? 'game: none' : 'game: ' + (opts.find(o => o[0] === dflt) || [0, dflt])[1]));
  }
  box.append(sec('Weapons',
    el('p', { class: 'small dim' }, 'What the player has in this level (from the start; the weapons vans refill the ammo).'),
    tbl,
    el('div', { class: 'row gap', style: 'margin-top:6px' },
      el('button', { class: 'primary', onclick: async () => {
        const r = await apply('level_weapons_set', W, A);
        // the effect counts may have changed: the Effects tab must not write its old ones back
        const fresh = await call('level_load', code, LV.data.mp);
        if (fresh && !fresh.error && LV.data.code === code) { LV.pfx = fresh.pfx ? fresh.pfx.map(x => ({ ...x })) : null; LV.data.pfx = fresh.pfx; renderPfx(); }
        if (r) toast('Weapons saved' + (r.added && r.added.length ? ` (effects copied in: ${[...new Set(r.added.map(a => a[0].replace(/\.vk$/i, '')))].join(', ')})` : ''));
      } }, 'Save weapons'),
      el('button', { disabled: !S.weapons_own, onclick: async () => { await apply('level_weapons_set', null, null); toast('Weapons back to the game\u2019s'); } }, 'Game default')),
    el('p', { class: 'hint' }, 'Ammo can be lowered, not raised: the HUD’s ammo dial is sized for the game’s amount. Keep the machine gun and at least one of oil, smoke and flame: the weapon switch needs one of each. A weapon the level never had brings its effects along (their counts on the Effects tab, their models copied from a level that has them).')));
  box.append(el('p', { class: 'hint' }, 'Each change here is saved straight away. Revert level puts all of it back.'));
}

/* The upgrade shown when the mission is completed (upgrade.py): caption and picture. */
/* Purge: models, animations and textures Satcom copied into the level that nothing uses
   any more (deleted enemies, targets and props), taken out so the memory goes down again */
function purgeSection(sec) {
  const code = LV.data.code, mp = LV.data.mp;
  const out = el('div', {});
  const find = async () => {
    if (LV.dirty) { toast('Save the level first: Purge looks at the saved level', true); return; }
    const r = await call('level_purge', code, mp, false);
    if (!r || r.error) return;
    out.innerHTML = '';
    if (!r.models.length && !r.textures.length) { out.append(el('p', { class: 'small dim' }, 'Nothing unused: everything Satcom copied into this level is still in use.')); return; }
    const list = (t, xs) => xs.length ? el('p', { class: 'small' }, el('b', {}, t + ': '), xs.join(', ')) : null;
    out.append(list(`${r.models.length} model${r.models.length === 1 ? '' : 's'} and animation${r.models.length === 1 ? '' : 's'} (${r.model_kb} KB)`, r.models),
      list(`${r.textures.length} texture${r.textures.length === 1 ? '' : 's'} (${r.texture_kb} KB)`, r.textures),
      el('button', { class: 'danger', onclick: async () => {
        if (!confirm(`Take ${r.models.length + r.textures.length} unused things (${r.model_kb + r.texture_kb} KB) out of ${code}${mp ? ' (2-player)' : ''}?\n\nRevert level gives back the game's files; placing those enemies or props again copies them in again.`)) return;
        const x = await call('level_purge', code, mp, true);
        if (!x || x.error) return;
        out.innerHTML = '';
        out.append(el('p', { class: 'small' }, `Purged: ${x.models.length + x.textures.length} things, ${x.model_kb + x.texture_kb} KB.`));
        uiSound('FE_Confirm3'); refreshState();
        if (window.V3D && V3D.isVisible()) V3D.levelChanged();
        toast(`Purged ${x.model_kb + x.texture_kb} KB from ${code}`);
      } }, 'Purge them'));
  };
  return sec('Unused models and textures' + (mp ? ' (2-player)' : ''),
    el('p', { class: 'hint' }, 'Enemies, targets and props from other levels are copied in when you place them (models, animations, textures), and stay when you delete them, so the memory badge keeps the higher number. Find unused lists what this level' + (mp ? '’s 2-player version' : '') + ' no longer needs; Purge takes it out. The game’s own models and textures are never taken out.'),
    el('button', { onclick: find }, 'Find unused…'), out);
}
async function renderUpgrade(box, code, sec) {
  const r = await call('upgrade_get', code);
  if (!r || r.error || !r.available || !LV.data || LV.data.code !== code) return;
  box.innerHTML = '';
  const apply = async (fn, ...a) => { const x = await call(fn, code, ...a); if (x && !x.error && !x.cancelled) { refreshState(); renderUpgrade(box, code, sec); return x; } };
  const inp = el('input', { value: r.text, placeholder: r.text_default, maxlength: r.max, style: 'flex:1', title: 'Empty = the game’s caption' });
  inp.onchange = async () => { if (await apply('upgrade_set', inp.value)) toast('Upgrade caption saved (it goes into the game when you build the disc)'); };
  const img = r.picture ? el('img', { src: r.picture, style: 'width:64px;height:64px;image-rendering:pixelated;border-radius:4px;background:#0b1a33' }) : el('span', { class: 'dim small' }, 'no picture');
  box.append(sec('Upgrade screen',
    el('div', { class: 'row gap' }, el('span', { class: 'small', style: 'width:110px' }, 'Caption'), inp),
    el('div', { class: 'row gap', style: 'margin-top:6px;align-items:center' }, el('span', { class: 'small', style: 'width:110px' }, 'Picture'), img,
      el('button', { onclick: async () => { if (await apply('upgrade_pic')) toast('Upgrade picture saved'); } }, 'Choose picture…'),
      el('button', { disabled: !r.custom_picture, onclick: async () => { if (await apply('upgrade_pic_reset')) toast('The game’s picture'); } }, 'Game’s picture')),
    el('p', { class: 'hint' }, 'Shown under “UPGRADE :” when the mission is completed (the same text in every language). It is only a picture and a caption: what the next mission gives comes from that level’s Weapons. The picture is made 64 × 64 like the game’s.' +
      (r.shared ? ` The caption is shared by every custom level (up to ${r.max} letters); each custom level has its own picture.` : ' All captions together have to fit the game’s text space (about 240 letters).'))));
}

/* Objectives per level (objectives.py): every objective of the game with a tick, its number
   (1 = the primary one) and, for objectives from other levels, the Objective value its
   objects use and how many it takes. */
async function renderObjectives(box, code) {
  const r = await call('objectives_get', code);
  if (!r || r.error || !LV.data || LV.data.code !== code) return;
  const rows = r.rows.map(x => ({ ...x }));
  box.innerHTML = '';
  const grid = el('div', { class: 'objgrid' });
  const draw = () => {
    grid.innerHTML = '';
    grid.append(el('span', { class: 'small dim' }, 'On'), el('span', { class: 'small dim' }, '#'), el('span', { class: 'small dim' }, 'Objective'),
      el('span', { class: 'small dim', title: 'The Objective value the objects (Target, AI, SatCom, Waypoint) carry in the Objects list' }, 'Objects use'),
      el('span', { class: 'small dim', title: 'How many it takes (count) or how many hits fail it (avoid)' }, 'Count'));
    const on = rows.filter(x => x.enabled).sort((a, b) => a.order - b.order);
    for (const x of rows) {
      const cb = el('input', { type: 'checkbox' });
      cb.checked = x.enabled;
      cb.onchange = () => {
        x.enabled = cb.checked;
        if (x.enabled) x.order = Math.max(0, ...rows.filter(y => y.enabled && y !== x).map(y => y.order)) + 1;
        else x.order = -1;
        draw();
      };
      const num = el('input', { type: 'number', min: 1, max: r.max, value: x.enabled ? x.order : '', disabled: !x.enabled, style: 'width:44px',
        title: '1 = the primary objective (needed to pass the mission); the others are secondary' });
      num.onchange = () => { x.order = +num.value || 99; };
      let name = el('span', { class: 'small' + (x.enabled ? '' : ' dim'), title: x.note || '' }, x.text,
        x.own ? el('span', { class: 'badge', style: 'margin-left:6px' }, 'own') : null,
        !x.generic ? el('span', { class: 'badge', style: 'margin-left:6px', title: 'Runs on this level’s own script' }, 'script') : null);
      if (x.custom_text || x.enabled) {
        const t = el('input', { value: x.my_text || (x.custom_text ? x.text : ''), placeholder: x.custom_text ? x.text : (x.own ? 'new name (empty = the game’s name)' : 'own text (optional)'), maxlength: 60,
          style: 'width:100%', title: 'The text on the briefing and pause screens (English only; empty = the game’s text in every language)' });
        t.onchange = () => { x.my_text = t.value.trim().toUpperCase(); };
        name = el('div', {}, name, x.enabled ? t : null);
      }
      let ids = el('span', { class: 'small dim' }, x.ids ? (x.ids[0] === x.ids[1] ? `${x.ids[0]}` : `${x.ids[0]}-${x.ids[1]}`) : 'script');
      if (!x.own && x.edit && x.enabled) {
        const lo = x.my_id ?? x.ids[0];
        const inp = el('input', { type: 'number', min: x.edit === 'emp' ? 240 : 0, max: x.edit === 'emp' ? 244 : 65000, value: lo, style: 'width:64px',
          title: x.ids[1] > x.ids[0] ? `A range of ${x.ids[1] - x.ids[0] + 1} values starting here` : 'The Objective value' });
        inp.onchange = () => { x.my_id = +inp.value; };
        ids = el('span', {}, inp, x.ids[1] > x.ids[0] ? el('span', { class: 'small dim' }, ` to +${x.ids[1] - x.ids[0]}`) : null);
      }
      let need = el('span', { class: 'small dim' }, x.generic ? String(x.need) : '');
      if (!x.own && x.generic && x.kind !== 'reach' && x.enabled) {
        const inp = el('input', { type: 'number', min: 1, max: 99, value: x.my_need ?? x.need, style: 'width:52px' });
        inp.onchange = () => { x.my_need = +inp.value; };
        need = inp;
      }
      grid.append(cb, num, name, ids, need);
    }
    if (!on.length) grid.append(el('span', {}), el('span', {}), el('span', { class: 'small dim' }, 'Nothing ticked: tick at least one'), el('span', {}), el('span', {}));
  };
  draw();
  const save = async rowsOut => {
    try {
      const res = await call('objectives_set', code, rowsOut);
      if (res && !res.error) { refreshState(); renderObjectives(box, code); toast(res.customized ? 'Objectives saved (they go on the disc when you build it)' : 'The game’s objectives'); }
    } catch (e) { /* toast shown */ }
  };
  box.append(el('div', { class: 'wsec' }, el('h4', {}, 'Objectives' + (r.customized ? ' (changed)' : '')),
    el('p', { class: 'small dim' }, 'Tick the objectives this level has and number them: 1 is the primary objective (needed to pass), the rest are secondary. Up to ' + r.max + '.'),
    grid,
    r.warnings.length ? el('div', {}, ...r.warnings.map(w => el('p', { class: 'small', style: 'color:#e5a03a' }, '⚠ ' + w))) : null,
    el('div', { class: 'row gap', style: 'margin-top:6px' },
      el('button', { class: 'primary', onclick: () => save(rows.filter(x => x.enabled).map(x => ({ key: x.key, order: x.order, id: x.my_id ?? null, need: x.my_need ?? null, text: x.my_text || null }))) }, 'Save objectives'),
      el('button', { disabled: !r.customized, onclick: () => save(null) }, 'Game’s objectives')),
    el('p', { class: 'hint' }, 'Objectives from other levels count the objects of this level that carry their Objective value (set it in the Objects list: Target, AI, SatCom or Waypoint). ' + r.kill_ids + '; Waypoints and SatComs can use any value. Tracker and EMP objectives need that weapon (Weapons below). Objectives marked script run on their own level’s program and only work there; switched-off ones of this level stop counting, but their level script (timers, doors) still runs.'),
    el('p', { class: 'hint' }, 'The game’s save keeps each level’s ticks by number, so an old save shows its old ticks against the new list and the agent points (which open levels) change with the number of objectives: test with a new profile.')));
}

function blockColor(b) {
  if (b.kind === 'AI' && /^NPC_/.test(getField(b, 'Type') || '')) return NPC_COLOR;
  return KIND_COLORS[b.kind] || '#aaa';
}
function getField(b, k) { const f = b.fields.find(f => f[0] === k); return f ? f[1] : null; }
function setField(b, k, v) { const f = b.fields.find(f => f[0] === k); if (f) f[1] = v; else b.fields.splice(Math.max(0, b.fields.findIndex(f => f[0] === 'Enabled')), 0, [k, v]); b.fields = gameOrder(b.kind, b.fields); }
function parseXYZ(s) {
  if (!s) return null;
  const v = s.trim().split(/\s+/).map(Number);
  return v.length >= 2 && v.every(isFinite) ? v : null;
}
function voiceName(t) {
  const n = ((LV.data && LV.data.voice_names) || [])[+t];
  return n ? `${t}: ${n}` : `voice ${t}`;
}
function fmt6(v) { return (Math.round(v * 1e6) / 1e6).toFixed(6); }
function blockLabel(b) {
  const t = getField(b, 'Type');
  if (b.kind === 'Voice' && t != null) return voiceName(t);
  if (b.kind === 'Reverb' && t != null) return `${REVERB_PRESETS[+t] || 'preset ' + t} ${getField(b, 'Depth') != null ? '\u00b7 depth ' + (+getField(b, 'Depth')).toFixed(2) : ''}`;
  return t ? t : (b.kind === 'Waypoint' ? `objective ${getField(b, 'Objective') ?? ''}` : '');
}

function renderObjList() {
  const q = $('#objSearch').value.trim().toLowerCase();
  const list = $('#objList'); list.innerHTML = '';
  const frag = document.createDocumentFragment();
  LV.blocks.forEach((b, i) => {
    if (LV.hidden.has(dispKind(b))) return;
    const t = blockLabel(b);
    if (q && !(`${dispKind(b)} ${b.kind} ${t}`.toLowerCase().includes(q))) return;
    frag.append(el('div', { class: 'it' + (LV.multi.has(i) ? ' sel' : '') + (i === LV.sel ? ' primary' : ''), 'data-i': i,
      onclick: e => select(i, true, e.shiftKey ? 'range' : (e.ctrlKey || e.metaKey) ? 'toggle' : 'single') },
      el('i', { style: `background:${blockColor(b)}` }), el('span', { class: 'k' }, isTraffic(b) ? `Traffic ${b.index}` : `${b.kind} ${b.index}`), el('span', { class: 't' }, t)));
  });
  // the level's AI driving lines and props after the objects
  const xs = LV.xsel;
  if (!LV.hidden.has('AI lines')) for (const a of LV.extras.ai) {
    const t = a.required ? 'needed by the game' : '';
    if (q && !(`ai lines ai line ${a.name} ${t}`.toLowerCase().includes(q))) continue;
    const on = xs && xs.type === 'ai' && LV.xmulti.has(a.name);
    frag.append(el('div', { class: 'it' + (on ? ' sel' : '') + (xs && xs.type === 'ai' && xs.key === a.name ? ' primary' : ''), onclick: ev => selectExtra({ type: 'ai', key: a.name }, true, ev.shiftKey ? 'range' : (ev.ctrlKey || ev.metaKey) ? 'toggle' : 'single') },
      el('i', { style: `background:${KIND_COLORS['AI lines']}` }), el('span', { class: 'k' }, `AI line ${a.name.replace('ShTrackNode', '')}`), el('span', { class: 't' }, a.name + (a.required ? ' \u00b7 needed' : ''))));
  }
  if (!LV.hidden.has('Props')) LV.extras.props.forEach((pr, i) => {
    if (q && !(`props prop ${pr.model} ${pr.added ? 'added' : ''}`.toLowerCase().includes(q))) return;
    const on = xs && xs.type === 'prop' && LV.xmulti.has(pr.moff);
    frag.append(el('div', { class: 'it' + (on ? ' sel' : '') + (xs && xs.type === 'prop' && xs.key === pr.moff ? ' primary' : ''), onclick: ev => selectExtra({ type: 'prop', key: pr.moff }, true, ev.shiftKey ? 'range' : (ev.ctrlKey || ev.metaKey) ? 'toggle' : 'single') },
      el('i', { style: `background:${KIND_COLORS.Props}` }), el('span', { class: 'k' }, `Prop ${i + 1}`), el('span', { class: 't' }, pr.model.replace(/\.vk$/i, '') + (pr.added ? ' \u00b7 added' : ''))));
  });
  list.append(frag);
  const s = list.querySelector('.sel'); if (s) s.scrollIntoView({ block: 'nearest' });
}

function visibleOrder() {
  const q = $('#objSearch').value.trim().toLowerCase();
  return LV.blocks.map((b, i) => i).filter(i => {
    const b = LV.blocks[i];
    return !LV.hidden.has(dispKind(b)) && (!q || `${dispKind(b)} ${b.kind} ${blockLabel(b)}`.toLowerCase().includes(q));
  });
}
function select(i, center = false, mode = 'single') {
  LV.xsel = null;
  if (mode === 'toggle' && i >= 0) {
    if (LV.multi.has(i)) { LV.multi.delete(i); if (LV.sel === i) LV.sel = LV.multi.size ? [...LV.multi][LV.multi.size - 1] : -1; }
    else { LV.multi.add(i); LV.sel = i; }
    LV.anchor = i;
  } else if (mode === 'range' && i >= 0 && LV.anchor >= 0) {
    // everything listed between the last clicked object and this one
    const order = visibleOrder();
    let a = order.indexOf(LV.anchor), b = order.indexOf(i);
    if (a < 0) a = b;
    const [lo, hi] = a < b ? [a, b] : [b, a];
    LV.multi = new Set(order.slice(lo, hi + 1));
    LV.sel = i;
  } else {
    LV.sel = i; LV.multi = new Set(i >= 0 ? [i] : []); LV.anchor = i;
  }
  if (LV.sel >= 0 && LV.hidden.has(dispKind(LV.blocks[LV.sel]))) { LV.hidden.delete(dispKind(LV.blocks[LV.sel])); renderKindFilters(); }
  renderObjList(); renderEditor(); updateSelInfo();
  if (center && i >= 0) {
    const p = parseXYZ(getField(LV.blocks[i], 'XYZ')) || parseXYZ(getField(LV.blocks[i], 'LeftXYZ'));
    if (p) { LV.view.cx = p[0]; LV.view.cy = p[1]; }
  }
  drawMap();
}
function updateSelInfo() {
  const box = $('#selInfo'); if (!box) return;
  const n = LV.multi.size;
  if ((!n || LV.sel < 0) && extraOf(LV.xsel)) {
    box.textContent = LV.xmulti.size > 1 ? `${LV.xmulti.size} ${LV.xsel.type === 'ai' ? 'AI lines' : 'props'} selected \u00b7 last: ${extraLabel(LV.xsel, extraOf(LV.xsel))}` : `Selected: ${extraLabel(LV.xsel, extraOf(LV.xsel))}`;
    box.className = 'selbadge'; return;
  }
  if (!n || LV.sel < 0) { box.textContent = 'Nothing selected'; box.className = 'selbadge none'; return; }
  const b = LV.blocks[LV.sel];
  const name = `${isTraffic(b) ? 'Traffic' : b.kind} ${b.index}${blockLabel(b) ? ' \u00b7 ' + blockLabel(b) : ''}`;
  box.textContent = n > 1 ? `${n} objects selected \u00b7 last: ${name}` : `Selected: ${name}`;
  box.className = 'selbadge';
}
function setLevelFiltersUI() { renderKindFilters(); }

function typeOptions(kind) {
  const lt = (LV.data.level_types[kind] || []);
  const all = (LV.data.all_types[kind] || []).filter(t => !lt.includes(t));
  return { lt, all };
}

function renderEditor() {
  const box = $('#objEdit'); box.innerHTML = '';
  if (LV.sel < 0 && extraOf(LV.xsel)) { renderExtraEditor(box); return; }
  if (LV.sel < 0) { box.append(el('p', { class: 'dim' }, 'Click a marker on the map or an entry in the list. Ctrl+click adds or removes one; click one entry then Shift+click another to select everything listed between them.')); return; }
  if (LV.multi.size > 1) box.append(el('div', { class: 'multibar' },
    el('b', {}, `${LV.multi.size} objects selected`),
    el('button', { onclick: duplicateSel }, 'Duplicate all (Ctrl+D)'),
    el('button', { class: 'danger', onclick: deleteSel }, 'Delete all (Del)'),
    el('span', { class: 'dim small' }, 'Drag one of them on the map, or with the 3D gizmo, to move them all. The fields below are the last one clicked.')));
  const b = LV.blocks[LV.sel];
  box.append(el('h3', {}, `${b.kind} ${b.index}`, el('span', { class: 'dim' }, '  ' + (blockLabel(b) || ''))));
  const kv = el('div', { class: 'kv' });
  const tcur = getField(b, 'Type');
  if (b.kind === 'AI' && tcur && !(LV.data.level_types.AI || []).includes(tcur) && (LV.data.all_types.AI || []).includes(tcur))
    box.append(el('p', { class: 'hint' }, `${tcur} comes from another level. When you save, its vehicle (model, wheels, wreck pieces, animation and textures) is copied into this level so the game can build it.`));
  b.fields.forEach((f, fi) => {
    let input;
    if (f[0] === 'Type' && (b.kind === 'Voice' || b.kind === 'Reverb')) {
      const names = b.kind === 'Voice' ? (LV.data.voice_names || []) : REVERB_PRESETS;
      input = el('select', {});
      names.forEach((n, i) => input.append(el('option', { value: String(i) }, `${i}: ${n}`)));
      if (!(+f[1] >= 0 && +f[1] < names.length && String(+f[1]) === f[1])) input.append(el('option', { value: f[1] }, f[1]));
      input.value = f[1];
      input.addEventListener('change', () => { f[1] = input.value; changed(); renderEditor(); });
    } else if (f[0] === 'Type' && (LV.data.all_types[b.kind] || []).length) {
      const { lt, all } = typeOptions(b.kind);
      input = el('select', {});
      const g1 = el('optgroup', { label: 'Used in this level' }), g2 = el('optgroup', { label: (b.kind === 'AI' || b.kind === 'Target') ? 'Other levels (copied into this level when you save)' : 'Other levels (model may not be loaded here)' });
      for (const t of lt) g1.append(el('option', { value: t }, t));
      for (const t of all) g2.append(el('option', { value: t }, t));
      if (![...lt, ...all].includes(f[1])) g1.append(el('option', { value: f[1] }, f[1]));
      input.append(g1); if (all.length) input.append(g2);
      input.value = f[1];
      input.addEventListener('change', () => { f[1] = input.value; changed(); renderEditor(); });
    } else {
      input = el('input', { value: f[1], spellcheck: 'false' });
      input.addEventListener('change', () => { f[1] = input.value.trim(); changed(); });
    }
    kv.append(el('div', { class: 'key', title: f[0] }, f[0]), input,
      el('button', { class: 'x', title: 'Remove this line', onclick: () => { b.fields.splice(fi, 1); changed(); renderEditor(); } }, '×'));
  });
  box.append(kv);
  const KIND_HINT = {
    Waypoint: 'A gate across the road from LeftXYZ to RightXYZ (drag its two ends). Driving through it completes the objective in Objective (0 = the main one, -1 = the end of the mission). Its ends must sit a little under the road with Height about 8, or the car passes over it.',
    Reverb: 'A gate: driving through it switches the sound echo to this preset (Off, Room, Hall, Pipe for tunnels...). Depth is how strong it is, 0 to 1. Put another gate after it to switch back (for example Off or Room at 0.5, the most used setting).',
    Voice: 'A gate: driving through it plays this speech line once (the game uses 48, approaching rendezvous location, most). The lines can be replaced on the Audio page.',
    Splash: 'A water splash at XYZ: Radius is its size, Depth how deep under the surface it starts, Delay the seconds before it plays.',
  };
  if (KIND_HINT[b.kind]) box.append(el('p', { class: 'hint' }, KIND_HINT[b.kind]));
  if (b.kind === 'Target' && /^IES_chopper_(turb|gate)$/.test(tcur || '')) box.append(chopperHelp(b, tcur));
  // type not used in this level -> warn
  const t = getField(b, 'Type');
  if (t && b.kind !== 'AI' && b.kind !== 'Target' && b.kind !== 'Voice' && b.kind !== 'Reverb' && LV.data.level_types[b.kind] && !LV.data.level_types[b.kind].includes(t))
    box.append(el('div', { class: 'warnline' }, `⚠ ${t} is not used anywhere in this level originally. Its model may not be in this level's archive; test it in game.`));
  const addRow = el('div', { class: 'row gap', style: 'margin-top:8px' });
  const keySel = el('select', {});
  // the lines this kind of object can have and does not have yet (trigger lines repeat)
  const go = GAME_ORDER[b.kind];
  const have = new Set(b.fields.map(f => f[0]));
  const repeatable = new Set(['TrigXYZ', 'BreakOffTrigXYZ', 'Trig Delay', 'Trig Radius']);
  const offer = go ? [...go[0], 'Enabled', ...go[1]].filter(k => repeatable.has(k) || !have.has(k))
    : ['TrigXYZ', 'Objective', 'Speed', 'Enabled', 'Scale', 'Vel'];
  for (const k of offer) keySel.append(el('option', { value: k }, k));
  addRow.append(keySel, el('button', {
    onclick: () => {
      const k = keySel.value; let v = '0';
      if (k.endsWith('XYZ')) { const p = parseXYZ(getField(b, 'XYZ')) || [LV.view.cx, LV.view.cy, 0]; v = [p[0] + 30, p[1], p[2] || 0].map(fmt6).join(' '); }
      if (k === 'Vel') v = '0.000000 0.000000 0.000000';
      b.fields.push([k, v]);
      b.fields = gameOrder(b.kind, b.fields);     // where the game expects it (saving does this too)
      changed(); renderEditor();
    }
  }, 'Add line'));
  box.append(addRow);
  // enemies and traffic join the AI line segment nearest them: put one right on a line,
  // facing the way the AI drives there
  if (b.kind === 'AI' && getField(b, 'XYZ')) {
    const info = el('span', { class: 'small dim' });
    box.append(el('div', { class: 'row gap', style: 'margin-top:8px' },
      el('button', { title: 'Move it onto the nearest AI driving line and turn it to face along it (it joins that road segment)', onclick: async () => {
        const p = parseXYZ(getField(b, 'XYZ'));
        const r = await call('ai_snap', LV.data.code, p[0], p[1], p[2] || 0);
        if (!r || r.error) return;
        const setF = (k, v) => { const f = b.fields.find(f => f[0] === k); if (f) f[1] = v; else b.fields.push([k, v]); };
        setF('XYZ', r.xyz.map(fmt6).join(' '));
        const hpr = (getField(b, 'HPR') || '0 0 0').split(/\s+/).map(Number);
        setF('HPR', [r.h, hpr[1] || 0, hpr[2] || 0].map(fmt6).join(' '));
        b.fields = gameOrder(b.kind, b.fields);
        changed(); renderEditor();
        toast(`On ${r.segment} (moved ${r.distance} units)`);
      } }, 'Snap to AI line'), info));
    const p = parseXYZ(getField(b, 'XYZ'));
    if (p) call('ai_snap', LV.data.code, p[0], p[1], p[2] || 0).then(r => {
      if (r && !r.error) info.textContent = r.distance < 0.5 ? `on ${r.segment}` : `nearest line: ${r.segment}, ${r.distance} units away`;
      if (r && !r.error && r.distance > TRIG_FAR) box.insertBefore(el('div', { class: 'warnline' },
        `⚠ ${Math.round(r.distance)} units from the nearest AI line: the vehicle joins ${r.segment} wherever that is.`), info.parentNode.nextSibling);
    });
  }
  // the game moves every trigger of these kinds onto the nearest AI driving line and fires
  // it only when the player, driving along that line, passes that point
  // (ShPathSegment::XYZtoPosition + checkTriggers on the player's own segment)
  const trigKeys = new Set(['TrigXYZ', 'BreakOffTrigXYZ']);
  if (SPLINE_TRIG.has(b.kind) && b.fields.some(f => trigKeys.has(f[0]))) {
    const tbox = el('div', { style: 'margin-top:8px' });
    const tinfo = el('div', { class: 'small dim' });
    tbox.append(el('div', { class: 'row gap' },
      el('button', { title: 'Move every trigger point of this object onto the nearest AI driving line (where the game puts it anyway)', onclick: async () => {
        let n = 0;
        for (const f of b.fields) {
          if (!trigKeys.has(f[0])) continue;
          const p = parseXYZ(f[1]); if (!p) continue;
          const r = await call('ai_snap', LV.data.code, p[0], p[1], p[2] || 0, true);
          if (!r || r.error) return;
          f[1] = r.xyz.map(fmt6).join(' '); n++;
        }
        changed(); renderEditor();
        toast(`${n} trigger point${n === 1 ? '' : 's'} put on the nearest AI line`);
      } }, 'Snap triggers to AI line')), tinfo);
    box.append(tbox);
    (async () => {
      const lines = [];
      let far = null;
      for (const f of b.fields) {
        if (!trigKeys.has(f[0])) continue;
        const p = parseXYZ(f[1]); if (!p) continue;
        const r = await call('ai_snap', LV.data.code, p[0], p[1], p[2] || 0, true);
        if (!r || r.error) return;
        lines.push(`${f[0]}: ${r.distance < 1 ? 'on' : Math.round(r.distance) + ' units from'} ${r.segment}`);
        if (r.distance > TRIG_FAR && (!far || r.distance > far.distance)) far = r;
      }
      tinfo.textContent = lines.join(' · ');
      if (far) tbox.prepend(el('div', { class: 'warnline' },
        `⚠ A trigger is ${Math.round(far.distance)} units from the nearest AI line. The game moves each trigger onto the nearest AI driving line (here ${far.segment}) and fires it only when you drive along that line past that point, so this one may never fire. Put it on a road you drive that has an AI line (Snap triggers to AI line), or draw an AI line there (Click picks: AI lines).`));
    })();
  }
  box.append(el('div', { class: 'row gap', style: 'margin-top:10px' },
    el('button', { onclick: duplicateSel }, 'Duplicate'),
    el('button', { class: 'danger', onclick: deleteSel }, 'Delete'),
    el('button', { onclick: () => frameSel() }, 'Frame')));
  box.append(el('p', { class: 'hint' },
    'XYZ = position (Z is height), HPR = heading/pitch/roll in degrees, TrigXYZ = where the player must reach before this object appears (the square markers). For enemies, traffic, targets, weapons, effects and planes the game moves the trigger onto the nearest AI driving line: it fires when you drive along that line past that point. New objects get the next free number of their kind.'));
}
function changed() { lvSetDirty(true); renderObjList(); drawMap(); }
/* block kinds whose TrigXYZ the game ties to an AI line (spline triggers), and how far
   from a line a point may be before the editor warns */
const SPLINE_TRIG = new Set(['AI', 'Target', 'Weapon', 'Pfx', 'Plane', 'Animation', 'Splash']);
const TRIG_FAR = 40;

function duplicateSel() {
  if (LV.sel < 0) return;
  const ids = [...LV.multi].sort((a, b) => a - b);
  const copies = [];
  for (const i of ids) {
    const b = LV.blocks[i];
    const c = { kind: b.kind, index: -1, pre: '\n', fields: b.fields.map(f => [...f]) };
    for (const f of c.fields) if (POINT_KEYS.includes(f[0])) {
      const p = parseXYZ(f[1]); if (p) { p[0] += 25; f[1] = p.map(fmt6).join(' '); }
    }
    copies.push(c);
  }
  // copies go after the last selected block, then become the selection
  const at = ids[ids.length - 1] + 1;
  LV.blocks.splice(at, 0, ...copies);
  renumber();
  LV.multi = new Set(copies.map((c, k) => at + k)); LV.sel = at + copies.length - 1; LV.anchor = LV.sel;
  renderObjList(); renderEditor(); updateSelInfo(); changed();
  toast(copies.length > 1 ? `Duplicated ${copies.length} objects` : 'Duplicated');
}
function deleteSel() {
  if (LV.sel < 0) return;
  const ids = [...LV.multi].sort((a, b) => b - a);
  for (const i of ids) LV.blocks.splice(i, 1);
  LV.sel = -1; LV.multi = new Set(); LV.anchor = -1;
  renderEditor(); updateSelInfo(); changed();
  if (ids.length > 1) toast(`Deleted ${ids.length} objects`);
}
function selectAllObjects() {
  const order = visibleOrder();
  if (!order.length) return;
  LV.multi = new Set(order); LV.sel = order[order.length - 1]; LV.anchor = order[0];
  renderObjList(); renderEditor(); updateSelInfo(); drawMap();
  toast(`Selected all ${order.length} listed objects`);
}
function moveSelectedBy(dx, dy, dz, except) {
  // move every point (position, triggers...) of the other selected objects by the same amount
  for (const i of LV.multi) {
    if (i === except) continue;
    for (const f of LV.blocks[i].fields) if (POINT_KEYS.includes(f[0])) {
      const p = parseXYZ(f[1]); if (!p) continue;
      p[0] += dx; p[1] += dy; if (p.length > 2) p[2] += dz;
      f[1] = p.map(fmt6).join(' ');
    }
  }
}
function renumber() {
  // new blocks (index -1) get the next free index of their kind; existing ones keep theirs
  // (the game ships with gaps, e.g. EN2 has no AI 1)
  const top = {};
  for (const b of LV.blocks) if (b.index >= 0) top[b.kind] = Math.max(top[b.kind] ?? -1, b.index);
  for (const b of LV.blocks) if (b.index < 0) { top[b.kind] = (top[b.kind] ?? -1) + 1; b.index = top[b.kind]; }
}
function addObject() {
  const pick = $('#addKind').value;
  const tpl = NEW_TEMPLATES[pick];
  const kind = pick === 'Traffic' ? 'AI' : pick;
  if (window.V3D && V3D.isVisible()) { const c = V3D.center(); LV.view.cx = c[0]; LV.view.cy = c[1]; }
  const z = nearestTrackZ(LV.view.cx, LV.view.cy);
  const c = { kind, index: -1, pre: '\n', fields: tpl.map(([k, v]) => [k, v]) };
  const g = GATE_KINDS.has(kind) ? gateAcross(LV.view.cx, LV.view.cy, kind === 'Waypoint' ? -1 : 0) : null;   // a waypoint a little under the road, or the car passes over it
  for (const f of c.fields) {
    if (f[0] === 'XYZ') f[1] = [LV.view.cx, LV.view.cy, z].map(fmt6).join(' ');
    if (f[0] === 'TrigXYZ') f[1] = [LV.view.cx - 60, LV.view.cy, z].map(fmt6).join(' ');
    if (g && f[0] === 'LeftXYZ') f[1] = g[0].map(fmt6).join(' ');
    if (g && f[0] === 'RightXYZ') f[1] = g[1].map(fmt6).join(' ');
    if (f[0] === 'Type' && kind !== 'Voice' && kind !== 'Reverb') {
      const { lt, all } = typeOptions(kind);
      const pool = pick === 'Traffic' ? [...lt, ...all].filter(t => /^NPC_/.test(t)) : lt.filter(t => !/^NPC_/.test(t));
      if (pool.length) f[1] = pool[0]; else if (lt.length && pick !== 'Traffic') f[1] = lt[0];
    }
  }
  // insert after the last block of that kind (keeps the file grouped like the original)
  let at = -1; LV.blocks.forEach((b, i) => { if (b.kind === kind) at = i; });
  if (at < 0) at = LV.blocks.length - 1;
  LV.blocks.splice(at + 1, 0, c);
  LV.hidden.delete(pick); LV.hidden.delete(kind); setLevelFiltersUI();
  renumber(); select(at + 1); changed();
  toast(`Added ${pick} at the map centre. Drag it where you want it.`);
}
/* a gate's two ends: across the nearest AI line at (x, y), GATE_HALF each side, at road height */
function gateAcross(x, y, dz = 0) {
  let best = 1e18, p = null, q = null;
  for (const s of LV.data.splines) for (let i = 0; i + 1 < s.length; i++) {
    const d = (s[i][0] - x) ** 2 + (s[i][1] - y) ** 2; if (d < best) { best = d; p = s[i]; q = s[i + 1]; }
  }
  let dx = 1, dy = 0, z = 0;
  if (p) { dx = q[0] - p[0]; dy = q[1] - p[1]; z = p[2]; }
  const n = Math.hypot(dx, dy) || 1, nx = -dy / n * GATE_HALF, ny = dx / n * GATE_HALF;
  return [[x + nx, y + ny, z + dz], [x - nx, y - ny, z + dz]];
}
/* The IES choppers (chopperfix.py, research of the shipped ones): they hover about 9 units over
   the road on the AI line, facing the oncoming car. The turbo chopper's gate gives full turbo
   when you drive through it. The gate chopper puts its gate out when you drive through a
   Waypoint 65-95 units in front of it whose Objective is the chopper's minus 50 (150-179). */
const CHOPPER_HOVER = 9.3, CHOPPER_WP_AHEAD = 75;
function chopperHelp(b, type) {
  const turbo = type === 'IES_chopper_turb';
  const objOf = x => parseInt(getField(x, 'Objective') ?? '', 10);
  const wpFor = o => LV.blocks.find(x => x.kind === 'Waypoint' && objOf(x) === o - 50);
  const o = objOf(b);
  const paired = !turbo && o >= 150 && o <= 179 && wpFor(o);
  const over = async () => {
    const p = parseXYZ(getField(b, 'XYZ')); if (!p) return;
    const r = await call('ai_snap', LV.data.code, p[0], p[1], p[2] || 0);
    if (!r || r.error) return;
    setField(b, 'XYZ', [r.xyz[0], r.xyz[1], r.xyz[2] + CHOPPER_HOVER].map(fmt6).join(' '));
    setField(b, 'HPR', [((r.h + 360) % 360) - 180, 0, 0].map(fmt6).join(' '));   // facing the oncoming car
    changed(); renderEditor(); toast(`Over the road on ${r.segment}, facing the oncoming cars`);
  };
  const addGate = async () => {
    const p = parseXYZ(getField(b, 'XYZ')); if (!p) return;
    const used = new Set(LV.blocks.map(objOf).filter(n => !isNaN(n)));
    let obj = o >= 150 && o <= 179 && !wpFor(o) ? o : null;
    for (let n = 150; obj === null && n <= 179; n++) if (!used.has(n) && !used.has(n - 50)) obj = n;
    if (obj === null) { toast('No free gate number (150-179) left in this level', true); return; }
    const h = (+(getField(b, 'HPR') || '0').split(/\s+/)[0]) * Math.PI / 180;
    const fx = -Math.sin(h), fy = Math.cos(h);                 // the way the chopper faces
    const c = [p[0] + fx * CHOPPER_WP_AHEAD, p[1] + fy * CHOPPER_WP_AHEAD];
    const r = await call('ai_snap', LV.data.code, c[0], c[1], (p[2] || 0) - CHOPPER_HOVER);
    const z = (r && !r.error ? r.xyz[2] : (p[2] || 0) - CHOPPER_HOVER) - 1;
    const half = 12, L = [c[0] - fy * half, c[1] + fx * half, z], R = [c[0] + fy * half, c[1] - fx * half, z];
    setField(b, 'Objective', String(obj));
    const w = { kind: 'Waypoint', index: -1, pre: '\n', fields: [['LeftXYZ', L.map(fmt6).join(' ')], ['RightXYZ', R.map(fmt6).join(' ')],
      ['Objective', String(obj - 50)], ['Height', '8.000000'], ['Enabled', '1']] };
    let at = -1; LV.blocks.forEach((x, i) => { if (x.kind === 'Waypoint') at = i; });
    LV.blocks.splice((at < 0 ? LV.blocks.length - 1 : at) + 1, 0, w);
    LV.hidden.delete('Waypoint'); setLevelFiltersUI(); renumber(); changed(); renderEditor();
    toast(`Gate ${obj} with its Waypoint ${obj - 50} ${CHOPPER_WP_AHEAD} units in front: drive through the Waypoint to open the gate`);
  };
  return el('div', { class: 'wsec' }, el('h4', {}, turbo ? 'Turbo chopper' : 'Gate chopper'),
    el('p', { class: 'hint' }, turbo
      ? 'Drive through the gate hanging under it for full turbo (in every level since Satcom 1.24; the chopper is not solid). It has to hover over the road, about 9 units up, facing the oncoming cars.'
      : 'Its gate comes out when you drive through a Waypoint in front of it whose Objective is this chopper’s minus 50 (the chopper takes 150-179). The chopper is not solid (Satcom 1.24). It hovers about 9 units over the road, facing the oncoming cars.' +
        (paired ? ` Its Waypoint is ${o - 50}.` : ' It has no Waypoint yet.')),
    el('div', { class: 'row gap' },
      el('button', { onclick: over, title: 'Onto the nearest AI line, about 9 units up, facing the oncoming cars' }, 'Put it over the road'),
      turbo || paired ? null : el('button', { class: 'primary', onclick: addGate, title: 'Gives it a free gate number and adds the Waypoint in front of it' }, 'Add its gate trigger')),
    turbo ? null : stealthRow(b));
}
/* a gate chopper's stealth charge: how long the car stays invisible after driving through its
   gate (settings 'stealth_times', built into the disc by chopperfix.py) */
function stealthRow(b) {
  const wrap = el('div', { style: 'margin-top:8px' });
  if (b.index < 0) { wrap.append(el('p', { class: 'hint' }, 'Save the level to set this chopper\'s stealth time.')); return wrap; }
  const key = `${LV.data.code}|${LV.data.mp ? 1 : 0}|${b.index}`;
  call('stealth_get', LV.data.code, LV.data.mp).then(r => {
    if (!r || r.error) return;
    const own = r.level_default, cur = r.times[key];
    const inp = el('input', { type: 'number', min: '0.5', max: '3600', step: '1', style: 'width:6em', value: cur ?? '', placeholder: String(own) });
    const save = async v => {
      const q = await call('stealth_set', key, v);
      if (q && q.error) { toast(q.error, true); return; }
      toast(v == null ? `Stealth time back to the level's ${own} s` : `Stealth charge: ${v} s (built into the disc)`);
      if (window.refreshState) window.refreshState();
    };
    inp.onchange = () => { const v = parseFloat(inp.value); save(isFinite(v) && v > 0 ? Math.min(3600, Math.max(0.5, v)) : null); };
    wrap.append(el('div', { class: 'row gap' }, el('span', {}, 'Stealth charge'), inp, el('span', { class: 'dim' }, 'seconds'),
      el('button', { onclick: () => { inp.value = ''; save(null); } }, 'Default')),
      el('p', { class: 'hint' }, `Driving through the gate under it plays the whoosh, the car fades out and enemies lose track of you for this long, with a "STEALTH CHARGE ENDS IN" countdown (every level and 2-player since Satcom 1.26). Empty: ${own} s (${r.native ? 'this level\'s own' : 'the default'}).`));
  });
  return wrap;
}
function nearestTrackZ(x, y) {
  let best = 1e18, z = 0;
  for (const s of LV.data.splines) for (const p of s) {
    const d = (p[0] - x) ** 2 + (p[1] - y) ** 2; if (d < best) { best = d; z = p[2]; }
  }
  return z;
}

/* mod files (.satmod): load one, and the automatic backups made before each load */
async function loadModFile(path, what) {
  if (LV.dirty && !confirm('This level has unsaved changes; loading a mod throws them away. Go on?')) return;
  if (!confirm(`Load ${what}?

It replaces every modded file and the mod settings. The current mod is saved to "Mod backups" first.`)) return;
  const r = await call('mod_load', path);
  lvSetDirty(false);
  applyState(r);
  if (r.loaded && r.loaded.name) $('#modName').value = r.loaded.name;
  LV.data && loadLevel(); DMG.data && loadDamage(); TGT.data && loadTargets(); TEX.path && loadTexArchive(TEX.path);
  uiSound('FE_Confirm3');
  toast(`Loaded ${r.loaded.name || 'the mod'} (${r.loaded.files} files)`);
  renderModBackups();
}
async function renderModBackups() {
  const box = $('#modBackups'); if (!box) return;
  const r = await API.mod_backups(); box.innerHTML = '';
  if (!r || r.error || !r.backups.length) return;
  box.append(el('div', { class: 'dim' }, 'Mod backups (made before each load, newest 5):'));
  for (const b of r.backups)
    box.append(el('div', { class: 'row gap', style: 'margin:2px 0' },
      el('span', { style: 'flex:1' }, b.name, el('span', { class: 'dim' }, `  ${(b.size / 1048576).toFixed(1)} MB`)),
      el('button', { onclick: () => loadModFile(b.path, `the backup "${b.name}"`) }, 'Load')));
}
/* the game's own menu sounds for the app's clicks (from AUDIO.MPK) */
const UI_SOUNDS = {};
async function uiSound(name) {
  try {
    if (!(name in UI_SOUNDS)) { const r = await API.ui_sound_url(name); UI_SOUNDS[name] = r && r.url ? r.url : null; }
    if (UI_SOUNDS[name]) { const a = new Audio(UI_SOUNDS[name]); a.volume = 0.8; await a.play(); }
  } catch (e) { /* no ISO yet, or audio blocked: silent */ }
}
async function saveLevel() {
  const r = await call('level_save', LV.data.code, LV.data.mp, LV.blocks, LV.npc, LV.pfx);
  if (!r || r.error) return;
  uiSound('FE_Confirm3');
  lvSetDirty(false);
  refreshState();
  let msg = r.changed.length ? 'Saved: ' + r.changed.join(', ') : 'Saved (matches the original, so nothing is modded)';
  if (r.imported && r.imported.length) msg += ' · copied in from other levels: ' + r.imported.map(([t, src]) => `${t} (${src})`).join(', ');
  if (r.npc_added && r.npc_added.length) {
    msg += ' · added to the traffic list so they can spawn: ' + r.npc_added.map(([t, n]) => `${t} ×${n}`).join(', ');
    const d = await call('level_load', LV.data.code, LV.data.mp);     // the list may be new (Proving Grounds)
    LV.data.files = d.files;
    LV.npc = d.npc ? d.npc.map(x => ({ ...x })) : null;
    renderNpc();
  }
  toast(msg);
  if (r.warning) setTimeout(() => toast(r.warning, true), 2800);
  if (r.imported && r.imported.length && window.V3D) V3D.levelChanged();
}

/* ---------- traffic + effects tables */
function renderNpc() {
  const box = $('#npcTable'); box.innerHTML = '';
  if (!LV.npc) {
    box.append(el('p', { class: 'dim' }, 'This level ships without a traffic list (the game normally never loads one for the Proving Grounds).'),
      el('p', { class: 'hint' }, 'Put traffic here on the Objects tab (Add \u2192 Traffic). When you save, Satcom creates the list for you and patches the game so it reads it; without one, placed vehicles never appear.'),
      el('button', { onclick: () => { document.querySelector('#sideTabs [data-tab="objs"]').click(); $('#addKind').value = 'Traffic'; } }, 'Add traffic as an object\u2026'));
    $('#npcAdd').disabled = true;
    return;
  }
  $('#npcAdd').disabled = false;
  const tb = el('table', { class: 't' }, el('tr', {}, el('th', {}, 'Category'), el('th', {}, 'Type'), el('th', {}, 'Max'), el('th', {})));
  const types = [...new Set([...(LV.data.all_types.AI || []), ...(LV.data.all_types.Plane || []), ...LV.npc.map(r => r.type)])].sort();
  LV.npc.forEach((r, i) => {
    const cat = el('select', {}); for (const c of ['civilian', 'enemy', 'plane']) cat.append(el('option', { value: c }, c));
    if (!['civilian', 'enemy', 'plane'].includes(r.category)) cat.append(el('option', { value: r.category }, r.category));
    cat.value = r.category; cat.onchange = () => { r.category = cat.value; lvSetDirty(true); };
    const ty = el('select', {}); for (const t of types) ty.append(el('option', { value: t }, t));
    ty.value = r.type; ty.onchange = () => { r.type = ty.value; lvSetDirty(true); };
    const n = el('input', { type: 'number', min: 0, value: r.count }); n.onchange = () => { r.count = Math.max(0, parseInt(n.value) || 0); lvSetDirty(true); };
    tb.append(el('tr', {}, el('td', {}, cat), el('td', {}, ty), el('td', { class: 'n' }, n),
      el('td', {}, el('button', { class: 'x', onclick: () => { LV.npc.splice(i, 1); renderNpc(); lvSetDirty(true); } }, '×'))));
  });
  box.append(tb);
}
function renderPfx() {
  const box = $('#pfxTable'); box.innerHTML = '';
  if (!LV.pfx) { box.append(el('p', { class: 'dim' }, 'This level has no effects list.')); return; }
  const tb = el('table', { class: 't' }, el('tr', {}, el('th', {}, 'Effect'), el('th', {}, 'Reserved')));
  for (const r of LV.pfx) {
    const n = el('input', { type: 'number', min: 0, value: r.count });
    n.onchange = () => { r.count = Math.max(0, parseInt(n.value) || 0); lvSetDirty(true); };
    tb.append(el('tr', {}, el('td', {}, r.name), el('td', { class: 'n' }, n)));
  }
  box.append(tb);
}

/* ---------- map */
let canvas, ctx;
function setupMap() {
  canvas = $('#map'); ctx = canvas.getContext('2d');
  new ResizeObserver(() => resizeMap()).observe(canvas.parentElement);
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    const [wx, wy] = toWorld(e.offsetX, e.offsetY);
    const k = Math.exp(-e.deltaY * 0.0015);
    LV.view.scale = Math.min(50, Math.max(0.005, LV.view.scale * k));
    const [nx, ny] = toWorld(e.offsetX, e.offsetY);
    LV.view.cx += wx - nx; LV.view.cy += wy - ny;
    drawMap();
  }, { passive: false });
  canvas.addEventListener('mousedown', e => {
    const h = hitTest(e.offsetX, e.offsetY);
    if (h) {
      if (e.ctrlKey || e.shiftKey || e.metaKey) { select(h.bi, false, 'toggle'); return; }
      if (!LV.multi.has(h.bi)) select(h.bi); else { LV.sel = h.bi; renderObjList(); renderEditor(); updateSelInfo(); }
      LV.drag = { type: 'handle', h, sx: e.offsetX, sy: e.offsetY, moved: false };
    } else {
      LV.drag = { type: 'pan', sx: e.offsetX, sy: e.offsetY, cx: LV.view.cx, cy: LV.view.cy, moved: false };
      canvas.style.cursor = 'grabbing';
    }
  });
  window.addEventListener('mousemove', e => {
    const r = canvas.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    if (x >= 0 && y >= 0 && x <= r.width && y <= r.height) {
      const [wx, wy] = toWorld(x, y); $('#mapCoords').textContent = `X ${wx.toFixed(1)}  Y ${wy.toFixed(1)}`;
    }
    const d = LV.drag; if (!d) return;
    if (Math.abs(x - d.sx) + Math.abs(y - d.sy) > 3) d.moved = true;
    if (d.type === 'pan') {
      LV.view.cx = d.cx - (x - d.sx) / LV.view.scale;
      LV.view.cy = d.cy + (y - d.sy) / LV.view.scale;
      drawMap();
    } else if (d.moved) {
      const [wx, wy] = toWorld(x, y);
      const b = LV.blocks[d.h.bi], f = b.fields[d.h.fi];
      const p = parseXYZ(f[1]) || [0, 0, 0];
      const dx = wx - p[0], dy = wy - p[1];
      p[0] = wx; p[1] = wy;
      f[1] = p.map(fmt6).join(' ');
      if (LV.multi.size > 1) {
        // a group drag moves all of the dragged object's points and every other selected object
        for (const g of b.fields) if (g !== f && POINT_KEYS.includes(g[0])) {
          const q = parseXYZ(g[1]); if (q) { q[0] += dx; q[1] += dy; g[1] = q.map(fmt6).join(' '); }
        }
        moveSelectedBy(dx, dy, 0, d.h.bi);
      }
      lvSetDirty(true); drawMap();
    }
  });
  window.addEventListener('mouseup', () => {
    const d = LV.drag; LV.drag = null; canvas.style.cursor = 'grab';
    if (!d) return;
    if (d.type === 'pan' && !d.moved) { select(-1); }
    if (d.type === 'handle' && d.moved) renderEditor();
  });
  window.addEventListener('keydown', e => {
    if (!$('#page-levels').classList.contains('active')) return;
    if (['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
    if (e.key === 'Delete' && window.V3D && V3D.hasPropSel && V3D.hasPropSel()) {      // props picked in the 3D view
      e.preventDefault();
      if (!V3D.handlesKey()) V3D.deleteProps();
      return;
    }
    if (e.key === 'Delete' && LV.sel >= 0) { deleteSel(); e.preventDefault(); }
    else if (e.key === 'Delete' && LV.xsel && LV.xmulti.size && !(window.V3D && V3D.handlesKey())) { deleteExtras(); e.preventDefault(); }
    if ((e.key === 'd' || e.key === 'D') && e.ctrlKey) { duplicateSel(); e.preventDefault(); }
    if (e.key === 'P' && e.shiftKey && window.V3D && V3D.isVisible() && !V3D.handlesKey()) { V3D.prefab(); e.preventDefault(); }
    if ((e.key === 'a' || e.key === 'A') && e.ctrlKey) {
      e.preventDefault();
      if (window.V3D && V3D.isVisible() && V3D.selectAll()) return;      // 3D: by the Click picks mode
      selectAllObjects();
    }
    if (e.key === 'f' || e.key === 'F') { if (window.V3D && V3D.isVisible()) { if (document.activeElement.tagName !== 'CANVAS') V3D.frame(); } else LV.sel >= 0 ? frameSel() : frameAll(); }
    if (e.key === 's' && e.ctrlKey) { saveLevel(); e.preventDefault(); }
  });
}
function resizeMap() {
  if (!canvas) return;
  const r = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, r.width * dpr); canvas.height = Math.max(1, r.height * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  drawMap();
}
function cw() { return canvas.width / (window.devicePixelRatio || 1); }
function ch() { return canvas.height / (window.devicePixelRatio || 1); }
function toScreen(x, y) { return [(x - LV.view.cx) * LV.view.scale + cw() / 2, -(y - LV.view.cy) * LV.view.scale + ch() / 2]; }
function toWorld(sx, sy) { return [(sx - cw() / 2) / LV.view.scale + LV.view.cx, -(sy - ch() / 2) / LV.view.scale + LV.view.cy]; }
function frameBox(x0, y0, x1, y1) {
  LV.view.cx = (x0 + x1) / 2; LV.view.cy = (y0 + y1) / 2;
  LV.view.scale = Math.min(cw() / Math.max(50, x1 - x0), ch() / Math.max(50, y1 - y0)) * 0.9;
}
function frameAll() {
  const xs = [], ys = [];
  for (const s of LV.data.splines) for (const p of s) { xs.push(p[0]); ys.push(p[1]); }
  for (const b of LV.blocks) { const p = parseXYZ(getField(b, 'XYZ')); if (p) { xs.push(p[0]); ys.push(p[1]); } }
  if (!xs.length) return;
  frameBox(Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)); drawMap();
}
function frameSel() {
  if (LV.sel < 0) return frameAll();
  const b = LV.blocks[LV.sel]; const xs = [], ys = [];
  for (const f of b.fields) if (POINT_KEYS.includes(f[0])) { const p = parseXYZ(f[1]); if (p) { xs.push(p[0]); ys.push(p[1]); } }
  if (!xs.length) return;
  frameBox(Math.min(...xs) - 150, Math.min(...ys) - 150, Math.max(...xs) + 150, Math.max(...ys) + 150); drawMap();
}

function drawMap() {
  if (window.V3D) V3D.blocksChanged();
  if (!ctx || !LV.data) return;
  const W = cw(), H = ch();
  ctx.clearRect(0, 0, W, H);
  // grid
  const step = niceStep(120 / LV.view.scale);
  ctx.strokeStyle = themeColor('map-grid', '#1f2427'); ctx.lineWidth = 1; ctx.beginPath();
  const [wx0, wy1] = toWorld(0, 0), [wx1, wy0] = toWorld(W, H);
  for (let x = Math.floor(wx0 / step) * step; x < wx1; x += step) { const [sx] = toScreen(x, 0); ctx.moveTo(sx, 0); ctx.lineTo(sx, H); }
  for (let y = Math.floor(wy0 / step) * step; y < wy1; y += step) { const [, sy] = toScreen(0, y); ctx.moveTo(0, sy); ctx.lineTo(W, sy); }
  ctx.stroke();
  // track
  ctx.strokeStyle = themeColor('map-road', '#4a5a8a'); ctx.lineWidth = Math.max(1.5, Math.min(10, 12 * LV.view.scale)); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  for (const s of LV.data.splines) {
    ctx.beginPath();
    s.forEach((p, i) => { const [x, y] = toScreen(p[0], p[1]); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
    ctx.stroke();
  }
  // AI driving lines and props (Objects list kinds 'AI lines' / 'Props')
  const xs = LV.xsel;
  const poly = pts => { ctx.beginPath(); pts.forEach((p, i) => { const [x, y] = toScreen(p[0], p[1]); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }); ctx.stroke(); };
  if (!LV.hidden.has('AI lines')) {
    ctx.lineWidth = 1.5; ctx.strokeStyle = 'rgba(69,224,122,.55)';
    for (const a of LV.extras.ai) poly(a.points);
  }
  if (xs && xs.type === 'ai') {
    ctx.lineWidth = 4; ctx.strokeStyle = themeColor('sel', '#ffe14a');
    for (const k of LV.xmulti) { const a = extraOf({ type: 'ai', key: k }); if (a) poly(a.points); }
  }
  if (!LV.hidden.has('Props')) {
    ctx.fillStyle = 'rgba(154,154,168,.75)';
    for (const pr of LV.extras.props) { const [x, y] = toScreen(pr.xyz[0], pr.xyz[1]); ctx.fillRect(x - 1.5, y - 1.5, 3, 3); }
  }
  if (xs && xs.type === 'prop') {
    ctx.strokeStyle = themeColor('sel', '#ffe14a'); ctx.lineWidth = 2;
    for (const k of LV.xmulti) {
      const pr = extraOf({ type: 'prop', key: k });
      if (pr) { const [x, y] = toScreen(pr.xyz[0], pr.xyz[1]); ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.stroke(); }
    }
  }
  LV.handles = [];
  const r = Math.max(3.5, Math.min(8, 6 * Math.sqrt(LV.view.scale)));
  const order = LV.blocks.map((b, i) => i).filter(i => !LV.multi.has(i));
  for (const i of LV.multi) order.push(i);
  for (const bi of order) {
    const b = LV.blocks[bi];
    if (LV.hidden.has(dispKind(b))) continue;
    const isSel = LV.multi.has(bi), col = blockColor(b);
    const pts = [];
    b.fields.forEach((f, fi) => { if (POINT_KEYS.includes(f[0])) { const p = parseXYZ(f[1]); if (p) pts.push({ key: f[0], fi, p }); } });
    const main = pts.find(q => q.key === 'XYZ');
    // links: main -> triggers, left <-> right
    ctx.setLineDash([4, 4]); ctx.lineWidth = isSel ? 1.5 : 1; ctx.strokeStyle = isSel ? '#fff' : col + '88';
    const L = pts.find(q => q.key === 'LeftXYZ'), R = pts.find(q => q.key === 'RightXYZ');
    if (L && R) { ctx.setLineDash([]); ctx.lineWidth = isSel ? 3 : 2; ctx.strokeStyle = isSel ? '#fff' : col; line(L.p, R.p); ctx.setLineDash([4, 4]); ctx.lineWidth = 1; }
    if (main && (isSel || b.kind !== 'AI' || pts.length < 6)) for (const q of pts) if (q !== main && /Trig|EXYZ/.test(q.key)) { ctx.strokeStyle = isSel ? '#fff' : col + '55'; line(main.p, q.p); }
    ctx.setLineDash([]);
    for (const q of pts) {
      const [x, y] = toScreen(q.p[0], q.p[1]);
      if (x < -20 || y < -20 || x > W + 20 || y > H + 20) continue;
      ctx.fillStyle = col; ctx.strokeStyle = isSel ? '#fff' : '#000';
      ctx.lineWidth = isSel ? 2 : 1;
      if (q.key === 'XYZ') {
        ctx.beginPath(); ctx.arc(x, y, isSel ? r + 2 : r, 0, 7); ctx.fill(); ctx.stroke();
        const hpr = parseXYZ(getField(b, 'HPR'));
        if (hpr && b.kind !== 'Target') {
          const a = hpr[0] * Math.PI / 180, len = r + 9;
          ctx.strokeStyle = isSel ? '#fff' : col; ctx.lineWidth = 2; ctx.beginPath();
          ctx.moveTo(x, y); ctx.lineTo(x - Math.sin(a) * len, y - Math.cos(a) * len); ctx.stroke();
        }
      } else if (/Trig/.test(q.key)) {
        if (!isSel && !(b.kind !== 'AI')) { if (LV.view.scale < 0.6) continue; }
        const s = isSel ? 5 : 3.5; ctx.fillStyle = isSel ? col : themeColor('mapbg', '#15181a'); ctx.strokeStyle = col;
        ctx.lineWidth = 1.5; ctx.fillRect(x - s, y - s, 2 * s, 2 * s); ctx.strokeRect(x - s, y - s, 2 * s, 2 * s);
      } else {
        ctx.beginPath(); ctx.arc(x, y, isSel ? 5 : 3.5, 0, 7); ctx.fill(); ctx.stroke();
      }
      LV.handles.push({ bi, fi: q.fi, x, y, main: q.key === 'XYZ' });
    }
    if (isSel && main) {
      const [x, y] = toScreen(main.p[0], main.p[1]);
      ctx.font = '12px Segoe UI'; ctx.fillStyle = '#fff';
      ctx.fillText(`${b.kind} ${b.index} ${blockLabel(b)}`, x + 12, y - 10);
    }
  }
  // scale bar
  ctx.fillStyle = '#98a2a9'; ctx.font = '11px Consolas';
  const px = step * LV.view.scale;
  ctx.fillRect(14, 14, px, 2); ctx.fillText(`${step} units`, 14, 30);
}
function line(a, b) { const [x0, y0] = toScreen(a[0], a[1]), [x1, y1] = toScreen(b[0], b[1]); ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke(); }
function niceStep(v) { const p = Math.pow(10, Math.floor(Math.log10(v))); for (const m of [1, 2, 5, 10]) if (m * p >= v) return m * p; return 10 * p; }
function hitTest(x, y) {
  let best = null, bd = 100;
  for (let i = LV.handles.length - 1; i >= 0; i--) {
    const h = LV.handles[i]; const d = (h.x - x) ** 2 + (h.y - y) ** 2;
    const bonus = h.bi === LV.sel ? -20 : 0;
    if (d + bonus < bd) { bd = d + bonus; best = h; }
  }
  return best;
}

/* ================================================================ DAMAGE */
const DMG = { data: null };
async function loadDamage() {
  DMG.data = await call('damage_load');
  DMG.rows = DMG.data.rows.map(r => ({ ...r, values: [...r.values] }));
  renderDamage();
}
function renderDamage() {
  const d = DMG.data, box = $('#dmgGrid'); box.innerHTML = '';
  const orig = Object.fromEntries(d.original.map(r => [r.line, r.values]));
  const tb = el('table');
  const hr = el('tr', {}, el('th', { class: 'rowh' }, 'Enemy class'));
  d.weapons.forEach(w => hr.append(el('th', { title: d.hints[w] ? `${w}: ${d.hints[w]} (best guess)` : w }, w)));
  tb.append(hr);
  DMG.rows.forEach(r => {
    const tr = el('tr', {}, el('td', { class: 'rowh' }, r.enemy, el('span', {}, '  ' + r.note)));
    r.values.forEach((v, k) => {
      const inp = el('input', { value: v, title: `${r.enemy} × ${d.weapons[k] || k}` });
      const mark = () => {
        inp.classList.toggle('zero', parseFloat(inp.value) === 0);
        inp.classList.toggle('chg', parseFloat(inp.value) !== parseFloat((orig[r.line] || [])[k]));
      };
      inp.addEventListener('change', () => {
        const n = parseFloat(inp.value); if (!isFinite(n)) { inp.value = r.values[k]; return; }
        r.values[k] = String(n); mark(); $('#dmgDirty').textContent = 'Unsaved changes';
      });
      mark(); tr.append(el('td', {}, inp));
    });
    tb.append(tr);
  });
  box.append(tb);
  $('#dmgDirty').textContent = d.modded ? 'Modded' : '';
}

/* ================================================================ TARGETS */
const TGT = { data: null, sel: 0 };
async function loadTargets() {
  TGT.data = await call('targets_load');
  TGT.orig = JSON.parse(JSON.stringify(TGT.data.blocks));
  renderTgtList(); renderTgtEdit();
  $('#tgtDirty').textContent = TGT.data.modded ? 'Modded' : '';
}
function tgtName(b) { const f = b.fields.find(f => f.key === 'Name'); return f ? f.value : b.header; }
function renderTgtList() {
  const q = $('#tgtSearch').value.toLowerCase(), box = $('#tgtList'); box.innerHTML = '';
  TGT.data.blocks.forEach((b, i) => {
    const n = tgtName(b), ty = (b.fields.find(f => f.key === 'Type') || {}).value || '';
    if (q && !(n + ' ' + ty).toLowerCase().includes(q)) return;
    box.append(el('div', { class: 'it' + (i === TGT.sel ? ' sel' : ''), onclick: () => { TGT.sel = i; renderTgtList(); renderTgtEdit(); } },
      el('span', { class: 't' }, n), el('span', { class: 'dim', style: 'margin-left:auto' }, ty)));
  });
}
const TGT_CHOICES = {
  Type: ['INDESTRUCTIBLE', 'SMALL', 'LARGE'], AnimType: ['MANUAL', 'REPEAT'], AnimDirection: ['FORWARD', 'BACKWARD'],
  ExplosionType: ['NONE', 'EXPLOSION', 'BIG_EXPLOSION', 'GREEN_EXPLOSION'], SoundType: ['ONCE', 'ALWAYS', 'LOOP', 'LOOPLINE'],
};
function renderTgtEdit() {
  const box = $('#tgtEdit'); box.innerHTML = '';
  const b = TGT.data.blocks[TGT.sel]; if (!b) return;
  const o = TGT.orig[TGT.sel];
  box.append(el('h2', {}, tgtName(b)));
  const kv = el('div', { class: 'kv', style: 'max-width:620px' });
  b.fields.forEach((f, i) => {
    let inp;
    const ch = TGT_CHOICES[f.key];
    if (ch) {
      inp = el('select', {}); for (const c of new Set([...ch, f.value.trim()])) inp.append(el('option', { value: c }, c));
      inp.value = f.value.trim();
    } else inp = el('input', { value: f.value, spellcheck: 'false' });
    const mark = () => inp.classList.toggle('chg', inp.value.trim() !== o.fields[i].value.trim());
    inp.addEventListener('change', () => { f.value = inp.value.trim(); mark(); $('#tgtDirty').textContent = 'Unsaved changes'; renderTgtList(); });
    mark();
    kv.append(el('div', { class: 'key' }, f.key), inp, el('span'));
  });
  box.append(kv);
  box.append(el('p', { class: 'hint' }, 'Type: SMALL / LARGE targets can be destroyed, INDESTRUCTIBLE ones can\'t. Model is the model file name inside the level archives; renaming it only works if that model exists in the level.'));
}

/* ================================================================ TEXTURES */
const TEX = { path: null, items: [], sel: -1, thumbs: {} };
async function initTextures() {
  const arcs = await call('tex_archives');
  const sel = $('#texArc'); sel.innerHTML = '';
  const nice = Object.fromEntries(STATE.levels.map(l => [l.code, l.name]));
  sel.append(el('option', { value: 'ALL' }, 'All archives (every texture in the game)'));
  for (const a of arcs) {
    const [dir, file] = a.path.split('/');
    let label = a.path;
    if (nice[dir]) {
      const mp = /^MP/.test(file), d = /D\.PCK$/.test(file);
      label = `${nice[dir]}${mp ? ' 2P' : ''} · ${d ? 'vehicles & props' : 'world'} (${a.path})`;
    } else if (a.path === 'DATA/MENU.PCK') label = `Menus (${a.path})`;
    else if (a.path === 'DATA/SYSTEM.PCK') label = `HUD font & messages (${a.path})`;
    sel.append(el('option', { value: a.path }, label + (a.modded ? '  ✎' : '')));
  }
  sel.addEventListener('change', () => loadTexArchive(sel.value));
  $('#texSearch').addEventListener('input', renderTexGrid);
  $('#texExportAll').addEventListener('click', async () => {
    const r = await call('tex_export_all', TEX.path); if (!r.cancelled) toast(`Exported ${r.count} textures to ${r.saved}`);
  });
  $('#texImportFolder').addEventListener('click', async () => {
    const r = await call('tex_import_folder', TEX.path); if (!r.cancelled) { toast(`Imported ${r.count} textures`); loadTexArchive(TEX.path); refreshState(); }
  });
  $('#texRevert').addEventListener('click', async () => {
    if (!confirm('Put back every original texture in this archive?')) return;
    applyState(await call('revert', TEX.path)); loadTexArchive(TEX.path); toast('Archive reverted');
  });
  sel.value = 'DATA/MENU.PCK';
  await loadTexArchive(sel.value);
}
async function loadTexArchive(path) {
  TEX.path = path; TEX.thumbs = {}; TEX.sel = -1;
  $('#texRevert').disabled = path === 'ALL';
  $('#texRevert').title = path === 'ALL' ? 'Pick one archive to revert it' : '';
  $('#texGrid').innerHTML = '<p class="dim">Loading…</p>';
  const r = await call('tex_list', path);
  TEX.items = r.items;
  renderTexGrid(); renderTexInfo();
  // thumbnails in batches
  for (let s = 0; s < TEX.items.length; s += 24) {
    if (TEX.path !== path) return;
    const t = await call('tex_thumbs', path, s, 24, 96);
    if (TEX.path !== path) return;
    t.images.forEach((src, k) => {
      TEX.thumbs[s + k] = src;
      const img = $(`#texGrid .tx[data-i="${s + k}"] img`); if (img) img.src = src;
    });
  }
}
function renderTexGrid() {
  const q = $('#texSearch').value.toLowerCase(), g = $('#texGrid'); g.innerHTML = '';
  const frag = document.createDocumentFragment();
  for (const t of TEX.items) {
    if (q && !t.full.toLowerCase().includes(q) && !(t.arc && t.arc.toLowerCase().includes(q))) continue;
    frag.append(el('div', { class: 'tx' + (t.i === TEX.sel ? ' sel' : ''), 'data-i': t.i, title: t.arc ? `${t.full}\n${t.arc}` : t.full, onclick: () => { TEX.sel = t.i; $$('.tx').forEach(x => x.classList.toggle('sel', +x.dataset.i === t.i)); renderTexInfo(); } },
      el('div', { class: 'im' }, el('img', { src: TEX.thumbs[t.i] || 'data:image/gif;base64,R0lGODlhAQABAAAAACw=' })),
      el('div', { class: 'nm' }, t.name), el('div', { class: 'sz' }, `${t.w}×${t.h} ${t.fmt}` + (t.arc ? ` · ${t.arc.split('/')[0]}` : ''))));
  }
  g.append(frag);
}
async function renderTexInfo() {
  const box = $('#texInfo'); box.innerHTML = '';
  if (TEX.sel < 0) { box.append(el('p', { class: 'dim' }, TEX.path === 'ALL' ? `${TEX.items.length} textures in every archive of the game. Type in the filter to find one by name or level (e.g. PG1); pick one to preview, export or replace it. Export all writes one folder per archive, and Import folder reads that layout back.` : `${TEX.items.length} textures in ${TEX.path}. Pick one to preview, export or replace it.`)); return; }
  const t = TEX.items[TEX.sel];
  const big = el('div', { class: 'big' }, el('img', { src: TEX.thumbs[t.i] || '' }));
  box.append(el('h2', {}, t.name), big,
    el('dl', {}, el('dt', {}, 'Size'), el('dd', {}, `${t.w} × ${t.h}`), el('dt', {}, 'Format'), el('dd', {}, fmtName(t.fmt)),
      el('dt', {}, 'Mip levels'), el('dd', {}, t.mips), el('dt', {}, 'Source path'), el('dd', {}, t.full),
      ...(t.arc ? [el('dt', {}, 'Archive'), el('dd', {}, t.arc)] : [])),
    el('div', { class: 'row gap', style: 'margin-top:10px' },
      el('button', { onclick: async () => { const r = await call('tex_export', TEX.path, t.i); if (!r.cancelled) toast('Saved ' + r.saved); } }, 'Export PNG…'),
      el('button', { class: 'primary', onclick: () => importTex(t.i) }, 'Replace with image…')),
    el('p', { class: 'hint' }, `A replacement image is resized to ${t.w}×${t.h} if needed, reduced to the texture's ${t.fmt === 'T8' ? '256' : t.fmt === 'T4' ? '16' : 'full'} colours, and its mip levels are rebuilt. The archive keeps its size, so nothing else in the level moves. Transparency is kept.`));
  const r = await call('tex_image', TEX.path, t.i);
  big.querySelector('img').src = r.png;
}
function fmtName(f) { return { T8: '8-bit paletted (256 colours)', T4: '4-bit paletted (16 colours)', CT32: '32-bit RGBA', CT16: '16-bit RGBA' }[f] || f; }
async function importTex(i) {
  // the game keeps a copy of many textures in every level (the Interceptor's, the sky's,
  // in story and 2-player archives): a level draws its own copy
  let everywhere = false;
  const c = await call('tex_copies', TEX.path, i);
  if (c && !c.error && c.copies.length > 1) {
    const where = [...new Set(c.copies.map(x => x.arc.split('/').pop().replace(/\.PCK$/i, '')))];
    everywhere = confirm(`${c.name} is in ${c.copies.length} archives: ${where.join(', ')}.

Each level (and the menus) draws its own copy, so replacing only this one changes it in this archive only.

OK = replace every copy
Cancel = only this one`);
  }
  const r = await call('tex_import', TEX.path, i, everywhere);
  if (!r || r.cancelled || r.error) return;
  const img = $(`#texGrid .tx[data-i="${i}"] img`); if (img) img.src = r.png;
  TEX.thumbs[i] = r.png; renderTexInfo(); refreshState();
  toast(everywhere ? `Texture replaced in ${r.archives.length} archives. Build the ISO to try it in game.` : 'Texture replaced. Build the ISO to try it in game.');
}

/* ================================================================ boot */
async function boot() {
  API = window.pywebview.api;
  $$('nav a').forEach(a => a.addEventListener('click', () => showPage(a.dataset.page)));
  $$('[data-browse]').forEach(b => b.addEventListener('click', async () => {
    const r = await call('browse', b.dataset.browse);
    if (r && r.error) return toast(r.error + ' (you can also type or paste the path into the box)', true);
    applyState(r);
  }));
  // the paths can also be typed or pasted (Enter or leaving the box saves)
  $$('[data-setting]').forEach(inp => inp.addEventListener('change', async () => {
    const r = await call('set_setting', inp.dataset.setting, inp.value);
    if (r && r.error) { toast(r.error, true); refreshState(); return; }
    applyState(r); toast('Saved');
  }));
  $('#btnRevertAll').addEventListener('click', async () => {
    if (!confirm('Revert every modded file to the original?')) return;
    applyState(await call('revert_all')); LV.data && loadLevel(); DMG.data && loadDamage(); TGT.data && loadTargets(); TEX.path && loadTexArchive(TEX.path);
  });
  $('#btnOpenWs').addEventListener('click', () => call('open_folder', 'workspace'));
  $('#btnModSave').addEventListener('click', async () => {
    const r = await call('mod_save', $('#modName').value.trim());
    if (r && r.path) { uiSound('FE_Confirm3'); toast(`Mod saved: ${r.files} files, ${(r.size / 1048576).toFixed(1)} MB → ${r.path}`); }
  });
  $('#btnModLoad').addEventListener('click', async () => {
    const p = await call('mod_pick');
    if (!p || !p.path) return;
    loadModFile(p.path, `${p.name || 'this mod'}${p.saved ? ' (saved ' + p.saved + ')' : ''}, ${p.files.length} files`);
  });
  renderModBackups();
  $('#btnOpenOut').addEventListener('click', () => call('open_folder', 'out'));
  $$('#btnBuild,#btnBuild2').forEach(b => b.addEventListener('click', build));
  $('#btnPlay').addEventListener('click', () => play('modded'));
  $('#btnPlayMod').addEventListener('click', () => play('modded'));
  $('#btnPlayOrig').addEventListener('click', () => play('original'));
  pageInit.levels = initLevels;
  pageInit.damage = async () => {
    $('#dmgSave').addEventListener('click', async () => { DMG.data = await call('damage_save', DMG.rows); DMG.rows = DMG.data.rows.map(r => ({ ...r, values: [...r.values] })); renderDamage(); refreshState(); toast('Damage table saved'); });
    $('#dmgRevert').addEventListener('click', async () => { applyState(await call('revert', 'DATA/DAMAGE.TXT')); loadDamage(); toast('Damage table reverted'); });
    await loadDamage();
  };
  pageInit.targets = async () => {
    $('#tgtSearch').addEventListener('input', renderTgtList);
    $('#tgtSave').addEventListener('click', async () => { await call('targets_save', TGT.data.blocks); await loadTargets(); refreshState(); toast('Target types saved'); });
    $('#tgtRevert').addEventListener('click', async () => { applyState(await call('revert', 'DATA/TARGET.TXT')); loadTargets(); toast('Target types reverted'); });
    await loadTargets();
  };
  pageInit.textures = initTextures;
  pageInit.theme = renderThemePage;
  window.addEventListener('themechange', () => { if (LV.data) drawMap(); });
  window.addEventListener('beforeunload', e => { if (LV.dirty) { e.preventDefault(); e.returnValue = ''; } });
  await refreshState();
  const v = await API.version(); $('#ver').textContent = 'v' + v;
  const sp = API.start_page ? await API.start_page() : '';
  if (sp === 'levels3d') { showPage('levels'); setTimeout(() => $('#lvView button[data-v="3d"]').click(), 1500); }
  else if (sp && document.getElementById('page-' + sp)) setTimeout(() => showPage(sp), 800);
}
window.addEventListener('error', e => { try { API && API.log(`${e.message} @ ${e.filename}:${e.lineno}`); } catch (_) {} });

/* Home > Check for updates (updater.py, like the RDR Modding Studio's): the newest GitHub
   release against this app's version; on Yes the app downloads it, closes, puts the new
   version in place and opens again. The workspace (mods, settings) is kept. */
document.addEventListener('click', async e => {
  const btn = e.target.closest && e.target.closest('#btnCheckUpdate');
  if (!btn) return;
  const note = $('#updateNote');
  if (!API || !API.check_update) { note.textContent = 'Updating needs the Satcom app.'; return; }
  btn.disabled = true;
  note.textContent = 'Looking on GitHub…';
  let r;
  try { r = await API.check_update(); } catch (err) { r = { ok: false, error: String(err) }; }
  btn.disabled = false;
  if (!r || !r.ok) { note.textContent = (r && r.error) || 'GitHub could not be reached.'; return; }
  if (!r.newer) { note.textContent = `You have the newest version (${r.current}).`; return; }
  if (!r.has_download) { note.textContent = `Version ${r.latest} is out (you have ${r.current}), but it has no download yet.`; return; }
  note.textContent = `Version ${r.latest} is out - you have ${r.current}.`;
  const notes = (r.notes || '').split('\n').filter(l => l.trim()).slice(0, 12).join('\n');
  if (!r.can_update) {
    if (confirm(`Satcom ${r.latest} is out. You have ${r.current}.\n\n${notes ? notes + '\n\n' : ''}${r.why_not}\n\nOpen the download page?`)) API.open_release_page(r.url);
    return;
  }
  const mb = r.size ? ` (${(r.size / 1048576).toFixed(0)} MB)` : '';
  const unsaved = (typeof LV !== 'undefined' && LV.dirty) ? '\n\nThe level you have open has unsaved changes: save it first, or they are lost.' : '';
  if (!confirm(`Satcom ${r.latest} is out. You have ${r.current}.\n\n${notes ? notes + '\n\n' : ''}`
      + `Update now${mb}? Satcom downloads it, closes, puts the new version in place and opens again. `
      + `Your mods and settings are kept.${unsaved}`)) return;
  btn.disabled = true;
  note.textContent = 'Downloading…';
  const poll = setInterval(async () => {
    try {
      const p = await API.update_progress();
      if (p.stage === 'download' && p.total) note.textContent = `Downloading… ${Math.round(100 * p.done / p.total)}%`;
      else if (p.stage === 'unpack') note.textContent = 'Unpacking…';
      else if (p.stage === 'restart') note.textContent = 'Closing to update - Satcom opens again in a moment.';
    } catch (_) { /* closing */ }
  }, 400);
  let a;
  try { a = await API.apply_update(); } catch (err) { a = { ok: false, error: String(err) }; }
  if (!a || !a.ok) {
    clearInterval(poll);
    btn.disabled = false;
    note.textContent = (a && a.error) || 'The update failed. Nothing was changed.';
    return;
  }
  note.textContent = `Closing to update to ${a.version} - Satcom opens again in a moment.`;
});
window.addEventListener('unhandledrejection', e => { try { API && API.log('promise: ' + (e.reason && (e.reason.stack || e.reason.message) || e.reason)); } catch (_) {} });
// Start once the Python bridge is there. On Windows 'pywebviewready' fires after this
// script has run; on Linux (WebKitGTK / Qt) it can fire BEFORE, and then the listener
// never runs and no button works - so also check right away and keep polling.
let BOOTED = false;
function bridgeReady() {
  const a = window.pywebview && window.pywebview.api;
  return !!(a && typeof a.state === 'function');
}
function tryBoot() {
  if (BOOTED || !bridgeReady()) return BOOTED;
  BOOTED = true;
  boot().catch(e => {
    console.error(e);
    try { API && API.log('boot: ' + (e.stack || e.message || e)); } catch (_) {}
    toast('Start-up error: ' + (e.message || e), true);
  });
  return true;
}
window.addEventListener('pywebviewready', tryBoot);
if (!tryBoot()) {
  const t0 = Date.now();
  const poll = setInterval(() => {
    if (tryBoot()) { clearInterval(poll); return; }
    if (Date.now() - t0 > 15000) {
      clearInterval(poll);
      const t = document.getElementById('toast');
      if (t) { t.textContent = 'Satcom could not connect to its Python back end, so the buttons cannot work. Start it from a terminal to see the error (Linux: a pywebview GUI backend, GTK or Qt, must be installed).'; t.className = 'show err'; }
    }
  }, 100);
}
