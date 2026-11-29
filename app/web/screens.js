'use strict';
/* Screens page: full-screen pictures (loading screens, menu loading, title, legal). */

const SC = { items: [], sel: null };

async function loadScreens() {
  $('#scGrid').innerHTML = '<p class="dim pad">Reading the screens…</p>';
  SC.items = (await call('screens_list')).items;
  renderScreens();
  if (SC.sel) renderScreenInfo();
}

function scKey(it) { return it.path + '#' + it.index; }

function renderScreens() {
  const g = $('#scGrid'); g.innerHTML = '';
  for (const it of SC.items) {
    g.append(el('div', { class: 'sccard' + (SC.sel === scKey(it) ? ' sel' : ''), onclick: () => { SC.sel = scKey(it); renderScreens(); renderScreenInfo(); } },
      el('img', { src: it.thumb }),
      el('div', { class: 'row', style: 'margin:4px 0 0;align-items:center' },
        el('b', { class: 'grow' }, it.label), it.modded ? el('span', { class: 'badge' }, 'replaced') : null),
      el('div', { class: 'dim small mono' }, `${it.path}${it.path.endsWith('.PCK') ? ' · ' + it.name : ''}`)));
  }
}

async function renderScreenInfo() {
  const it = SC.items.find(x => scKey(x) === SC.sel);
  const box = $('#scInfo'); box.innerHTML = '';
  if (!it) { box.append(el('p', { class: 'dim' }, 'Pick a screen.')); return; }
  const mode = el('select', {}, el('option', { value: 'fill' }, 'Fill the screen (crop the edges)'),
    el('option', { value: 'fit' }, 'Fit inside (black bars)'), el('option', { value: 'stretch' }, 'Stretch to 640 × 448'));
  const img = el('img', { class: 'scbig', src: it.thumb });
  box.append(...[
    el('h3', {}, it.label),
    el('div', { class: 'dim small mono' }, `${it.path} · ${it.name} · 640 × 448`),
    img,
    el('div', { class: 'row' },
      el('button', { onclick: async () => { const r = await call('screen_export', it.path, it.index); if (r.saved) toast('Saved ' + r.saved); } }, 'Export PNG…'),
      el('button', { class: 'primary', onclick: async () => {
        const r = await call('screen_import', it.path, it.index, mode.value);
        if (r.cancelled) return;
        toast(r.levels ? `Replaced. The picture was too detailed for the game's limit, so it uses ${r.levels} shades per colour.` : 'Replaced');
        await loadScreens(); refreshState();
      } }, 'Replace from image…'),
      it.modded ? el('button', { class: 'danger', onclick: async () => {
        if (it.path.endsWith('.PCK') && !confirm('This reverts the whole ' + it.path + ' (both startup screens and any texture changes in it). Continue?')) return;
        await call('screen_revert', it.path); toast('Original restored'); await loadScreens(); refreshState();
      } }, 'Revert') : null),
    el('label', { class: 'small dim' }, 'When the picture is not 640 × 448'), mode,
    el('p', { class: 'dim small' }, 'Any PNG, JPG or BMP. The PS2 shows 640 × 448 on a 4:3 screen, so a 4:3 picture fills it without cropping. The game draws its own text (location, tips, "Loading") over the loading screens.'),
    el('p', { class: 'dim small' }, 'Pictures are stored run-length compressed. Very detailed photos are reduced to fewer shades so the file stays within the biggest screen the game already loads.'),
  ].filter(Boolean));
  const r = await call('screen_image', it.path, it.index);
  img.src = r.url;
}

pageInit.screens = loadScreens;
