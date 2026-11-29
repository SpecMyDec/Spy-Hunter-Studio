'use strict';
/* Audio page: every sound in DATA/AUDIO.MPK, organised, playable, exportable, replaceable. */

const AU = { items: [], port: 0, sel: -1, section: 'All', open: new Set(['Music']), q: '' };
const SECTION_ORDER = ['Music', 'Voice', 'Sound effects'];

function fmtSec(s) {
  if (s >= 60) return `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;
  return s.toFixed(s < 10 ? 2 : 1) + ' s';
}
function fmtSize(b) { return b >= 1048576 ? (b / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1024)) + ' KB'; }
function fmtKind(it) {
  return (it.kind === 'vag' ? 'PS-ADPCM (VAG)' : 'Paradigm MC3') + ` · ${it.rate / 1000} kHz · ${it.channels === 2 ? 'stereo' : 'mono'}`;
}

async function loadAudio() {
  $('#auList').innerHTML = '<p class="dim pad">Reading AUDIO.MPK…</p>';
  const r = await call('audio_list');
  AU.items = r.items; AU.port = r.port;
  renderAudioList();
  if (AU.sel >= 0) renderAudioInfo();
}

function audioUrl(i, src) { return `http://127.0.0.1:${AU.port}/sound/${i}.wav?src=${src}&t=${Date.now()}`; }

function renderAudioList() {
  const list = $('#auList'); list.innerHTML = '';
  const q = AU.q.toLowerCase();
  const tree = {};
  for (const it of AU.items) {
    if (AU.section !== 'All' && it.section !== AU.section) continue;
    if (q && !(it.label + ' ' + it.group + ' ' + it.name).toLowerCase().includes(q)) continue;
    ((tree[it.section] ||= {})[it.group] ||= []).push(it);
  }
  const nmod = AU.items.filter(x => x.modded).length;
  $('#auCount').textContent = `${AU.items.length} sounds${nmod ? ` · ${nmod} replaced` : ''}`;
  const secs = Object.keys(tree).sort((a, b) => (SECTION_ORDER.indexOf(a) + 9) % 9 - (SECTION_ORDER.indexOf(b) + 9) % 9);
  if (!secs.length) list.append(el('p', { class: 'dim pad' }, 'Nothing matches.'));
  for (const sec of secs) {
    list.append(el('div', { class: 'ausec' }, sec));
    for (const grp of Object.keys(tree[sec]).sort()) {
      const items = tree[sec][grp].sort((a, b) => a.label.localeCompare(b.label));
      const key = sec + '/' + grp;
      const open = q || AU.open.has(key) || sec === 'Music';
      const nm = items.filter(x => x.modded).length;
      const head = el('div', { class: 'augrp' + (open ? ' open' : ''), onclick: () => { AU.open.has(key) ? AU.open.delete(key) : AU.open.add(key); renderAudioList(); } },
        el('span', { class: 'tw' }, open ? '▾' : '▸'), el('span', { class: 'grow' }, sec === 'Music' ? 'Tracks' : grp),
        nm ? el('span', { class: 'badge' }, `${nm} replaced`) : null, el('span', { class: 'dim' }, String(items.length)));
      if (sec !== 'Music') list.append(head);
      if (!open && sec !== 'Music') continue;
      for (const it of items) {
        const row = el('div', { class: 'aurow' + (it.i === AU.sel ? ' sel' : '') + (it.modded ? ' modded' : ''),
          onclick: () => { AU.sel = it.i; renderAudioList(); renderAudioInfo(); } },
          el('button', { class: 'play', title: 'Play', onclick: ev => { ev.stopPropagation(); AU.sel = it.i; renderAudioList(); renderAudioInfo(true); } }, '▶'),
          el('span', { class: 'grow' }, it.label),
          it.modded ? el('span', { class: 'badge' }, 'replaced') : null,
          el('span', { class: 'dim small' }, fmtSec(it.seconds)));
        list.append(row);
      }
    }
  }
}

function renderAudioInfo(autoplay = false) {
  const it = AU.items.find(x => x.i === AU.sel);
  const box = $('#auInfo'); box.innerHTML = '';
  if (!it) { box.append(el('p', { class: 'dim' }, 'Pick a sound.')); return; }
  const player = el('audio', { controls: true, preload: 'auto', src: audioUrl(it.i, 'mod'), class: 'auplayer' });
  if (autoplay) player.autoplay = true;
  const grown = it.size > it.orig_size * 1.02;
  box.append(...[
    el('h3', {}, it.label),
    el('div', { class: 'dim small mono' }, it.name),
    el('div', { class: 'kv' },
      el('span', {}, 'Group'), el('span', {}, `${it.section} › ${it.group}`),
      el('span', {}, 'Format'), el('span', {}, fmtKind(it)),
      el('span', {}, 'Length'), el('span', {}, fmtSec(it.seconds) + (it.modded ? `  (original ${fmtSec(it.orig_seconds)})` : '')),
      el('span', {}, 'Size'), el('span', {}, fmtSize(it.size) + (it.modded ? `  (original ${fmtSize(it.orig_size)})` : ''))),
    player,
    it.modded ? el('div', { class: 'row' },
      el('button', { onclick: () => { player.src = audioUrl(it.i, 'orig'); player.play(); } }, 'Play original'),
      el('button', { onclick: () => { player.src = audioUrl(it.i, 'mod'); player.play(); } }, 'Play replacement')) : null,
    el('div', { class: 'row' },
      el('button', { onclick: async () => { const r = await call('audio_export', it.i); if (r.saved) toast('Saved ' + r.saved); } }, 'Export WAV…'),
      el('button', { class: 'primary', onclick: () => replaceSound(it) }, 'Replace from WAV…'),
      it.modded ? el('button', { class: 'danger', onclick: async () => { await call('audio_revert', it.i); toast('Original sound restored'); loadAudio(); } }, 'Revert') : null),
    el('p', { class: 'dim small' }, it.kind === 'vag'
      ? `Any WAV works: it is converted to ${it.rate / 1000} kHz mono PS-ADPCM, the format this effect already uses. Sound effects sit in the PS2's 2 MB sound memory, so keep replacements close to the original length.`
      : `Any WAV works: it is converted to ${it.rate / 1000} kHz ${it.channels === 2 ? 'stereo' : 'mono'} MC3. ${it.section === 'Music' ? 'Music streams from the disc, so a track can be any length.' : 'Voice lines stream from the disc.'}`),
    grown && it.kind === 'vag' ? el('p', { class: 'warn small' }, `This replacement is ${fmtSize(it.size - it.orig_size)} bigger than the original effect.`) : null,
    el('p', { class: 'dim small' }, 'Replaced sounds are packed into DATA/AUDIO.MPK when you build the ISO.')].filter(Boolean));
}

async function replaceSound(it) {
  const r = await call('audio_import', it.i);
  if (r.cancelled) return;
  toast(`Replaced (${fmtSec(r.seconds)}, was ${fmtSec(r.orig_seconds)})`);
  await loadAudio();
  renderAudioInfo(true);
}

function initAudioPage() {
  $('#auSearch').addEventListener('input', e => { AU.q = e.target.value; renderAudioList(); });
  $$('#auSections button').forEach(b => b.addEventListener('click', () => {
    AU.section = b.dataset.sec; $$('#auSections button').forEach(x => x.classList.toggle('on', x === b)); renderAudioList();
  }));
  $('#auExportAll').addEventListener('click', async () => {
    toast('Exporting every sound as WAV… (this takes a little while)');
    const r = await call('audio_export_all');
    if (r.saved) toast(`Exported ${r.count} sounds to ${r.saved}`);
  });
  loadAudio();
}
pageInit.audio = initAudioPage;
