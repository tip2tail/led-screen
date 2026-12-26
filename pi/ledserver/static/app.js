'use strict';
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
let state = null, editing = false, filled = false, viewerStarted = false;

async function api(method, path, body, raw, timeout) {
  // redirect 'manual': the API never redirects, so one is Cloudflare Access asking for a new sign-in
  const opts = { method, headers: { 'X-LED': '1' }, credentials: 'same-origin', redirect: 'manual' };
  if (timeout) opts.signal = AbortSignal.timeout(timeout);
  if (raw) { opts.body = raw; opts.headers['Content-Type'] = 'application/octet-stream'; }
  else if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path, opts);
  if (r.type === 'opaqueredirect') throw Object.assign(new Error('Sign-in has expired'), { expired: true });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.error || r.statusText), { status: r.status, data });
  return data;
}

// ---- helpers for the settings forms (data-k="a.b.c") ------------------------
const getK = (o, k) => k.split('.').reduce((x, p) => x?.[p], o);
function setK(o, k, v) { const ps = k.split('.'); let x = o; for (const p of ps.slice(0, -1)) x = x[p] ??= {}; x[ps.at(-1)] = v; }
function fillForm(form, s) {
  for (const el of form.querySelectorAll('[data-k]')) {
    const v = getK(s, el.dataset.k);
    if (el.type === 'checkbox') el.checked = !!v; else el.value = v ?? '';
  }
}
function readForm(form) {
  const out = {};
  for (const el of form.querySelectorAll('[data-k]')) {
    const v = el.type === 'checkbox' ? el.checked : el.type === 'number' ? Number(el.value) : el.value;
    setK(out, el.dataset.k, v);
  }
  return out;
}
function flash(form, text) { const s = form.querySelector('.savebar .saved') || form.querySelector('.saved'); if (s) { s.textContent = text; setTimeout(() => s.textContent = '', 3000); } }

// On a phone the row tables stack: each cell shows its column name (CSS ::before)
function labelCells(tr) {
  const heads = [...tr.closest('table').tHead.rows[0].cells].map(th => th.textContent);
  [...tr.cells].forEach((td, i) => { if (heads[i]) td.dataset.label = heads[i]; });
}
// ---- bins table ----------------------------------------------------------
function binRow(b = { name: '', color: '#2e7d32', first: '', every_days: 14 }) {
  const tr = document.createElement('tr');
  tr.innerHTML = '<td><input class="b-name" maxlength="20"></td><td><input type="color" class="b-color"></td>' +
    '<td><input type="date" class="b-first"></td><td><input type="number" min="1" max="365" class="b-every"></td>' +
    '<td><button type="button" class="quiet b-del">Remove</button></td>';
  tr.querySelector('.b-name').value = b.name; tr.querySelector('.b-color').value = b.color;
  tr.querySelector('.b-first').value = b.first; tr.querySelector('.b-every').value = b.every_days;
  tr.querySelector('.b-del').onclick = () => {
    // a removal is an unsaved edit too: stop the 2-second refresh putting it back
    editing = true; tr.remove(); flash($('#modules-form'), 'Removed: press Save to keep it');
  };
  $('#bins').append(tr); labelCells(tr);
}
// ---- flights and holidays tables ---------------------------------------------------
const HOLIDAY_TYPES = ['beach', 'cruise', 'city', 'staycation', 'ski', 'camping', 'other'];
function rowFrom(tbody, cells, values) {
  const tr = document.createElement('tr');
  for (const [cls, html] of cells) { const td = tr.insertCell(); td.innerHTML = html; td.firstChild.className = cls; }
  const del = tr.insertCell(); del.innerHTML = '<button type="button" class="quiet">Remove</button>';
  for (const [cls] of cells) tr.querySelector('.' + cls).value = values[cls] ?? '';
  del.firstChild.onclick = () => { editing = true; tr.remove(); flash($('#modules-form'), 'Removed: press Save to keep it'); };
  tbody.append(tr); labelCells(tr);
}
function flightRow(f = {}) {
  rowFrom($('#flights'), [['f-flight', '<input maxlength="10" placeholder="BA 1441">'], ['f-date', '<input type="date">'],
    ['f-time', '<input type="time">'], ['f-note', '<input maxlength="30">']],
    { 'f-flight': f.flight, 'f-date': f.date, 'f-time': f.time, 'f-note': f.note });
}
function holidayRow(h = { type: 'beach' }) {
  rowFrom($('#holidays'), [['h-name', '<input maxlength="20">'], ['h-type', '<select>' + HOLIDAY_TYPES.map(t => '<option>' + t + '</option>').join('') + '</select>'],
    ['h-start', '<input type="date">'], ['h-end', '<input type="date">']],
    { 'h-name': h.name, 'h-type': h.type, 'h-start': h.start, 'h-end': h.end });
}
const rowsOf = (id, map) => [...$(id).rows].map(tr => Object.fromEntries(Object.entries(map).map(([k, cls]) => [k, tr.querySelector('.' + cls).value.trim()])));
const readFlights = () => rowsOf('#flights', { flight: 'f-flight', date: 'f-date', time: 'f-time', note: 'f-note' }).filter(f => f.flight && f.date);
const readHolidays = () => rowsOf('#holidays', { name: 'h-name', type: 'h-type', start: 'h-start', end: 'h-end' }).filter(h => h.start);

// ---- API keys ------------------------------------------------------------------------
function renderKeys(keys) {
  const sum = $('#keys-summary');
  if (sum.dataset.sig === JSON.stringify(keys)) return;
  sum.dataset.sig = JSON.stringify(keys); sum.innerHTML = '';
  for (const [name, k] of Object.entries(keys)) {
    const li = document.createElement('li'), sp = document.createElement('span');
    sp.textContent = k.label + ': ' + (k.set ? 'saved (' + k.hint + ')' : 'not set') + ', for ' + k.module;
    li.append(chip(k.set ? 'Set' : 'Not set', k.set ? 'ok' : ''), sp); sum.append(li);
    const box = document.querySelector('.key[data-key="' + name + '"]'); if (!box) continue;
    box.innerHTML = '';
    const div = document.createElement('div'); div.className = 'keycard';
    const h = document.createElement('h3'); h.textContent = 'Optional key: ' + k.label + (k.set ? ' (saved ' + k.hint + ')' : ' (not set)');
    const p = document.createElement('p'); p.className = 'muted';
    p.textContent = 'Without a key: ' + k.free_default + '. With a key: ' + k.adds + '. ' + k.how + ' ';
    const a = document.createElement('a'); a.href = k.signup; a.textContent = 'Sign up'; a.target = '_blank'; a.rel = 'noopener noreferrer'; p.append(a);
    const row = document.createElement('div'); row.className = 'row';
    const inp = document.createElement('input'); inp.type = 'password'; inp.autocomplete = 'off'; inp.placeholder = k.set ? 'Paste a new key to replace it' : 'Paste the key';
    const save = document.createElement('button'); save.type = 'button'; save.textContent = 'Save key';
    const test = document.createElement('button'); test.type = 'button'; test.className = 'quiet'; test.textContent = 'Test'; test.disabled = !k.set;
    const del = document.createElement('button'); del.type = 'button'; del.className = 'quiet'; del.textContent = 'Remove'; del.disabled = !k.set;
    const out = document.createElement('span'); out.className = 'saved'; out.setAttribute('aria-live', 'polite');
    const put = async v => { try { await api('PUT', '/api/keys', { name, value: v }); inp.value = ''; out.textContent = v ? 'Saved' : 'Removed'; refresh(); } catch (e) { out.textContent = 'Error: ' + e.message; } };
    save.onclick = () => inp.value.trim() && put(inp.value.trim());
    del.onclick = () => confirm('Remove the ' + k.label + ' key?') && put('');
    test.onclick = async () => { out.textContent = 'Testing...'; try { const r = await api('POST', '/api/keys/test', { name }); out.textContent = (r.ok ? 'OK: ' : 'Problem: ') + r.message; } catch (e) { out.textContent = 'Error: ' + e.message; } };
    row.append(inp, save, test, del, out); div.append(h, p, row); box.append(div);
  }
}

