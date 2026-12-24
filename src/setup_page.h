// The Wi-Fi setup page, served from the board's own hotspot. It must be complete
// in itself: a phone on the hotspot has no internet. Preview it on a PC with
// a pretend board: node tools/preview_setup_page.cjs
#pragma once
#include <pgmspace.h>

static const char kSetupPage[] PROGMEM = R"HTML(<!DOCTYPE html>
<html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LED display Wi-Fi</title>
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:#0f1216;color:#eef2f6;font:17px/1.45 system-ui,sans-serif}
main{max-width:460px;margin:0 auto;padding:24px 18px 40px}
h1{font-size:24px;margin:0 0 6px}
p{margin:0 0 16px;color:#a9b4c0}
#list{display:grid;gap:8px;margin:0 0 12px;padding:0;border:0;min-width:0}
legend{font-weight:600;padding:0;margin-bottom:8px}
.net{display:flex;align-items:center;gap:12px;min-height:50px;padding:0 14px;background:#1a1f26;border:1px solid #303844;border-radius:10px}
.net:has(input:checked){border-color:#5aa2ff;background:#182536}
.net:has(input:focus-visible){outline:2px solid #ffb31a;outline-offset:2px}
.net input{width:20px;height:20px;margin:0;flex:none;accent-color:#5aa2ff}
.net span{flex:1;min-width:0;overflow-wrap:anywhere}
.net small{color:#a9b4c0;white-space:nowrap}
label.f{display:block;margin:14px 0 6px;font-weight:600}
input.t{width:100%;min-height:50px;padding:0 14px;font:inherit;color:inherit;background:#1a1f26;border:1px solid #46505e;border-radius:10px}
.show{display:flex;align-items:center;gap:10px;min-height:44px}
.show input{width:20px;height:20px;margin:0}
button{width:100%;min-height:50px;font:inherit;font-weight:600;border-radius:10px;border:1px solid #46505e;background:none;color:#eef2f6;margin-top:10px}
button.go{background:#2f7de1;border-color:#2f7de1;color:#fff}
button:disabled{opacity:.5}
#msg{margin:14px 0 0;padding:12px 14px;border-radius:10px;background:#1a1f26;color:#eef2f6}
#msg.bad{background:#40191a}#msg.good{background:#14351f}
[hidden]{display:none!important}
</style></head><body><main>
<h1>Connect the display to Wi-Fi</h1>
<p id="now"></p>
<form id="form">
<fieldset id="list"><legend>Networks nearby</legend></fieldset>
<button type="button" id="again">Look again</button>
<div id="nameBox" hidden><label class="f" for="name">Network name</label><input class="t" id="name" maxlength="32" autocapitalize="none" autocorrect="off" spellcheck="false"></div>
<div id="passBox"><label class="f" for="pass">Wi-Fi password</label><input class="t" id="pass" type="password" maxlength="63" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false">
<label class="show"><input type="checkbox" id="show"> Show password</label></div>
<button class="go" id="go">Connect</button>
<button type="button" id="cancel">Cancel and keep the current network</button>
</form>
<div id="msg" role="status" hidden></div>
</main><script>
const $=i=>document.getElementById(i);let picked='',seen='',busy=false,over=false,misses=0;
const post=(u,b)=>fetch(u,{method:'POST',body:new URLSearchParams(b||{})}).then(async r=>{const d=await r.json();if(!r.ok)throw Error(d.error);return d});
function say(t,c){$('msg').hidden=!t;$('msg').textContent=t||'';$('msg').className=c||''}
function lock(on){busy=on;for(const e of $('form').elements)e.disabled=on}
function row(v,text,note,open){const l=document.createElement('label'),i=document.createElement('input'),s=document.createElement('span'),n=document.createElement('small');
l.className='net';i.type='radio';i.name='net';i.value=v;i.checked=picked===v;i.onchange=()=>{picked=v;choose(open)};s.textContent=text;n.textContent=note;l.append(i,s,n);return l}
function choose(open){$('nameBox').hidden=picked!=='*';$('passBox').hidden=!!open;if(open)$('pass').value=''}
function draw(nets,scanning){const k=JSON.stringify([nets.map(n=>[n.ssid,n.open]),scanning]);if(k===seen||busy)return;seen=k;
const box=$('list');while(box.children.length>1)box.lastChild.remove();
nets.sort((a,b)=>b.rssi-a.rssi);
for(const n of nets)box.append(row('='+n.ssid,n.ssid,(n.open?'open, ':'')+(n.rssi>-60?'strong':n.rssi>-75?'OK':'weak'),n.open));
if(!nets.length){const p=document.createElement('p');p.textContent=scanning?'Looking...':'None found. The display only uses 2.4 GHz Wi-Fi.';box.append(p)}
box.append(row('*','Another network...','',false));$('again').disabled=scanning;$('again').textContent=scanning?'Looking...':'Look again'}
async function tick(){if(over)return;try{const s=await(await fetch('/status',{signal:AbortSignal.timeout(4000)})).json();misses=0;
$('now').textContent='It is set to use '+s.current+' now. That only changes once a new network works.';
if(s.stage==='trying'){if(!busy)lock(true);say('Joining... this can take 20 seconds.')}
else if(s.stage==='saved'){over=true;lock(true);say(s.message+' You can close this page.','good')}
else{if(busy){lock(false);seen=''}draw(s.networks,s.scanning);if(s.stage==='failed'&&!$('msg').dataset.mine)say(s.message,'bad')}
}catch(e){if(++misses>3)say(busy?'Lost the display. If its screen says "Wi-Fi saved", it worked. If not, rejoin LED-Display and reload this page.':'Lost the display. Rejoin LED-Display and reload this page.')}
setTimeout(tick,1000)}
$('show').onchange=()=>$('pass').type=$('show').checked?'text':'password';
$('again').onclick=()=>{$('again').disabled=true;post('/scan').catch(()=>{})};
$('cancel').onclick=async()=>{try{await post('/cancel');over=true;lock(true);say('Cancelled. The display is restarting on its old network.')}catch(e){say(e.message,'bad')}};
$('form').onsubmit=async e=>{e.preventDefault();const ssid=picked==='*'?$('name').value:picked.slice(1);const pass=$('passBox').hidden?'':$('pass').value;
$('msg').dataset.mine='1';if(!ssid)return say('Pick a network first.','bad');if(pass&&pass.length<8)return say('Wi-Fi passwords are at least 8 characters long.','bad');
lock(true);say('Joining... this can take 20 seconds.');
try{await post('/join',{ssid,pass});delete $('msg').dataset.mine}catch(e){lock(false);say(e.message||'No answer from the display. Try again.','bad')}};
tick();
</script></body></html>
)HTML";
