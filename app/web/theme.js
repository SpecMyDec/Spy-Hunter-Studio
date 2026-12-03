/* Satcom - themes: every colour of the app is a CSS variable (style.css :root); a theme
   sets them, plus a headings font and a few effects. Kept in the workspace settings
   ('theme') and in localStorage, so the page starts in the right colours. */
'use strict';
const THEME_VARS = [
  ['Window', [['bg', 'Background'], ['bg2', 'Panels and bars'], ['bg3', 'Raised / hovered'], ['line', 'Borders'],
    ['ink', 'Text'], ['dim', 'Dim text'], ['title', 'Headings'], ['nav-ink', 'Menu text']]],
  ['Highlights', [['accent', 'Accent (active menu, changed fields)'], ['accent2', 'Selection, focused field, on buttons'],
    ['on-ink', 'Text on selected buttons'], ['primary', 'Main buttons (Build, Save)'], ['primary-line', 'Main button border'],
    ['primary-hover', 'Main button hovered'], ['primary-ink', 'Main button text'], ['hover-line', 'Hovered border'],
    ['rowsel', 'Selected list row'], ['chg-bg', 'Changed field background']]],
  ['Status', [['grn', 'OK'], ['red', 'Error'], ['warn', 'Warning'], ['danger-ink', 'Delete / revert buttons'], ['gold', 'Modded / badges']]],
  ['Map and viewers (HUD)', [['mapbg', 'Map background'], ['map-grid', 'Map grid'], ['map-road', 'Map road'], ['sel', 'Selection outline'],
    ['viewer-bg', 'Model viewer background'], ['check1', 'Texture checker 1'], ['check2', 'Texture checker 2'],
    ['zero-ink', 'Zero values in tables'], ['cellline', 'Table lines']]],
];
const THEME_PRESETS = {
  classic: { name: 'Classic', font: 'normal', upper: false, glow: false, grid: false, c: {
    bg: '#1e2124', bg2: '#252a2e', bg3: '#31373c', line: '#3d4449', ink: '#ccd2d7', dim: '#98a2a9', title: '#e4eaef', 'nav-ink': '#aab3ba',
    accent: '#e0955a', accent2: '#5b9dd9', 'on-ink': '#ffffff', primary: '#8a5530', 'primary-line': '#a8693d', 'primary-hover': '#9c6038',
    'primary-ink': '#ffffff', 'hover-line': '#5a636a', rowsel: '#3b4a58', 'chg-bg': '#3a2a1e',
    grn: '#6fbf7a', red: '#d9645a', warn: '#d9a94f', 'danger-ink': '#e8837a', gold: '#f2c46b',
    mapbg: '#15181a', 'map-grid': '#1f2427', 'map-road': '#4a5a8a', sel: '#ffe14a', 'viewer-bg': '#24282d',
    check1: '#2a2f33', check2: '#23272a', 'zero-ink': '#5d666d', cellline: '#2b3034' } },
  spyhunter: { name: 'Spy Hunter', font: 'wide', upper: true, glow: true, grid: true, c: {
    bg: '#030c1a', bg2: '#081d36', bg3: '#0f3360', line: '#1b5596', ink: '#d6dde6', dim: '#7389c2', title: '#3d9cf0', 'nav-ink': '#c3ccd6',
    accent: '#d8b400', accent2: '#2c86e0', 'on-ink': '#ffffff', primary: '#1858a8', 'primary-line': '#3d9cf0', 'primary-hover': '#2068c0',
    'primary-ink': '#ffffff', 'hover-line': '#3d9cf0', rowsel: '#14457e', 'chg-bg': '#2e2a08',
    grn: '#4fd0a0', red: '#e85a5a', warn: '#d8b400', 'danger-ink': '#ff8a8a', gold: '#d8b400',
    mapbg: '#020914', 'map-grid': '#0b2240', 'map-road': '#3d7fd0', sel: '#ffd400', 'viewer-bg': '#06152a',
    check1: '#0d2442', check2: '#081a32', 'zero-ink': '#3e5a86', cellline: '#0e2a4c' } },
  satcom: { name: 'Satcom', font: 'wide', upper: true, glow: true, grid: false, c: {
    bg: '#06120e', bg2: '#0b1f18', bg3: '#123326', line: '#1f5a43', ink: '#d2f2e2', dim: '#7fb59d', title: '#9effc8', 'nav-ink': '#bfe8d2',
    accent: '#5dffa8', accent2: '#2fbf7f', 'on-ink': '#04140d', primary: '#1d8a5a', 'primary-line': '#5dffa8', 'primary-hover': '#25a06a',
    'primary-ink': '#ffffff', 'hover-line': '#5dffa8', rowsel: '#17503a', 'chg-bg': '#16351f',
    grn: '#5dffa8', red: '#ff6b6b', warn: '#f0d060', 'danger-ink': '#ff8f8f', gold: '#e8e070',
    mapbg: '#030c08', 'map-grid': '#0c2419', 'map-road': '#2f9f6f', sel: '#f0ff60', 'viewer-bg': '#081a12',
    check1: '#10281d', check2: '#0b1f16', 'zero-ink': '#3f6b57', cellline: '#123326' } },
};
const THEME_KEY = 'satcom.theme';
let THEME = null;