function readBins() {
  return [...$('#bins').rows].map(tr => ({
    name: tr.querySelector('.b-name').value.trim(), color: tr.querySelector('.b-color').value,
    first: tr.querySelector('.b-first').value, every_days: Number(tr.querySelector('.b-every').value) || 14,
  })).filter(b => b.name && b.first);
}

// ---- rendering -------------------------------------------------------------
let backupAsked = null;  // a Backup button was pressed: which, when, and the result we'd already seen
let clockSkew = 0;  // Pi clock minus this device's clock, in seconds: the times shown come from the Pi
const ago = t => { if (!t) return 'never'; const s = Math.max(0, Math.round(Date.now() / 1000 + clockSkew - t)); return s < 90 ? s + ' s ago' : s < 5400 ? Math.round(s / 60) + ' min ago' : Math.round(s / 3600) + ' h ago'; };
const dur = s => { s = Math.round(s); const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return (d ? d + 'd ' : '') + h + 'h ' + m + 'm'; };
function kv(dl, rows) { dl.innerHTML = ''; for (const [k, v] of rows) { const dt = document.createElement('dt'), dd = document.createElement('dd'); dt.textContent = k; dd.textContent = v; dl.append(dt, dd); } }
function chip(text, cls) { const c = document.createElement('span'); c.className = 'chip ' + (cls || ''); c.textContent = text; return c; }

