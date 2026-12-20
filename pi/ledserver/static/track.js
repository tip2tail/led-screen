'use strict';
// Family flight tracker: read-only, refreshes every 30 seconds.
const $ = s => document.querySelector(s);
let viewer = false;
const time = iso => new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
const day = iso => new Date(iso).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });

function kv(rows) {
  const dl = $('#t-facts'); dl.innerHTML = '';
  for (const [k, v] of rows) { const dt = document.createElement('dt'), dd = document.createElement('dd'); dt.textContent = k; dd.textContent = v; dl.append(dt, dd); }
}

async function load() {
  // a family share link is /t/<token>; signed in, it's /track
  const shared = location.pathname.startsWith('/t/');
  const r = await fetch(shared ? location.pathname.replace(/\/$/, '') + '/data' : '/api/track', { credentials: 'same-origin' });
  if (shared && r.status === 404) { $('#t-none').hidden = false; $('#t-none').firstElementChild.textContent = 'This tracking link has expired or been switched off.'; $('#t-main').hidden = true; return; }
  if (r.status === 401) { $('#t-login').hidden = false; $('#t-main').hidden = true; return; }
  const f = (await r.json()).flight;
  $('#t-none').hidden = !!f; $('#t-main').hidden = !f;
  if (!f) return;
  $('#t-title').textContent = f.flight + (f.airline ? ' (' + f.airline + ')' : '');
  $('#t-from').textContent = f.from; $('#t-from-city').textContent = f.from_city;
  $('#t-to').textContent = f.to; $('#t-to-city').textContent = f.to_city;
  const live = f.live, now = Date.now(), dep = new Date(f.departs), arr = new Date(f.arrives);
  let pct = 0, state;
  if (live && !live.on_ground && live.alt_ft > 500) {
    pct = live.pct;
    state = 'In the air: ' + (live.eta_min != null ? (live.eta_min >= 60 ? Math.floor(live.eta_min / 60) + ' h ' + live.eta_min % 60 + ' min' : live.eta_min + ' min') + ' to go' : live.left_km + ' km to go');
  } else if (now < dep) {
    const m = Math.round((dep - now) / 60000);
    state = m > 1440 ? 'Departs ' + day(f.departs) + ' at ' + time(f.departs) : m > 60 ? 'Departs in ' + Math.floor(m / 60) + ' h ' + m % 60 + ' min' : 'Departs in ' + m + ' min';
  } else if (live && live.on_ground && now > dep + 20 * 60000) {
    pct = 100; state = 'Landed';
  } else {
    pct = now > arr ? 100 : 0; state = now > arr ? 'Should have landed' : 'Taking off soon (or not picked up by the receivers yet)';
  }
  $('#t-state').textContent = state;
  const x = 15 + 270 * pct / 100;
  $('#t-plane').setAttribute('x', x); $('#t-done').setAttribute('x2', x);
  const rows = [['Departs', day(f.departs) + ' ' + time(f.departs)], ['Lands (estimate)', time(f.arrives)]];
  if (f.status) rows.push(['Status', f.status]);
  if (live) rows.push(['Height', live.on_ground ? 'on the ground' : live.alt_ft.toLocaleString('en-GB') + ' ft'], ['Speed', Math.round(live.gs_kt * 1.852) + ' km/h'], ['Distance left', live.left_km + ' km']);
  kv(rows);
  $('#t-updated').textContent = 'Updated ' + new Date().toLocaleTimeString('en-GB') + (live ? '. Position from adsb.fi volunteer receivers; over the sea it can drop out for a while.' : '');
  if (!viewer) { viewer = true; await LedViewer.start($('#led')); }
  LedViewer.show(f.screen, 128);
}
load(); setInterval(load, 30000);
