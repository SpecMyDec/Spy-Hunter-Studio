'use strict';
/* Mission Text page: titles, briefings and objectives inside the game program, plus a search of all its text. */

const TX = { missions: [], sel: 0, enOnly: true, edits: new Map(), search: null };

async function loadText() {
  const r = await call('text_missions');
  TX.missions = r.missions; TX.edits.clear();
  renderTextList(); renderTextEdit();
}

function renderTextList() {
  const box = $('#txList'); box.innerHTML = '';
  TX.missions.forEach((m, k) => box.append(el('div', {
    class: 'aurow' + (k === TX.sel && !TX.search ? ' sel' : ''),
    onclick: () => { TX.sel = k; TX.search = null; $('#txSearch').value = ''; renderTextList(); renderTextEdit(); },
  }, el('span', { class: 'dim mono' }, m.number), el('span', { class: 'grow' }, m.name))));
}

function lineRow(l) {
  const cur = TX.edits.has(l.text) ? TX.edits.get(l.text) : l.text;
  const inp = el('input', { value: cur, maxlength: l.room, class: 'txin' + (cur !== l.text ? ' changed' : '') });
  const cnt = el('span', { class: 'dim small mono' }, `${cur.length}/${l.room}`);
  inp.oninput = () => {
    const v = inp.value;
    if (v === l.text) TX.edits.delete(l.text); else TX.edits.set(l.text, v);
    inp.classList.toggle('changed', v !== l.text);
    cnt.textContent = `${v.length}/${l.room}`;
    updateTextDirty();
  };
  return el('div', { class: 'txrow' + (l.title ? ' title' : '') },
    el('span', { class: 'badge lang ' + (l.lang || 'xx') }, (l.lang || '?').toUpperCase()), inp, cnt);
}

function renderTextEdit() {
  const box = $('#txEdit'); box.innerHTML = '';
  if (TX.search) {
    box.append(el('h3', {}, `Search: "${TX.search.q}"`),
      el('p', { class: 'dim small' }, `${TX.search.items.length} matching strings. A change is written to every copy of that text in the program.`));
    for (const it of TX.search.items) box.append(lineRow({ text: it.text, room: it.room, lang: '', title: false }));
    if (!TX.search.items.length) box.append(el('p', { class: 'dim' }, 'Nothing found.'));
    updateTextDirty();
    return;
  }
  const m = TX.missions[TX.sel]; if (!m) return;
  const lines = m.lines.filter(l => !TX.enOnly || l.lang === 'en' || l.lang === '');
  box.append(el('h3', {}, `Mission ${m.number}: ${m.name}`),
    el('p', { class: 'dim small' }, 'Title words first, then the briefing and objective lines, in the order the game stores them (each English line is usually followed by its Spanish, French, Italian and German versions; the language tag is a guess). Each line can hold up to the number shown: the game finds every line by its address, so a line cannot grow past its space.'));
  let shownTitle = false, shownBody = false;
  for (const l of lines) {
    if (l.title && !shownTitle) { box.append(el('div', { class: 'lhead' }, 'Title')); shownTitle = true; }
    if (!l.title && !shownBody) { box.append(el('div', { class: 'lhead' }, 'Briefing and objectives')); shownBody = true; }
    box.append(lineRow(l));
  }
  updateTextDirty();
}

function updateTextDirty() {
  $('#txDirty').textContent = TX.edits.size ? `${TX.edits.size} unsaved change${TX.edits.size > 1 ? 's' : ''}` : '';
}

async function saveText() {
  if (!TX.edits.size) return toast('Nothing to save');
  const r = await call('text_save', [...TX.edits.entries()]);
  toast(`Saved ${r.changed} line${r.changed === 1 ? '' : 's'} into the game program`);
  await loadText();
  refreshState();
}

function initTextPage() {
  $('#txEnOnly').addEventListener('change', e => { TX.enOnly = e.target.checked; renderTextEdit(); });
  $('#txSave').addEventListener('click', saveText);
  $('#txRevert').addEventListener('click', async () => {
    if (!confirm('Restore all of the original game text?')) return;
    await call('text_revert'); toast('Original text restored'); loadText(); refreshState();
  });
  let t = null;
  $('#txSearch').addEventListener('input', e => {
    clearTimeout(t);
    const q = e.target.value;
    t = setTimeout(async () => {
      if (q.trim().length < 2) { TX.search = null; renderTextList(); renderTextEdit(); return; }
      const r = await call('text_search', q);
      TX.search = { q, items: r.items };
      renderTextList(); renderTextEdit();
    }, 300);
  });
  loadText();
}
pageInit.text = initTextPage;