function render() {
  const s = state, d = s.device || {}, online = d.last_seen && s.now - d.last_seen < 20;
  showLive();
  const n = s.night || {};
  $('#chips').replaceChildren(
    chip(online ? 'Board online' : 'Board offline', online ? 'ok' : 'bad'),
    chip(n.night ? (n.woken ? 'Night mode, woken' : 'Night mode') : 'Day'),
    chip('Brightness ' + (s.feed.device?.brightness ?? '?')),
    ...(d.fw ? [chip('Firmware ' + d.fw)] : []),
    ...(['failed', 'late', 'problem'].includes(s.backup?.state) ? [chip('Backup ' + s.backup.state, 'bad')] : []),
    chip(s.auth?.method === 'access' ? 'Signed in as ' + s.auth.user : 'Password login'));
  $('#logout').dataset.access = s.auth?.method === 'access' ? '1' : '';
  const own = liveNow();
  $('#now-showing').textContent = own ? 'Showing: ' + own.text : (online ? 'Showing: ' : 'Would show: ') + (s.key || '?') + (s.rotation?.paused ? ' (paused' + (s.key !== s.rotation.paused ? ': back to ' + s.rotation.paused + ' after this' : '') + ')' : '');
  if (!online && !own) {  // the picture stays as it is: Mark wants to see the screens with the board off
    const off = document.createElement('span'); off.className = 'off';
    off.textContent = 'Board offline, ' + (d.last_seen ? 'last seen ' + ago(d.last_seen) : 'not seen since the server started') + '. ';
    $('#now-showing').prepend(off);
  }
  const then = online ? '' : ' (when last seen)';  // old readings mustn't look current
  const was = v => v === '?' ? v : v + then;
  const pb = $('#rot-pause'), paused = !!s.rotation?.paused;
  pb.dataset.rot = paused ? 'resume' : 'pause'; pb.innerHTML = paused ? '&#9654;' : '&#10074;&#10074;';
  pb.setAttribute('aria-label', paused ? 'Resume rotation' : 'Pause on this screen'); pb.title = pb.getAttribute('aria-label');
  pb.classList.toggle('on', paused);

  const ul = $('#msg-list'); ul.innerHTML = '';
  if (!s.messages.length) ul.innerHTML = '<li class="muted">None</li>';
  for (const m of s.messages) {
    const li = document.createElement('li'), sp = document.createElement('span'), b = document.createElement('button');
    sp.textContent = (m.alert ? 'ALERT: ' : '') + m.text + ' (until ' + new Date(m.expires * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) + ')';
    b.className = 'quiet'; b.textContent = 'Remove';
    b.onclick = async () => { await api('DELETE', '/api/messages/' + m.id); refresh(); };
    li.append(sp, b); ul.append(li);
  }

  kv($('#health'), [
    ['Board', online ? 'online' : 'offline'], ['Last seen', ago(d.last_seen)], ['IP address', was(d.ip || '?')],
    ['Firmware', was(d.fw || '?')], ['Wi-Fi signal', was(d.rssi ? d.rssi + ' dBm' : '?')],
    ['Board uptime', was(d.uptime ? dur(+d.uptime) : '?')], ['Free memory', was(d.heap ? Math.round(d.heap / 1024) + ' KB' : '?')],
    ['Last update attempt', d.ota || 'none'], ['Server', 'v' + s.server.version + ', up ' + dur(s.server.uptime)],
  ]);
  // ---- backup ---------------------------------------------------------------
  const b = s.backup || { state: 'none' };
  kv($('#health-backup'), b.state === 'none' ? [['Nightly backup', 'not set up yet: run tools\\setup-backup.ps1 on the Surface']] : [
    ['Nightly backup', { ok: 'working', problem: 'PROBLEM: see Google Drive below', failed: 'FAILED: ' + b.error, late: 'LATE: nothing for more than 36 hours' }[b.state]],
    ['Google Drive', !b.check?.at ? 'not checked yet' : (b.check.ok ? 'signed in and working' : b.check.error) + ', checked ' + ago(b.check.at)],
    ['Last good backup', b.last_ok ? ago(b.last_ok) + (b.size ? ', ' + (b.size / 1e6).toFixed(1) + ' MB' : '') : 'never'],
    ...(b.state === 'failed' ? [['Last try', ago(b.tried)]] : []),
    ['Next backup', b.next ? new Date(b.next * 1000).toLocaleString('en-GB', { weekday: 'long', hour: '2-digit', minute: '2-digit' }) : 'NOT SCHEDULED: run tools\\setup-backup.ps1 on the Surface'],
    ...(b.last_ok ? [['Kept', b.count + ' in ' + b.destination.replace(/^gdrive:/, 'Google Drive, folder ')]] : []),
  ]);
  if (backupAsked) {
    const run = backupAsked.run, at = run ? b.tried : b.check?.at;
    const ok = run ? b.state !== 'failed' : b.check?.ok, why = run ? b.error : b.check?.error;
    if (at > backupAsked.seen) backupSays(ok ? (run ? 'Backed up' : 'All good') : 'Problem: ' + why);
    else if (Date.now() - backupAsked.at > (run ? 240000 : 90000)) backupSays('No answer from the Pi\'s backup tool');
      }
  $('#backup-check').disabled = $('#backup-run').disabled = b.state === 'none' || !!backupAsked;
  // ---- panels --------------------------------------------------------------
  const nightNote = n.night ? (n.woken ? ' (night mode, woken)' : ' (night mode)') : '';
  const drawing = online && d.panel === 'ok' && d.fps > 1;
  kv($('#health-panels'), d.panel ? [
    ['Panel driver', was(d.panel === 'ok' ? 'started' : 'FAILED to start: nothing is drawn (memory or wiring)')],
    ['Drawing', !online ? 'unknown (board offline)' : d.panel !== 'ok' ? 'no' : d.fps == null ? 'checking...' : d.fps > 1 ? 'yes, ' + d.fps + ' frames a second' : 'STOPPED (no new frames)'],
    ['Size', d.panel_size || '?'],
    ['Brightness', d.brightness !== '' ? d.brightness + ' of 255' + nightNote + (+d.brightness === 0 ? ': panels off' : '') + then : '?'],
    ['Showing', !online ? 'unknown (board offline)' : d.test ? 'TEST PATTERN' : (s.key || '?')],
    ['Free PSRAM', was(d.psram ? Math.round(d.psram / 1024) + ' KB' : '?')],
  ] : [['Panels', online ? 'this firmware doesn\'t report panel health: update to 0.3.0 or later' : 'board offline']]);
  $('#test-pattern').disabled = !online || d.panel !== 'ok';

  // ---- power ---------------------------------------------------------------
  const pw = d.power;
  let pwText = 'no power monitor fitted';
  if (pw === 'no answer') pwText = 'monitor not answering: check SDA/SCL and its power';
  else if (d.power_v != null) {
    const lit = d.panel === 'ok' && +d.brightness > 0;
    pwText = d.power_v.toFixed(2) + ' V, ' + d.power_a.toFixed(2) + ' A (' + (d.power_v * d.power_a).toFixed(1) + ' W)'
      + (d.power_v < 1 ? ': check the wire to the monitor\'s V+ terminal' : d.power_v < 4.6 ? ': supply LOW' : lit && d.power_a < 0.1 ? ': panels drawing almost nothing, so probably dark' : lit ? ': panels lit' : '');
  }
  kv($('#health-power'), [['5 V feed to the panels', pw ? pwText + then : pwText]]);

  // ---- presence --------------------------------------------------------------
  const sens = d.sensor || (d.presence_sensor ? 'gpio' : 'none');
  const states = { '0': 'nobody', '1': 'someone moving', '2': 'someone still', '3': 'someone (moving and still)' };
  const [moveCm, stillCm] = (d.target_cm || ',').split(',').map(Number);
  const [moveE, stillE] = (d.target_energy || ',').split(',').map(Number);
  const near = d.target === '1' ? moveCm : d.target === '2' ? stillCm : d.target === '3' ? Math.min(moveCm, stillCm) : null;
  const rows = [['Sensor', ({ none: 'not fitted', gpio: 'fitted (OUT pin only, no link status)', 'uart ok': 'connected', 'uart no data': 'NOT ANSWERING: check its TX/RX wires and 5 V' }[sens] || sens) + (sens === 'none' ? '' : then)]];
  if (d.sensor_fw) rows.push(['Sensor firmware', d.sensor_fw]);
  if (sens === 'uart ok') {
    rows.push(['Right now', online ? states[d.target] || '?' : 'unknown (board offline)']);
    if (near != null && online) rows.push(['Distance', (near / 100).toFixed(1) + ' m (signal: moving ' + moveE + ', still ' + stillE + ')']);
  } else if (sens === 'gpio') {
    rows.push(['Right now', !online ? 'unknown (board offline)' : d.presence ? 'someone there' : 'nobody']);
  }
  if (sens !== 'none') rows.push(['Last saw someone', d.last_presence ? ago(d.last_presence) : 'not yet']);
  if (sens !== 'none') rows.push(['Wakes night mode', s.settings.night.presence_wake ? 'yes, for ' + s.settings.night.wake_minutes + ' min' : 'no (off in Night mode)']);
  kv($('#health-presence'), rows);
  $('#radar').hidden = sens !== 'uart ok' || !online;
  if (sens === 'uart ok') {
    const dot = $('#radar-dot');
    dot.hidden = near == null;
    if (near != null) { dot.style.left = Math.min(100, near / 6) + '%'; dot.className = d.target === '2' ? 'still' : 'moving'; }
  }

  // ---- other nearby airports (collapsed, community data) ---------------------
  const oa = $('#other-airports'), sig = JSON.stringify((s.airports || []).map(a => a.ident));
  if (oa.dataset.sig !== sig) {  // rebuild only when the list changes, so open cards stay open
    oa.dataset.sig = sig; oa.innerHTML = '';
    if (!s.airports?.length) oa.innerHTML = '<p class="muted">Loading (fetched weekly)...</p>';
    for (const a of s.airports || []) {
      const det = document.createElement('details'), sum = document.createElement('summary');
      sum.textContent = a.name + ' (' + a.ident + '), ' + Math.round(a.km) + ' km';
      const tb = document.createElement('table'); tb.className = 'atc-table';
      tb.innerHTML = '<thead><tr><th>Type</th><th>Description</th><th>MHz</th></tr></thead>';
      const body = tb.createTBody();
      for (const f of a.freqs.sort((x, y) => x.mhz - y.mhz)) {
        const tr = body.insertRow();
        tr.insertCell().textContent = f.type; tr.insertCell().textContent = f.desc;
        const c = tr.insertCell(); c.className = 'mhz'; c.textContent = f.mhz.toFixed(3);
      }
      det.append(sum, tb); oa.append(det);
    }
  }

  renderKeys(s.keys || {});
  const tr = s.trains || {}, tl = $('#trains-list'); tl.innerHTML = '';
  const hm = x => (x || '').slice(11, 16);
  for (const v of tr.services || []) {
    const li = document.createElement('li'), sp = document.createElement('span');
    const late = v.real && v.real !== v.sched ? ' (exp ' + hm(v.real) + ')' : '';
    sp.textContent = hm(v.sched) + ' ' + (v.passing || !v.passenger ? ({ecs: 'ECS ', light: 'light engine ', freight: 'freight '}[v.kind] || 'passing ') + v.headcode + ' ' + v.origin + ' to ' + v.dest + ', ' + v.operator
      : v.dest + (v.platform ? ', platform ' + v.platform : '')) + late + (v.units?.length ? ', ' + v.units.join('+') : '');
    li.append(chip(v.cancelled ? 'Cancelled' : late ? 'Late' : 'On time', v.cancelled ? 'bad' : late ? '' : 'ok'), sp); tl.append(li);
  }
  if (!tl.children.length) tl.innerHTML = '<li class="muted">Nothing in the next 2 hours (or not loaded yet)</li>';
  $('#trains-info').textContent = tr.cap ? 'RTT calls today: ' + tr.calls_today + ' of ' + tr.cap + '. Checks every 2 minutes (every 15 when nothing is due), none in the quiet hours. ' + (tr.quiet ? 'Quiet hours now. ' : '')
    + (tr.detailed ? 'Detailed mode is on: passing and freight trains show.' : 'Passing and freight trains need RTT\'s detailed mode on your key (not on it yet); unit numbers need an allocation entitlement.') : '';
  const sl = $('#share-list'), shares = s.shares || [], ssig = JSON.stringify(shares);
  if (sl.dataset.sig !== ssig) {
    sl.dataset.sig = ssig; sl.innerHTML = '';
    if (!shares.length) sl.innerHTML = '<li class="muted">No links switched on</li>';
    for (const sh of shares) {
      const li = document.createElement('li'), a = document.createElement('a'), b = document.createElement('button');
      a.href = location.origin + sh.path; a.textContent = location.origin + sh.path; a.target = '_blank'; a.rel = 'noopener';
      const sp = document.createElement('span'); sp.append(a, ' (until ' + new Date(sh.expires * 1000).toLocaleString('en-GB', { weekday: 'short', hour: '2-digit', minute: '2-digit' }) + ')');
      b.type = 'button'; b.className = 'quiet'; b.textContent = 'Copy';
      b.onclick = async () => { await navigator.clipboard.writeText(a.href); b.textContent = 'Copied'; setTimeout(() => b.textContent = 'Copy', 2000); };
      li.append(sp, b); sl.append(li);
    }
  }
  $('#share-stop').disabled = !shares.length;
  const u = s.flights_usage || {};
  $('#adb-usage').textContent = u.month ? 'Used this month: ' + u.units + ' of ' + u.budget + ' units (' + u.lookups + ' lookups, 2 units each). About 24 units per flight. Lookups stop at the budget; the free route and tracking carry on.' : '';
  const fi = $('#flights-info'); fi.innerHTML = '';
  for (const f of s.flights || []) {
    const li = document.createElement('li'), sp = document.createElement('span'), i = f.info || {};
    sp.textContent = f.flight + ': ' + [i.from && i.to ? i.from + ' to ' + i.to : 'route not found yet', i.airline, i.status, i.terminal && 'T' + i.terminal, i.gate && 'gate ' + i.gate, i.aircraft].filter(Boolean).join(', ');
    li.append(sp); fi.append(li);
  }

  // ---- bins coming up ------------------------------------------------------
  const bu = $('#bins-upcoming'); bu.innerHTML = '';
  if (!s.bins_upcoming?.length) bu.innerHTML = '<li class="muted">No collections set up</li>';
  const remind = s.settings.modules.bins.remind_from;
  for (const day of (s.bins_upcoming || []).slice(0, 8)) {
    const li = document.createElement('li'), sp = document.createElement('span');
    const d = new Date(day.date + 'T12:00:00'), eve = new Date(d - 86400000);
    sp.textContent = d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }) + ': '
      + day.bins.map(b => b.name).join(' + ') + ' (reminder from ' + eve.toLocaleDateString('en-GB', { weekday: 'short' }) + ' ' + remind + ')';
    for (const b of day.bins) { const dot = document.createElement('span'); dot.className = 'swatch'; dot.style.background = b.color; li.append(dot); }
    li.append(sp); bu.append(li);
  }
  $('#bins-preview').textContent = s.preview?.key === 'bins' ? 'Showing now: stop' : 'Preview on the display (30 s)';

  // ---- aurora, warnings, football -------------------------------------
  const ex = s.extra || {};
  $('#aurora-now').textContent = ex.aurora ? 'Now: ' + ex.aurora + '.' : '';
  const fillList = (sel, items, empty) => {
    const ul = $(sel); ul.innerHTML = '';
    for (const t of items.length ? items : [empty]) { const li = document.createElement('li'); li.textContent = t; ul.append(li); }
  };
  fillList('#warnings-list', (ex.warnings || []).map(w => w.level[0].toUpperCase() + w.level.slice(1) + ': ' + w.hazard + (w.valid ? ', ' + w.valid : '')), 'No warnings in force');
  fillList('#football-list', ex.football || [], 'Nothing in the next 8 days (or not loaded yet)');
  renderMatter(ex.matter || [], ex.matter_connected, ex.ev, ex.tuya);
  renderMatterJobs(ex.matter_jobs || []);
  renderOmoda(ex.omoda || {});
  fillList('#darts-list', ex.darts || [], 'No PDC darts today (or not loaded yet)');
  fillList('#planes-recent', ex.planes_recent || [], 'None yet');

  // ---- screen cards: On/Off and source status in each card's header ---------------
  for (const card of $$('details.mod')) {
    const name = card.dataset.mod, sumEl = card.querySelector('.sum');
    if (name === 'location') { sumEl.replaceChildren(chip(s.settings.location?.name || 'not set')); continue; }
    const on = !!s.settings.modules[name]?.enabled, st = s.modules[name];
    const chips = [chip(on ? 'On' : 'Off', on ? 'ok' : '')];
    if (on && st && !st.ok) chips.push(chip('Problem', 'bad'));
    if (s.preview?.key?.split('-')[0] === name) chips.push(chip('Previewing'));
    sumEl.replaceChildren(...chips);
    const p = card.querySelector('.status');
    if (p) { p.className = 'status muted' + (st && !st.ok ? ' bad' : ''); p.textContent = st ? (st.ok ? 'Last update OK, ' + ago(st.at) : 'Problem: ' + st.error + ' (' + ago(st.at) + ')') : ''; }
  }

  const ms = $('#module-status'); ms.innerHTML = '';
  for (const [name, st] of Object.entries(s.modules)) {
    const li = document.createElement('li'), sp = document.createElement('span');
    sp.textContent = name + ': ' + (st.ok ? 'OK' : 'error: ' + st.error) + ' (' + ago(st.at) + ')';
    li.append(chip(st.ok ? 'OK' : 'Error', st.ok ? 'ok' : 'bad'), sp); ms.append(li);
  }
  kv($('#fw-info'), [['Board is running', d.fw || '?'], ['Uploaded', s.firmware.version ? s.firmware.version + ' (' + Math.round(s.firmware.size / 1024) + ' KB, ' + ago(s.firmware.uploaded) + ')' : 'nothing yet'],
    ['Automatic updates', s.settings.ota.auto ? 'on' : 'off']]);

  if (!editing || !filled) {  // always once: a browser's autofill can look like editing before the values arrive
    filled = true;
    fillForm($('#night-form'), s.settings); fillForm($('#modules-form'), s.settings); fillForm($('#system-form'), s.settings);
    if (stations) showStation(); else loadStations();
    $('#bins').innerHTML = ''; for (const b of s.settings.modules.bins.collections) binRow(b);
    $('#flights').innerHTML = ''; for (const f of s.settings.modules.flights?.list || []) flightRow(f);
    $('#holidays').innerHTML = ''; for (const h of s.settings.modules.holidays?.list || []) holidayRow(h);
  }
}

