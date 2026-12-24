// Serves the board's Wi-Fi setup page on this PC with a pretend board behind it:
//   node tools/preview_setup_page.cjs [port]     then open http://localhost:8080
// The password "wrongpass" fails; anything else joins after 3 s.
const fs = require('fs'), http = require('http'), path = require('path');
const src = fs.readFileSync(path.join(__dirname, '..', 'src', 'setup_page.h'), 'utf8');
const page = src.match(/R"HTML\(([\s\S]*)\)HTML"/)[1];
const s = { stage: 'waiting', message: '', current: 'Old network', scanning: true, networks: [] };
const found = [{ ssid: 'Neighbour', rssi: -82, open: false }, { ssid: 'Home & <b>Away</b>', rssi: -48, open: false }, { ssid: 'Cafe', rssi: -70, open: true }];
const scan = () => { s.scanning = true; setTimeout(() => { s.scanning = false; s.networks = found; }, 1500); };
scan();
http.createServer((q, r) => {
  const json = (c, o) => { r.writeHead(c, { 'Content-Type': 'application/json' }); r.end(JSON.stringify(o)); };
  if (q.url === '/') { r.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }); return r.end(page); }
  if (q.url === '/status') return json(200, s);
  let body = '';
  q.on('data', d => body += d).on('end', () => {
    if (q.url === '/scan') { scan(); return json(200, { ok: true }); }
    if (q.url === '/cancel') return json(200, { ok: true });
    if (q.url !== '/join') { r.writeHead(302, { Location: '/' }); return r.end(); }
    const f = new URLSearchParams(body);
    console.log('join', JSON.stringify(f.get('ssid')), f.get('pass').length + ' character password');
    s.stage = 'trying'; s.message = '';
    setTimeout(() => {
      const bad = f.get('pass') === 'wrongpass';
      s.stage = bad ? 'failed' : 'saved';
      s.message = bad ? "The password doesn't look right. Nothing has been changed." : 'Joined, and the Pi answers. The display is restarting.';
    }, 3000);
    json(200, { ok: true });
  });
}).listen(+process.argv[2] || 8080, () => console.log('http://localhost:' + (+process.argv[2] || 8080)));
