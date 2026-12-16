/* GTS NX bridge: relays commands from a local relay (relay.py) to GTS NX's
   in-app API channel and sends the answers back. Loaded by a SmartTools page.
   It only talks to 127.0.0.1 and does nothing if the relay is not running. */
(function () {
'use strict';
if (window.__NX_BRIDGE__) return;
window.__NX_BRIDGE__ = true;

var BASE = 'http://127.0.0.1:10124';
var SEP = '\x01';
var RES = 'nx-api-res:';
var wv = window.chrome && window.chrome.webview;
var waits = {};
var badge = null;

function status(text, color) {
  try {
    if (!badge) {
      if (!document.body) return;
      badge = document.createElement('div');
      badge.style.cssText = 'position:fixed;left:8px;bottom:8px;z-index:2147483647;' +
        'padding:3px 9px;border-radius:10px;font:11px/1.4 sans-serif;color:#fff;' +
        'opacity:.85;pointer-events:none';
      document.body.appendChild(badge);
    }
    badge.textContent = 'Bridge: ' + text;
    badge.style.background = color;
  } catch (e) { }
}

function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

if (!wv) { status('no GTS NX host', '#888'); return; }

wv.addEventListener('message', function (e) {
  var s = e && e.data;
  if (typeof s !== 'string' || s.indexOf(RES) !== 0) return;
  var body = s.slice(RES.length), cut = body.indexOf(SEP);
  if (cut < 0) return;
  var done = waits[body.slice(0, cut)];
  if (!done) return;                       // not one of ours
  delete waits[body.slice(0, cut)];
  done(body.slice(cut + 1));
});

function callHost(cmd) {
  return new Promise(function (resolve) {
    var timer = setTimeout(function () {
      delete waits[cmd.id];
      resolve({ id: cmd.id, error: 'GTS NX did not answer in time' });
    }, cmd.timeout_ms || 120000);
    waits[cmd.id] = function (text) { clearTimeout(timer); resolve({ id: cmd.id, text: text }); };
    try {
      wv.postMessage('nx-api:' + cmd.id + SEP + cmd.op + SEP + (cmd.target || '') + SEP +
        (cmd.body == null ? '' : cmd.body));
    } catch (err) {
      clearTimeout(timer);
      delete waits[cmd.id];
      resolve({ id: cmd.id, error: 'postMessage failed: ' + (err && err.message || err) });
    }
  });
}

async function loop() {
  var pageName = encodeURIComponent(location.pathname.split('/').pop() || '');
  for (;;) {
    try {
      var r = await fetch(BASE + '/bridge/poll?page=' + pageName, { cache: 'no-store' });
      if (r.status === 200) {
        var cmd = await r.json();
        status('working', '#e8722a');
        var out = await callHost(cmd);
        await fetch(BASE + '/bridge/result', {
          method: 'POST', headers: { 'Content-Type': 'text/plain' }, body: JSON.stringify(out)
        });
      }
      status('connected', '#2e9e5b');
    } catch (e) {
      status('relay offline', '#888');
      await sleep(3000);
    }
  }
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', loop);
else loop();
})();