// ---- what the board draws by itself (button hold, restart, test pattern) ------
// /api/live answers the moment that changes, so the picture keeps up with the button.
let live = null, liveAt = 0, liveTimer = 0;
const OWN_SCREENS = {  // the same words as src/main.cpp
  restart: () => ({ label: 'RESTARTING', headline: 'Restarting...' }),
  setup: () => ({ label: 'WI-FI SETUP', accent: '#7a2ea0', headline: 'Join LED-Display',
    lines: ['Wi-Fi password ' + (live.hotspot || '?'), 'then open 192.168.4.1  (button: cancel)'] }),
};
function liveNow() {
  if (!live) return null;
  const t = performance.now(), end = liveAt + live.left_ms, testEnd = liveAt + live.test_left_ms;
  if (live.mode && t < end) {
    const text = { hold: 'button held', restart: 'restarting', setup: 'Wi-Fi setup' }[live.mode];
    return { kind: live.mode, text, start: liveAt - live.ms, end, wifi: live.wifi };
  }
  return t < testEnd ? { kind: 'test', text: 'test pattern', start: liveAt - live.test_ms, end: testEnd } : null;
}
function showLive() {
  if (!state || !viewerStarted) return;
  const own = liveNow(), screen = OWN_SCREENS[own?.kind]?.(), b = state.feed.device?.brightness ?? 128;
  LedViewer.overlay(own && !screen ? own : null);
  LedViewer.show(screen || state.feed, screen ? 64 : b);
}
async function followLive() {
  for (;;) {
    if (!state || document.hidden) { await new Promise(r => setTimeout(r, 500)); continue; }
    try {
      const got = await api('GET', '/api/live?seq=' + (live ? live.seq : -1), undefined, undefined, 30000);
      live = got; liveAt = performance.now();
      render();
      clearTimeout(liveTimer);
      const own = liveNow();
      if (own) liveTimer = setTimeout(render, own.end - performance.now() + 50);  // back to the feed on time
    } catch { live = null; await new Promise(r => setTimeout(r, 5000)); }
  }
}

