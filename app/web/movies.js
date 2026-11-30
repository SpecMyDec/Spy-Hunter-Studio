'use strict';
/* Movies page: the disc's FMVs (MOVIES/*.PSS). Watch (converted to MP4 for the page),
   export as MP4, replace from any video file, revert. */

const MV = { items: [], sel: null, ffmpeg: true, kbps: 4500, keepAudio: false, busy: false };

const mb = n => (n / 1048576).toFixed(1) + ' MB';

async function loadMovies() {
  $('#mvList').innerHTML = '<p class="dim pad">Reading the movies…</p>';
  const r = await call('movies_list');
  if (!r || r.error) { $('#mvList').innerHTML = '<p class="dim pad">Could not read the movies.</p>'; return; }
  MV.items = r.items; MV.ffmpeg = r.ffmpeg;
  renderMovies();
  if (MV.sel) renderMovieInfo();
}

function renderMovies() {
  const g = $('#mvList'); g.innerHTML = '';
  let last = null;
  for (const it of MV.items) {
    const grp = it.kind === 'ipu' ? 'Menus' : /^SPY_(PG|GE|FR|KW|VE|PA|ENG|ME1)/.test(it.name) ? 'Mission briefings'
      : /^(M_LOGO|PEILOGO|INTRO|SPY_DEMO)$/.test(it.name) ? 'Start-up' : /^(SPY_ME2|SPY_ME2B|SPY_CRE)$/.test(it.name) ? 'Ending' : 'Extras';
    if (grp !== last) { g.append(el('div', { class: 'dim small', style: 'margin:8px 2px 2px;text-transform:uppercase;letter-spacing:.04em' }, grp)); last = grp; }
    g.append(el('div', { class: 'mvrow' + (MV.sel === it.name ? ' sel' : ''), onclick: () => { MV.sel = it.name; renderMovies(); renderMovieInfo(); } },
      el('b', { class: 'grow' }, it.label),
      it.modded ? el('span', { class: 'badge' }, 'replaced') : null,
      el('span', { class: 'dim small mono' }, `${it.name} · ${mb(it.size)}`)));
  }
}

async function renderMovieInfo() {
  const it = MV.items.find(x => x.name === MV.sel);
  const box = $('#mvInfo'); box.innerHTML = '';
  if (!it) { box.append(el('p', { class: 'dim' }, 'Pick a movie.')); return; }
  const vid = el('video', { class: 'mvvideo', controls: true, preload: 'auto' });
  const status = el('p', { class: 'dim small' }, MV.ffmpeg ? 'Preparing the preview…' : 'ffmpeg was not found, so movies cannot be previewed or replaced.');
  const meta = el('div', { class: 'dim small mono' }, `${it.path} · ${mb(it.size)}` + (it.modded ? ` (disc: ${mb(it.orig_size)})` : ''));
  const q = el('select', {},
    el('option', { value: '3000' }, 'Smaller (3 Mbit/s)'), el('option', { value: '4500' }, 'Normal (4.5 Mbit/s)'),
    el('option', { value: '6000' }, 'Sharper (6 Mbit/s)'), el('option', { value: '8000' }, 'Best (8 Mbit/s)'));
  q.value = String(MV.kbps); q.onchange = () => { MV.kbps = +q.value; };
  const keep = el('input', { type: 'checkbox' }); keep.checked = MV.keepAudio; keep.onchange = () => { MV.keepAudio = keep.checked; };
  box.append(
    el('h3', {}, it.label),
    el('div', { class: 'dim small' }, it.when),
    meta, vid, status,
    el('div', { class: 'row' },
      el('button', { disabled: !MV.ffmpeg, onclick: async () => { toast('Converting to MP4…'); const r = await call('movie_export', it.name); if (r && r.saved) toast('Saved ' + r.saved); } }, 'Export MP4…'),
      el('button', { class: 'primary', disabled: !MV.ffmpeg, onclick: () => replaceMovie(it) }, 'Replace from video…'),
      it.modded ? el('button', { class: 'danger', onclick: async () => { await call('movie_revert', it.name); toast('Original restored'); await loadMovies(); refreshState(); } }, 'Revert') : null),
    el('div', { class: 'row', style: 'margin-top:8px' }, el('label', { class: 'small dim' }, 'Quality '), q),
    it.kind === 'ipu' ? null : el('label', { class: 'chk', title: 'The new picture with the movie’s original sound (or when your video has no sound)' }, keep, 'Keep the original sound'),
    el('p', { class: 'dim small' }, it.kind === 'ipu'
      ? 'Any video file. The menu background is an IPU movie: still pictures only (no sound), fitted into 640 × 448 with black bars keeping its shape, 30 frames a second, played in a loop. Each frame is a full picture, so keep it short (the original is 7 seconds, 6 MB).'
      : 'Any video file (MP4, MKV, MOV, AVI, WebM…). It is fitted into 640 × 480 with black bars keeping its shape, played at 30 frames a second, with 48 kHz stereo sound, the way the game’s own movies are made. A longer or sharper movie makes the file bigger; the disc is rebuilt around it.'),
  );
  if (!MV.ffmpeg) return;
  const r = await call('movie_preview', it.name);
  if (MV.sel !== it.name) return;
  if (!r || r.error) { status.textContent = 'No preview: ' + ((r && r.error) || 'failed'); return; }
  vid.src = r.url;
  const inf = await call('movie_info', it.name);
  if (inf && !inf.error && MV.sel === it.name)
    status.textContent = it.kind === 'ipu' ? `${inf.width} × ${inf.height}, ${inf.frames} frames, ${inf.seconds} s at 30 frames a second, loops`
      : `${inf.width} × ${inf.height}, ${inf.seconds} s, ${(inf.bitrate / 1e6).toFixed(1)} Mbit/s video` +
      (inf.audio ? `, ${inf.audio.rate / 1000} kHz ${inf.audio.channels === 2 ? 'stereo' : 'mono'} sound` : ', no sound');
}

async function replaceMovie(it) {
  if (MV.busy) return;
  MV.busy = true;
  toast('Encoding the movie… (a long video takes a while)');
  try {
    const r = await call('movie_replace', it.name, MV.keepAudio, MV.kbps);
    if (!r || r.cancelled || r.error) return;
    toast(`Replaced: ${r.info.seconds} s, ${mb(r.info.bytes)}`);
    await loadMovies(); refreshState();
  } finally { MV.busy = false; }
}

pageInit.movies = loadMovies;