function hexRgb(h) { const n = parseInt(String(h).slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
function rgba(h, a) { const [r, g, b] = hexRgb(h); return `rgba(${r},${g},${b},${a})`; }
function themeFull(t) {   // fill gaps (an older saved theme, a hand-made one) from its base preset
  const base = THEME_PRESETS[(t && t.base) || 'classic'] || THEME_PRESETS.classic;
  return { base: (t && t.base) || 'classic', name: (t && t.name) || base.name, font: (t && t.font) || base.font,
    upper: t && 'upper' in t ? !!t.upper : base.upper, glow: t && 'glow' in t ? !!t.glow : base.glow,
    grid: t && 'grid' in t ? !!t.grid : base.grid, custom: !!(t && t.custom), c: Object.assign({}, base.c, (t && t.c) || {}) };
}
function applyTheme(t, save) {
  t = themeFull(t);
  THEME = t;
  const st = document.documentElement.style, c = t.c;
  for (const [k, v] of Object.entries(c)) if (/^#[0-9a-f]{6}$/i.test(v)) st.setProperty('--' + k, v);
  // see-through shades follow their colour
  st.setProperty('--overlay', rgba(c.mapbg, 0.8)); st.setProperty('--overlay2', rgba(c.mapbg, 0.9));
  st.setProperty('--accent-soft', rgba(c.accent, 0.08)); st.setProperty('--accent2-soft', rgba(c.accent2, 0.22));
  st.setProperty('--gold-soft', rgba(c.gold, 0.18)); st.setProperty('--hilite', rgba(c.ink, 0.04));
  st.setProperty('--sel-soft', rgba(c.sel, 0.12)); st.setProperty('--title-glow', rgba(c.title, 0.55));
  st.setProperty('--grid-line', rgba(c.line, 0.18));
  st.setProperty('--head-font', t.font === 'wide' ? '"Michroma", "Eurostile Extended", var(--font)' : 'var(--font)');
  st.setProperty('--head-case', t.upper ? 'uppercase' : 'none');
  st.setProperty('--head-spacing', t.upper ? '.06em' : 'normal');
  const b = document.body;
  if (b) {
    b.classList.toggle('th-wide', t.font === 'wide'); b.classList.toggle('th-glow', t.glow); b.classList.toggle('th-grid', t.grid);
  }
  try { localStorage.setItem(THEME_KEY, JSON.stringify(t)); } catch (e) { /* storage off: settings still keep it */ }
  if (save && window.call) call('theme_set', t);
  window.dispatchEvent(new CustomEvent('themechange', { detail: t }));
}
/* a theme colour for canvas / three.js drawing */
function themeColor(k, fallback) {
  const v = getComputedStyle(document.documentElement).getPropertyValue('--' + k).trim();
  return v || fallback;
}
(function early() {     // before the first paint: the last theme this browser saw
  let t = null;
  try { t = JSON.parse(localStorage.getItem(THEME_KEY) || 'null'); } catch (e) { t = null; }
  if (t) applyTheme(t, false);
  document.addEventListener('DOMContentLoaded', () => applyTheme(THEME || t, false));
})();

/* the Theme page */
function renderThemePage() {
  const box = document.getElementById('themeBody'); if (!box) return;
  box.innerHTML = '';
  const t = themeFull(THEME);
  const card = (title, ...kids) => el('div', { class: 'card' }, el('h2', {}, title), ...kids);
  const pre = el('div', { class: 'thpresets' });
  for (const [k, p] of Object.entries(THEME_PRESETS)) {
    pre.append(el('button', { class: 'thpreset' + (t.base === k && !t.custom ? ' on' : ''), onclick: () => { applyTheme(Object.assign({ base: k }, JSON.parse(JSON.stringify(p))), true); renderThemePage(); } },
      el('span', { class: 'sw' }, ...['bg', 'bg2', 'title', 'accent', 'accent2', 'gold'].map(c => el('i', { style: `background:${p.c[c]}` }))),
      el('span', { class: 'nm' }, p.name)));
  }
  // themes saved under a name (workspace settings 'themes_saved')
  const saved = (typeof STATE !== 'undefined' && STATE && STATE.settings.themes_saved) || {};
  const mine = el('div', { class: 'thpresets' });
  for (const [nm, st] of Object.entries(saved)) {
    const f = themeFull(st);
    mine.append(el('div', { style: 'position:relative' },
      el('button', { class: 'thpreset' + (t.name === nm && t.custom ? ' on' : ''), onclick: () => { applyTheme(Object.assign({}, st, { custom: true }), true); renderThemePage(); } },
        el('span', { class: 'sw' }, ...['bg', 'bg2', 'title', 'accent', 'accent2', 'gold'].map(c => el('i', { style: `background:${f.c[c]}` }))),
        el('span', { class: 'nm' }, nm)),
      el('button', { class: 'x', title: 'Delete this saved theme', style: 'position:absolute;top:2px;right:2px;padding:0 6px',
        onclick: async () => { if (!confirm(`Delete the saved theme "${nm}"?`)) return; const r = await call('theme_delete', nm); STATE.settings.themes_saved = r.saved; renderThemePage(); } }, '×')));
  }
  const nameIn = el('input', { placeholder: 'Theme name', value: t.custom && t.name ? t.name : '', style: 'width:220px' });
  const saveRow = el('div', { class: 'row gap', style: 'margin-top:10px' }, nameIn,
    el('button', { class: 'primary', onclick: async () => {
      const nm = nameIn.value.trim(); if (!nm) return toast('Type a name for the theme', true);
      if (saved[nm] && !confirm(`Replace the saved theme "${nm}"?`)) return;
      const cur = Object.assign(themeFull(THEME), { name: nm, custom: true });
      const r = await call('theme_save', nm, cur); STATE.settings.themes_saved = r.saved;
      applyTheme(cur, true); renderThemePage(); toast(`Theme "${nm}" saved`);
    } }, 'Save theme'),
    el('button', { title: 'Save the current theme as a .satheme file', onclick: async () => { const r = await call('theme_export', Object.assign(themeFull(THEME), { name: nameIn.value.trim() || themeFull(THEME).name })); if (r && r.path) toast('Theme file saved: ' + r.path); } }, 'Save to file…'),
    el('button', { title: 'Load a .satheme file', onclick: async () => { const r = await call('theme_import'); if (r && r.theme) { applyTheme(Object.assign(r.theme, { custom: true }), true); renderThemePage(); toast(`Theme "${r.theme.name}" loaded; Save theme keeps it in the list`); } } }, 'Load from file…'));
  box.append(card('Presets', el('p', { class: 'dim' }, 'Pick a starting point, then change any colour below. Changes apply at once and the current theme is kept for next time. Save theme keeps it under a name so you can switch back to it.'), pre,
    Object.keys(saved).length ? el('div', { class: 'dim small', style: 'margin:12px 0 4px' }, 'Your saved themes') : null, Object.keys(saved).length ? mine : null, saveRow));
  const opt = (label, input) => el('label', { class: 'row gap', style: 'margin:4px 0' }, input, label);
  const set = (f) => { const n = themeFull(THEME); f(n); n.custom = true; applyTheme(n, true); };
  const fontSel = el('select', {}, el('option', { value: 'normal' }, 'Normal'), el('option', { value: 'wide' }, 'Wide (Michroma, like the game’s menus)'));
  fontSel.value = t.font; fontSel.addEventListener('change', () => set(n => { n.font = fontSel.value; }));
  const chk = (key, label) => { const c = el('input', { type: 'checkbox' }); c.checked = !!t[key]; c.addEventListener('change', () => set(n => { n[key] = c.checked; })); return opt(label, c); };
  box.append(card('Style',
    el('label', { class: 'row gap' }, 'Headings and menu font', fontSel),
    chk('upper', 'Headings and menu in capitals'), chk('glow', 'Glowing headings'), chk('grid', 'Grid behind the pages')));
  for (const [group, vars] of THEME_VARS) {
    const g = el('div', { class: 'thgrid' });
    for (const [k, label] of vars) {
      const inp = el('input', { type: 'color', value: t.c[k] || '#000000' });
      inp.addEventListener('input', () => set(n => { n.c[k] = inp.value; }));
      g.append(el('label', {}, inp, el('span', { class: 'thname' }, label)));
    }
    box.append(card(group, g));
  }
  const io = el('textarea', { rows: 3, style: 'width:100%;font-family:var(--mono);font-size:11px', spellcheck: 'false' });
  io.value = JSON.stringify(themeFull(THEME));
  box.append(card('Share a theme',
    el('p', { class: 'dim' }, 'Copy this text to give your theme to someone; paste one here and press Use to load it.'), io,
    el('div', { class: 'row gap', style: 'margin-top:6px' },
      el('button', { onclick: () => { try { applyTheme(JSON.parse(io.value), true); renderThemePage(); toast('Theme loaded'); } catch (e) { toast('That is not a theme', true); } } }, 'Use'),
      el('button', { onclick: () => { applyTheme({ base: 'classic' }, true); renderThemePage(); } }, 'Back to Classic'))));
}