let asked = 0, shown = 0, waiting = 0, lastGood = 0, problem = '';
function showStale() {
  const old = lastGood ? Math.round((performance.now() - lastGood) / 1000) : 0;
  $('#stale').hidden = !lastGood || old < 7;
  $('#stale-text').textContent = 'Not live: these values are ' + age(old) + ' old. ' + (problem || 'Waiting for the server.');
}
const age = s => s < 90 ? s + ' s' : s < 5400 ? Math.round(s / 60) + ' min' : Math.round(s / 3600) + ' h';

async function refresh() {
  const n = ++asked;
  waiting++;
  try {
    const got = await api('GET', '/api/state', undefined, undefined, 10000);
    if (n < shown) return;  // a newer answer is already on the page
    shown = n; state = got; clockSkew = got.now - Date.now() / 1000;
    $('#login').hidden = true; $('#admin').hidden = false;
    if (!viewerStarted) { viewerStarted = true; await LedViewer.start($('#led')); }
    render();
    lastGood = performance.now(); problem = '';
  } catch (e) {
    problem = e.expired ? 'Your sign-in has expired: reload the page.' : e.name === 'TimeoutError' ? 'The server is not answering.'
      : e.status ? 'The server answered with an error (' + e.status + ').' : e instanceof TypeError ? 'The server can\'t be reached.' : 'Page error: ' + e.message;
    if (!e.status) console.error(e);
    if (e.status === 401) {
      $('#admin').hidden = true; $('#login').hidden = false;
      if (e.data?.setup) $('#login-error').textContent = 'No password set yet. On the Pi run: sudo led-display set-password';
      if (e.data?.access) {
        // Through Cloudflare Access: no password form. Reload once (Cloudflare then
        // shows its sign-in if the session has ended); after that, offer a button.
        $('#login-form').hidden = true; $('#access-again').hidden = false;
        const last = +sessionStorage.getItem('access-reload') || 0;
        if (Date.now() - last > 60000) { sessionStorage.setItem('access-reload', Date.now()); location.reload(); }
        return;
      }
      $('#login-form').hidden = false; $('#access-again').hidden = true;
    }
  } finally { waiting--; showStale(); }
}

// ---- events ------------------------------------------------------------------
$('#login-form').onsubmit = async e => {
  e.preventDefault(); $('#login-error').textContent = '';
  try { await api('POST', '/api/login', { password: $('#password').value }); $('#password').value = ''; refresh(); }
  catch (err) { $('#login-error').textContent = err.message; }
};
$('#logout').onclick = async () => {
  // Through the tunnel: end the Cloudflare Access session; on the LAN: end the password session
  if ($('#logout').dataset.access) { location.href = '/cdn-cgi/access/logout'; return; }
  await api('POST', '/api/logout'); location.reload();
};
$('#tabs').onclick = e => {
  const b = e.target.closest('button'); if (!b) return;
  for (const t of $$('#tabs button')) t.setAttribute('aria-selected', String(t === b));
  for (const t of $$('.tab')) t.hidden = t.id !== 'tab-' + b.dataset.tab;
  if (b.dataset.tab === 'logs') loadLogs();
  if (b.dataset.tab === 'devices') loadDevices();
};

