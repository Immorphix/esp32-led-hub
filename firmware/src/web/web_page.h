// Встроенная страница веб-мастера (только шлюз).
#pragma once

#if defined(ROLE_GATEWAY) || defined(ROLE_ALLINONE)

#include "config.h"

const char WEB_PAGE_HTML[] =
R"LEDHUB(<!doctype html>
<html lang="ru"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LED Hub</title>
<style>
:root{--bg:#1e1e1e;--alt:#2d2d2d;--fg:#fff;--muted:#aaa;--dim:#888;--border:#555;--ok:#0f0;--warn:#fa0;--err:#f44;--info:#0af}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.4 "Segoe UI",system-ui,sans-serif}
header{padding:12px 16px;border-bottom:1px solid var(--border);display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
h1{font-size:18px;margin:0}
.meta{color:var(--muted);font-size:12px}
main{padding:16px;display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(320px,1fr))}
.card{background:var(--alt);border:1px solid var(--border);border-radius:8px;padding:12px}
.card h2{font-size:15px;margin:0 0 4px;display:flex;justify-content:space-between;align-items:center;gap:8px}
.dot{width:9px;height:9px;border-radius:50%;display:inline-block;margin-right:6px;background:var(--err)}
.dot.on{background:var(--ok)}
.kv{color:var(--muted);font-size:12px;margin:2px 0}
.strip{border-top:1px solid var(--border);margin-top:8px;padding-top:8px}
.row{display:flex;gap:8px;align-items:center;margin:6px 0;flex-wrap:wrap}
button{background:#3a3a3a;color:var(--fg);border:1px solid var(--border);border-radius:6px;padding:6px 10px;cursor:pointer}
button:hover{background:#484848}
button.on{background:#1f4f1f;border-color:#2f7f2f}
button.off{background:#4f1f1f;border-color:#7f2f2f}
input[type=range]{flex:1;min-width:100px;accent-color:#0af}
input[type=color]{width:40px;height:30px;background:none;border:1px solid var(--border);border-radius:4px}
.badge{font-size:11px;color:var(--muted);border:1px solid var(--border);border-radius:10px;padding:1px 8px;white-space:nowrap}
.log{margin:0 16px 16px;padding:10px;background:var(--alt);border:1px solid var(--border);border-radius:8px;color:var(--muted);font-family:Consolas,monospace;font-size:12px;min-height:38px;white-space:pre-wrap}
</style></head><body>
<header><h1>LED Hub</h1><span class="meta" id="meta">подключение…</span></header>
<main id="nodes"></main>
<div class="log" id="log">готов</div>
<script>
const TOKEN = "__LEDHUB_TOKEN__";
const $ = (s, r=document) => r.querySelector(s);
function log(t){ $('#log').textContent = new Date().toLocaleTimeString() + '  ' + t; }
function el(tag, cls, text){ const e=document.createElement(tag); if(cls) e.className=cls; if(text!=null) e.textContent=text; return e; }
async function cmd(params){
  const q = new URLSearchParams(params);
  try{
    const r = await fetch('/api/cmd?' + q, {cache:'no-store', headers:{'X-LEDHub-Token':TOKEN}});
    const j = await r.json().catch(() => ({}));
    log((r.ok && j.ok) ? ('OK ' + params.action + ' node=' + params.node + ' strip=' + params.strip) : ('ошибка: ' + (j.error || r.status)));
  }catch(e){ log('сеть: ' + e); }
}
function stripBlock(node, s){
  const box = el('div','strip');
  const head = el('div','row');
  head.append(el('b', null, 'Лента ' + s.id));
  head.append(el('span','badge', s.power ? 'вкл' : 'выкл'));
  const ble = el('span','badge', s.ble ? 'BLE' : 'нет BLE');
  ble.style.color = s.ble ? '#00ff00' : '#ff4444';
  head.append(ble);
  head.append(el('span','badge', 'bri ' + s.bright + '%'));
  box.append(head);

  const row1 = el('div','row');
  const on = el('button','on','Вкл'); on.onclick = () => cmd({node:node.id, strip:s.id, action:'on'});
  const off = el('button','off','Выкл'); off.onclick = () => cmd({node:node.id, strip:s.id, action:'off'});
  row1.append(on, off); box.append(row1);

  const hex = '#' + [s.r,s.g,s.b].map(v => Number(v).toString(16).padStart(2,'0')).join('');
  const row2 = el('div','row');
  const color = document.createElement('input'); color.type='color'; color.value = hex;
  const apply = el('button', null, 'Цвет');
  apply.onclick = () => {
    const v = color.value;
    cmd({node:node.id, strip:s.id, action:'rgb',
         r:parseInt(v.slice(1,3),16), g:parseInt(v.slice(3,5),16), b:parseInt(v.slice(5,7),16)});
  };
  row2.append(color, apply); box.append(row2);

  const row3 = el('div','row');
  const range = document.createElement('input'); range.type='range'; range.min=0; range.max=100; range.value=s.bright;
  const val = el('span','badge', s.bright + '%');
  range.oninput = () => val.textContent = range.value + '%';
  range.onchange = () => cmd({node:node.id, strip:s.id, action:'bri', value:range.value});
  row3.append(range, val); box.append(row3);
  return box;
}
function nodeCard(node){
  const card = el('div','card');
  const h = el('h2');
  const title = el('span');
  title.append(el('span','dot' + (node.online ? ' on' : '')), el('span', null, 'Узел ' + node.id));
  h.append(title, el('span','badge', node.online ? 'ONLINE' : 'OFFLINE'));
  card.append(h);
  card.append(el('div','kv', 'MAC ' + node.mac + '   RSSI ' + node.rssi + ' dBm'));
  card.append(el('div','kv', 'fw ' + node.fw + '   uptime ' + node.uptime + ' c'));
  card.append(el('div','kv', 'status ' + (node.hasStatus ? ('свежий, ' + node.lastStatusAge + ' мс') : 'нет данных')));
  const bleCount = (node.strips || []).filter(s => s.ble).length;
  card.append(el('div','kv', 'ESP-NOW online, BLE: ' + bleCount + '/' + (node.strips || []).length));
  const all = el('div','row');
  const glo = el('button','on','Весь узел Вкл'); glo.onclick = () => cmd({node:node.id, strip:0, action:'on'});
  const gff = el('button','off','Весь узел Выкл'); gff.onclick = () => cmd({node:node.id, strip:0, action:'off'});
  all.append(glo, gff); card.append(all);
  (node.strips || []).forEach(s => card.append(stripBlock(node, s)));
  return card;
}
function applyState(j){
  const lan = j.sta_ip && j.sta_ip !== '0.0.0.0' ? ' · LAN ' + j.sta_ip : '';
  $('#meta').textContent = 'uptime ' + (j.uptime || 0) + ' c · heap ' + Math.round((j.heap || 0)/1024) + ' КБ · узлов ' + (j.nodes || []).length + lan;
  const ae = document.activeElement;
  const editing = ae && ae.tagName === 'INPUT' && ae.closest('#nodes');
  if (!editing) {
    const root = $('#nodes'); root.replaceChildren();
    (j.nodes || []).forEach(n => root.append(nodeCard(n)));
  }
}
async function refresh(){
  try{
    const r = await fetch('/api/state', {cache:'no-store', headers:{'X-LEDHub-Token':TOKEN}});
    if(!r.ok) throw new Error(r.status);
    const j = await r.json();
    applyState(j);
  }catch(e){ $('#meta').textContent = 'нет связи: ' + e; }
}
let pollTimer = null;
let ws = null;
function startPolling(){ if(!pollTimer) pollTimer = setInterval(refresh, 2000); }
function stopPolling(){ if(pollTimer){ clearInterval(pollTimer); pollTimer = null; } }
function connectWs(){
  try{
    const url = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws';
    ws = new WebSocket(url);
    ws.onopen = () => stopPolling();
    ws.onmessage = ev => { try{ applyState(JSON.parse(ev.data)); }catch(e){} };
    ws.onclose = () => { ws = null; startPolling(); setTimeout(connectWs, 3000); };
    ws.onerror = () => { try{ if(ws) ws.close(); }catch(e){} };
  }catch(e){ startPolling(); setTimeout(connectWs, 3000); }
}
refresh(); startPolling(); connectWs();
</script></body></html>)LEDHUB";

#endif  // ROLE_GATEWAY
