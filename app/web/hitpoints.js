'use strict';
/* Hit Points page: the vehicle/character table and the target / plane constants inside the game program. */

const HP = { data: null, veh: new Map(), cons: new Map(), q: '' };

async function loadHp() {
  HP.data = await call('hp_load');
  HP.veh.clear(); HP.cons.clear();
  renderHp();
}

function hpInput(value, orig, onset, step = 1) {
  const inp = el('input', { type: 'number', min: 1, max: 999999, step, value, class: 'hpin' + (value !== orig ? ' changed' : '') });
  inp.oninput = () => {
    const v = +inp.value;
    onset(v);
    inp.classList.toggle('changed', v !== orig);
    updateHpDirty();
  };
  return inp;
}

function renderHp() {
  const box = $('#hpBody'); box.innerHTML = '';
  if (!HP.data) return;
  const q = HP.q.toLowerCase();
  box.append(el('div', { class: 'lhead' }, 'Targets and aircraft'));
  const ct = el('div', { class: 'hpgrid' });
  for (const c of HP.data.constants) {
    const cur = HP.cons.has(c.addr) ? HP.cons.get(c.addr) : c.value;
    ct.append(el('span', {}, c.label), hpInput(cur, c.value, v => HP.cons.set(c.addr, v)),
      el('span', { class: 'dim small' }, `original ${c.orig}`));
  }
  box.append(ct, el('p', { class: 'dim small' }, 'Which targets are SMALL, LARGE or INDESTRUCTIBLE is set per target on the Target Types page. These two values are numbers in the game code, so they are kept to whole numbers the code can hold exactly (any whole number up to 256, and many above).'));
  const groups = {};
  for (const v of HP.data.vehicles) {
    if (q && !(v.name + ' ' + v.model).toLowerCase().includes(q)) continue;
    (groups[v.group] ||= []).push(v);
  }
  const order = ['Enemy vehicles', 'Bosses', 'Structures, soldiers and ground targets', 'IES support (weapons van / boat)', 'Traffic and civilians'];
  for (const g of order) {
    if (!groups[g]) continue;
    box.append(el('div', { class: 'lhead' }, g));
    const grid = el('div', { class: 'hpgrid' });
    for (const v of groups[g]) {
      const cur = HP.veh.has(v.index) ? HP.veh.get(v.index) : v.hp;
      grid.append(el('span', { title: v.model }, v.name.replace(/_/g, ' '), el('span', { class: 'dim small' }, '  ' + v.model)),
        hpInput(cur, v.hp, val => HP.veh.set(v.index, val)),
        el('span', { class: 'dim small' }, v.hp !== v.orig ? `original ${v.orig}` : ''));
    }
    box.append(grid);
  }
  updateHpDirty();
}

function updateHpDirty() {
  const n = [...HP.veh.entries()].filter(([k, v]) => HP.data.vehicles[k].hp !== v).length +
    [...HP.cons.entries()].filter(([a, v]) => HP.data.constants.find(c => c.addr === a).value !== v).length;
  $('#hpDirty').textContent = n ? `${n} unsaved change${n > 1 ? 's' : ''}` : '';
}

function initHpPage() {
  $('#hpSearch').addEventListener('input', e => { HP.q = e.target.value; renderHp(); });
  $('#hpSave').addEventListener('click', async () => {
    for (const [k, v] of HP.veh) if (!(v >= 1)) return toast('Hit points must be 1 or more', true);
    await call('hp_save', Object.fromEntries(HP.veh), Object.fromEntries(HP.cons));
    toast('Hit points saved into the game program');
    await loadHp(); refreshState();
  });
  $('#hpReset').addEventListener('click', async () => {
    if (!confirm('Put back all original hit points? (Text edits stay.)')) return;
    await call('hp_reset'); toast('Original hit points restored'); await loadHp(); refreshState();
  });
  loadHp();
}
pageInit.hitpoints = initHpPage;