// ---- devices tab: switch Matter and Smart Life devices ------------------------------
async function loadDevices() {
  const ul = $('#dev-list');
  ul.replaceChildren(Object.assign(document.createElement('li'), { textContent: 'Loading…', className: 'muted' }));
  let r;
  try { r = await api('GET', '/api/devices'); } catch (e) { ul.firstChild.textContent = 'Error: ' + e.message; return; }
  $('#dev-errors').textContent = (r.errors || []).join('; ');
  ul.innerHTML = '';
  if (!r.devices.length) ul.append(Object.assign(document.createElement('li'), { textContent: 'No devices yet', className: 'muted' }));
  const rooms = [...new Set(r.devices.map(d => d.room).filter(Boolean))].sort();
  const dl = $('#dev-rooms'); dl.replaceChildren(...rooms.map(x => new Option(x)));
  const groups = [...rooms, ''];
  for (const room of groups) {
    const devs = r.devices.filter(d => (d.room || '') === room);
    if (!devs.length) continue;
    const h = document.createElement('li'); h.className = 'droom'; h.textContent = room || 'No room yet'; ul.append(h);
    for (const d of devs) ul.append(deviceRow(d));
  }
}
function deviceRow(d) {
  const li = document.createElement('li'), name = document.createElement('span'), ctl = document.createElement('span');
  name.className = 'dname'; ctl.className = 'dctl';
  const icon = document.createElement('span');
  icon.className = 'dsrc ' + d.source; icon.textContent = d.source === 'matter' ? 'M' : 'SL';
  icon.title = d.source === 'matter' ? 'Matter' : 'Smart Life'; icon.setAttribute('aria-label', icon.title + ':');
  const txt = document.createElement('span');
  const controllable = 'on' in d || d.bright || (d.blinds || []).length;
  txt.textContent = d.name + (d.online ? '' : ' (offline)') + (d.reading ? ' · ' + d.reading : '') + (d.watts ? ' · ' + d.watts + ' W' : '')
    + (controllable ? '' : ' · linked, nothing to switch');
  name.append(icon, txt);
  const send = async (action, value, el) => {
    if (el) el.disabled = true;
    try { await api('POST', '/api/devices', { source: d.source, id: d.id, action, value }); }
    catch (e) { alert(e.message); }
    setTimeout(loadDevices, 1500);
  };
  const room = document.createElement('input');
  room.value = d.room || ''; room.placeholder = 'Room'; room.maxLength = 30; room.setAttribute('list', 'dev-rooms'); room.className = 'droom-in';
  room.setAttribute('aria-label', d.name + ' room');
  room.onchange = async () => { try { await api('POST', '/api/devices', { source: d.source, id: d.id, action: 'room', value: room.value }); loadDevices(); } catch (e) { alert(e.message); } };
  ctl.append(room);
  if ('on' in d) {
    const lab = document.createElement('label'), sw = document.createElement('input');
    sw.type = 'checkbox'; sw.setAttribute('role', 'switch'); sw.checked = d.on; sw.disabled = !d.online; sw.setAttribute('aria-label', d.name);
    sw.onchange = () => {
      const msg = sw.checked ? d.confirm_on : d.confirm_off;
      if (msg && !confirm(msg)) { sw.checked = !sw.checked; return; }
      send(sw.checked ? 'on' : 'off', null, sw);
    };
    lab.className = 'check'; lab.append(sw); ctl.append(lab);
  }
  if (d.bright) {
    const rg = document.createElement('input');
    rg.type = 'range'; rg.min = d.bright.min; rg.max = d.bright.max; rg.value = d.bright.value ?? d.bright.max; rg.disabled = !d.online;
    rg.setAttribute('aria-label', d.name + ' brightness'); rg.onchange = () => send('bright', Number(rg.value), rg);
    ctl.append(rg);
  }
  for (const a of d.blinds || []) {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'quiet'; b.disabled = !d.online;
    b.textContent = { open: 'Open', close: 'Close', stop: 'Stop' }[a] || a; b.onclick = () => send(a, null, b); ctl.append(b);
  }
  li.append(name, ctl);
  return li;
}
$('#dev-refresh').onclick = loadDevices;

// ---- logs ------------------------------------------------------------------
async function loadLogs() {
  const kind = $('#log-kind').value, level = $('#log-problems').checked ? 'warn' : 'info';
  let d;
  try { d = await api('GET', '/api/logs?kind=' + kind + '&level=' + level); }
  catch (err) { $('#log-keep').textContent = 'Error: ' + err.message; return; }
  $('#log-keep').textContent = 'Newest first. Kept for ' + d.keep_days + ' days.';
  const rows = $('#log-rows'); rows.innerHTML = '';
  if (!d.events.length) { const tr = rows.insertRow(); const td = tr.insertCell(); td.colSpan = 4; td.textContent = 'Nothing logged.'; }
  for (const e of d.events) {
    const tr = rows.insertRow(); tr.className = 'lvl-' + e.level;
    const t = new Date(e.t * 1000);
    tr.insertCell().textContent = t.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }) + ' ' + t.toLocaleTimeString('en-GB');
    tr.insertCell().textContent = e.level === 'info' ? '' : e.level === 'warn' ? 'Warning' : 'Error';
    tr.insertCell().textContent = e.msg;
    tr.insertCell().textContent = e.who || '';
  }
}
$('#bins-preview').onclick = async () => {
  const stop = state.preview?.key === 'bins';
  try { await api('POST', '/api/preview', { key: stop ? 'stop' : 'bins', seconds: 30 }); $('#bins-preview-result').textContent = stop ? 'Stopped' : 'On the display for 30 s'; refresh(); }
  catch (err) { $('#bins-preview-result').textContent = 'Error: ' + err.message; }
  setTimeout(() => $('#bins-preview-result').textContent = '', 5000);
};
// ---- the car (Omoda) ---------------------------------------------------------------
function renderOmoda(o) {
  $('#omoda-logout').disabled = !o.signed_in;
  let t = 'No account signed in.';
  if (o.signed_out) t = 'Omoda has signed this account out: sign in again below.';
  else if (o.signed_in) {
    t = (o.car || 'Car') + ': ' + (o.status || 'nothing read yet') + (o.battery != null ? ', battery ' + Math.round(o.battery) + '%' : '')
      + (o.seen ? ', reported ' + ago(o.seen) : '') + (o.charging ? ' (' + ({ home: 'at home', away: 'away from home' }[o.where] || 'checking where') + ')' : '') + '.';
    if (o.cars > 1) t += ' The account has ' + o.cars + ' cars: this is the first.';
    if (!o.home_known) t += ' The home charger has no reading, so home and away can\'t be told apart yet.';
  }
  $('#omoda-info').textContent = t;
}
const omodaSend = async body => {
  const out = $('#omoda-result'), btn = $('#omoda-login'); out.textContent = 'Working...'; btn.disabled = true;
  try { await api('POST', '/api/omoda', body); out.textContent = body.action === 'login' ? 'Signed in. Tick the box above and press Save.' : 'Removed'; refresh(); }
  catch (e) { out.textContent = 'Error: ' + e.message; }
  finally { btn.disabled = false; $('#omoda-pass').value = ''; }
};
$('#omoda-login').onclick = () => omodaSend({ action: 'login', email: $('#omoda-email').value.trim(), password: $('#omoda-pass').value });
$('#omoda-logout').onclick = () => confirm('Remove the Omoda account from the display?') && omodaSend({ action: 'logout' });
for (const id of ['#omoda-email', '#omoda-pass']) $(id).addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); $('#omoda-login').click(); } });
// ---- Matter devices ---------------------------------------------------------------
let matterEditing = false, evShowAll = false;
const EV_KINDS = ['cz', 'pc', 'qccdz'];  // Tuya categories: socket, power strip, EV charger
$('#ev-all').onclick = () => { evShowAll = !evShowAll; const ex = state?.extra || {}; renderMatter(ex.matter || [], ex.matter_connected, ex.ev, ex.tuya); };
function renderMatter(devs, connected, ev, tuya) {
  const sel = $('#ev-node'), keep = sel.value, picked = state?.settings?.modules?.matter?.ev_node || '';
  const tdevs = tuya?.devices || [];
  // Only what a charger could be; the picked device always stays, and the button brings back the rest
  const opts = [...devs.filter(d => d.watts != null || d.kwh_total != null || d.on != null)
      .map(d => ({ id: String(d.node_id), text: d.name + ' (Matter)', fits: d.watts != null || d.kwh_total != null })),
    ...tdevs.map(d => ({ id: 'tuya:' + d.id, text: d.name + ' (Smart Life)', fits: EV_KINDS.includes(d.category) }))];
  const shown = opts.filter(o => evShowAll || o.fits || o.id === keep || o.id === picked);
  sel.replaceChildren(new Option('None', ''), ...shown.map(o => new Option(o.text, o.id)));
  // keep the saved charger choosable while its device list isn't loaded, or Save would clear it
  if (picked && !opts.some(o => o.id === picked)) sel.append(new Option('Saved charger (not connected right now)', picked));
  sel.value = keep;
  $('#ev-all').hidden = !evShowAll && shown.length === opts.length;
  $('#ev-all').textContent = evShowAll ? 'List only sockets and chargers' : "My charger isn't listed: show everything";
  const tl = $('#tuya-list'); tl.innerHTML = '';
  for (const d of tdevs.filter(d => 'tuya:' + d.id === picked)) {  // the rest are on the Devices tab
    const r = tuya.readings?.[d.id], li = document.createElement('li');
    li.textContent = d.name + (d.online ? '' : ' (offline)') + (r ? ': ' + [r.watts != null ? r.watts + ' W' : '', r.kwh_total != null ? r.kwh_total + ' kWh total' : '', r.on != null ? (r.on ? 'on' : 'off') : ''].filter(Boolean).join(', ') : '');
    tl.append(li);
  }
  if (tdevs.length) { const li = document.createElement('li'); li.className = 'muted'; li.textContent = 'Tuya calls since the server started: ' + (tuya.calls || 0); tl.append(li); }
  if (ev) {
    const ses = ev.session, last = ev.last;
    $('#ev-info').textContent = (ses ? 'Charging now: ' + ses.kwh.toFixed(2) + ' kWh so far. ' : last ? 'Last session: ' + last.kwh.toFixed(2) + ' kWh, ended ' + new Date(last.end * 1000).toLocaleString('en-GB', { weekday: 'short', hour: '2-digit', minute: '2-digit' }) + '. ' : '')
      + (ev.month ? 'This month: ' + (ev.month_kwh || 0).toFixed(1) + ' kWh. ' : '') + 'A session starts above 500 W and ends after 5 minutes below 50 W.';
  }
  if (matterEditing) return;
  const tb = $('#matter-devices'); tb.innerHTML = '';
  if (!devs.length) {
    const tr = document.createElement('tr'), td = document.createElement('td'); td.colSpan = 4;
    td.textContent = connected ? 'No devices paired yet' : 'Not connected to the Matter server yet (switch the card on and save)';
    tr.append(td); tb.append(tr); return;
  }
  for (const d of devs) {
    const tr = document.createElement('tr');
    const name = document.createElement('input'); name.value = d.name; name.maxLength = 24; name.setAttribute('aria-label', 'Name on the display');
    name.onfocus = () => matterEditing = true;
    name.onchange = async () => { try { await api('POST', '/api/matter', { action: 'rename', node: d.node_id, name: name.value }); } catch (e) { alert(e.message); } matterEditing = false; };
    name.onblur = () => setTimeout(() => matterEditing = false, 300);
    const now = [d.online ? '' : 'offline', d.temp != null ? d.temp.toFixed(1) + ' °C' : '', d.humidity != null ? Math.round(d.humidity) + '%' : '',
      d.on != null ? (d.on ? 'on' : 'off') : '', d.watts ? d.watts + ' W' : '', d.kwh_total != null ? d.kwh_total.toFixed(1) + ' kWh total' : '', d.battery != null ? 'battery ' + d.battery + '%' : ''].filter(Boolean).join(', ');
    const rm = document.createElement('button'); rm.type = 'button'; rm.className = 'quiet'; rm.textContent = 'Remove';
    rm.onclick = async () => { if (!confirm('Remove ' + d.name + ' from the display? It stays in Google Home.')) return; try { await api('POST', '/api/matter', { action: 'remove', node: d.node_id }); refresh(); } catch (e) { alert(e.message); } };
    const cells = [name, d.product || '', now || '…', rm].map(x => { const td = document.createElement('td'); td.append(x); return td; });
    tr.append(...cells); tb.append(tr); labelCells(tr);
  }
}
$('#matter-pair').onclick = async () => {
  const code = $('#matter-code').value.trim(), out = $('#matter-result');
  if (!code) { out.textContent = 'Type the pairing code first'; return; }
  $('#matter-pair').disabled = true;
  try {
    await api('POST', '/api/matter', { action: 'pair', code, name: $('#matter-name').value.trim(), room: $('#matter-room').value.trim() });
    out.textContent = 'Queued: type the next one whenever you have it';
    $('#matter-code').value = ''; $('#matter-name').value = ''; $('#matter-code').focus(); refresh();
  } catch (e) { out.textContent = 'Error: ' + e.message; }
  $('#matter-pair').disabled = false;
};
$('#matter-code').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); $('#matter-pair').click(); } });
function renderMatterJobs(jobs) {
  const ul = $('#matter-jobs'), want = JSON.stringify(jobs);
  if (ul.dataset.v === want) return; ul.dataset.v = want;
  const icon = { waiting: '⏳ Waiting', pairing: '🔄 Pairing…', done: '✅', failed: '❌ Failed:' };
  ul.replaceChildren(...jobs.slice().reverse().map(j => Object.assign(document.createElement('li'), {
    textContent: `${icon[j.status] || j.status} ${j.label}${j.room ? ' (' + j.room + ')' : ''}${j.message ? ': ' + j.message : ''}`,
    className: j.status === 'failed' ? 'bad' : ''
  })));
}
for (const b of document.querySelectorAll('[data-rot]')) b.onclick = async () => {
  b.disabled = true;
  try { await api('POST', '/api/rotation', { action: b.dataset.rot }); await refresh(); }
  catch (err) { $('#now-showing').textContent = 'Error: ' + err.message; }
  b.disabled = false;
};
function backupSays(text) {
  backupAsked = null; $('#backup-result').textContent = text;
  setTimeout(() => { if (!backupAsked) $('#backup-result').textContent = ''; }, 15000);
}
async function askBackup(run) {
  const b = state.backup || {};
  backupAsked = { run, at: Date.now(), seen: (run ? b.tried : b.check?.at) || 0 };
  $('#backup-check').disabled = $('#backup-run').disabled = true;
  $('#backup-result').textContent = run ? 'Backing up...' : 'Checking...';
  try { await api('POST', '/api/backup/' + (run ? 'run' : 'check')); } catch (e) { backupSays('Error: ' + e.message); }
}
$('#backup-check').onclick = () => askBackup(false);
$('#backup-run').onclick = () => askBackup(true);
$('#test-pattern').onclick = async () => {
  try { const r = await api('POST', '/api/test-pattern', { seconds: 15 }); $('#test-result').textContent = 'Sent: test pattern for ' + r.seconds + ' s'; }
  catch (err) { $('#test-result').textContent = 'Error: ' + err.message; }
  setTimeout(() => $('#test-result').textContent = '', 20000);
};
$('#log-kind').onchange = loadLogs; $('#log-problems').onchange = loadLogs; $('#log-refresh').onclick = loadLogs;
for (const f of ['#night-form', '#modules-form', '#system-form']) {
  // the sign-in, key and pairing boxes aren't settings, so typing there isn't an unsaved edit
  $(f).addEventListener('input', e => { if (e.target.matches('[data-k]') || e.target.closest('#bins, #flights, #holidays')) editing = true; });
  $(f).onsubmit = async e => {
    e.preventDefault();
    if (!filled) return flash(e.target, 'Not loaded yet: nothing was saved. Try again in a moment.');  // or it would save blanks
    const body = readForm(e.target);
    if (e.target.id === 'modules-form') {
      setK(body, 'modules.bins.collections', readBins());
      setK(body, 'modules.flights.list', readFlights());
      setK(body, 'modules.holidays.list', readHolidays());
    }
    try { await api('PUT', '/api/settings', body); editing = false; flash(e.target, 'Saved'); refresh(); }
    catch (err) { flash(e.target, 'Error: ' + err.message); }
  };
}
// ---- station search (list from RTT, refreshed weekly on the Pi) -----------------
// Our own suggestion list, not a <datalist>: phones draw those as see-through popups.
let stations = null, stationPick = -1;
async function loadStations() {
  if (stations?.length) return;
  try { stations = await api('GET', '/api/stations'); } catch { stations = []; }
  showStation();
}
function stationMatches(q) {
  q = q.trim().toLowerCase();
  if (!q || !stations) return [];
  const score = ([c, n]) => {
    const cl = c.toLowerCase(), nl = n.toLowerCase();
    if (cl === q) return 0;
    if (cl.startsWith(q)) return 1;
    if (nl.startsWith(q)) return 2;
    if (nl.split(/[\s-]+/).some(w => w.startsWith(q))) return 3;
    if (nl.includes(q)) return 4;
    return 9;
  };
  return stations.map(s => [score(s), s]).filter(([sc]) => sc < 9).sort((a, b) => a[0] - b[0] || a[1][1].localeCompare(b[1][1])).slice(0, 8).map(x => x[1]);
}
function showStation() {
  const v = $('#station-code').value.trim().toUpperCase(), hit = stations?.find(([c]) => c === v);
  $('#station-name').value = hit ? hit[1] : (v && stations ? 'Not a station code yet' : '');
}
function pickStation([code, name]) {
  const inp = $('#station-code');
  inp.value = code; editing = true; closeStations(); showStation();
  inp.dispatchEvent(new Event('change', { bubbles: true }));
}
function closeStations() { $('#station-list').hidden = true; $('#station-code').setAttribute('aria-expanded', 'false'); stationPick = -1; }
function renderStations() {
  const ul = $('#station-list'), list = stationMatches($('#station-code').value);
  ul.innerHTML = '';
  list.forEach((s, i) => {
    const li = document.createElement('li'), b = document.createElement('b'), sp = document.createElement('span');
    li.setAttribute('role', 'option'); li.id = 'stn-' + i; li.setAttribute('aria-selected', String(i === stationPick));
    b.textContent = s[0]; sp.textContent = s[1]; li.append(b, sp);
    li.addEventListener('pointerdown', e => { e.preventDefault(); pickStation(s); });
    ul.append(li);
  });
  ul.hidden = !list.length || (list.length === 1 && list[0][0] === $('#station-code').value.trim().toUpperCase());
  $('#station-code').setAttribute('aria-expanded', String(!ul.hidden));
  return list;
}
$('#station-code').addEventListener('focus', async () => { await loadStations(); renderStations(); });
$('#station-code').addEventListener('input', () => { stationPick = -1; showStation(); renderStations(); });
$('#station-code').addEventListener('blur', () => setTimeout(closeStations, 150));
$('#station-code').addEventListener('keydown', e => {
  const list = stationMatches($('#station-code').value);
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault(); if (!list.length) return;
    stationPick = (stationPick + (e.key === 'ArrowDown' ? 1 : list.length - 1)) % list.length; renderStations();
  } else if (e.key === 'Enter' && !$('#station-list').hidden && list.length) {
    e.preventDefault(); pickStation(list[Math.max(0, stationPick)]);
  } else if (e.key === 'Escape') closeStations();
});const shareMsg = t => { $('#share-result').textContent = t; setTimeout(() => $('#share-result').textContent = '', 6000); };
$('#share-make').onclick = async () => { try { await api('POST', '/api/share', { action: 'create' }); shareMsg('Link made: copy it below'); refresh(); } catch (e) { shareMsg('Error: ' + e.message); } };
$('#share-stop').onclick = async () => { if (!confirm('Switch off every tracking link?')) return; try { await api('POST', '/api/share', { action: 'stop' }); shareMsg('All links switched off'); refresh(); } catch (e) { shareMsg('Error: ' + e.message); } };
$('#add-bin').onclick = () => { editing = true; binRow(); };
$('#add-flight').onclick = () => { editing = true; flightRow(); };
$('#add-holiday').onclick = () => { editing = true; holidayRow(); };
for (const b of $$('.preview-btn')) b.onclick = async () => {
  const out = b.nextElementSibling;
  try { await api('POST', '/api/preview', { key: b.dataset.preview, seconds: 30 }); out.textContent = 'On the display for 30 s'; refresh(); }
  catch (err) { out.textContent = 'Error: ' + err.message; }
  setTimeout(() => out.textContent = '', 5000);
};
$('#msg-form').onsubmit = async e => {
  e.preventDefault();
  await api('POST', '/api/messages', { text: $('#msg-text').value, color: $('#msg-color').value, minutes: +$('#msg-minutes').value, alert: $('#msg-alert').checked });
  $('#msg-text').value = ''; refresh();
};
$('#fw-form').onsubmit = async e => {
  e.preventDefault();
  const file = $('#fw-file').files[0];
  try {
    const m = await api('POST', '/api/firmware?version=' + encodeURIComponent($('#fw-version').value), undefined, await file.arrayBuffer());
    $('#fw-result').textContent = 'Uploaded ' + m.version; refresh();
  } catch (err) { $('#fw-result').textContent = 'Error: ' + err.message; }
};

for (const c of $$('input[type=checkbox]')) c.setAttribute('role', 'switch');
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
refresh();
followLive();
setInterval(() => { showStale(); if (!waiting) refresh(); }, 2000);
$('#stale-reload').onclick = () => location.reload();
