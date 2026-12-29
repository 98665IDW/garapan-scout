#!/usr/bin/env python3
"""Garapan Scout web UI — stdlib only, phone-first, runs on the Sprite."""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import scout as S

# The demo URL is public, so Scout calls are rate-limited: one real
# connector search per cooldown window protects the owner's free Tavily
# credits from strangers mashing the button.
SCOUT_COOLDOWN_SECONDS = int(os.environ.get("GARAPAN_SCOUT_COOLDOWN", "600"))
_last_scout_at = 0.0
_scout_lock = threading.Lock()

PAGE = """<!doctype html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Garapan Scout 🎄</title><style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,sans-serif;background:#0b2e1f;color:#f5f0e1}
header{padding:20px 16px 8px;text-align:center}h1{margin:0;font-size:30px}
.sub{opacity:.85;font-size:14px}.wrap{max-width:720px;margin:auto;padding:12px}
.today{background:#7a1220;border:3px dashed #ffd166;border-radius:16px;padding:16px;font-size:17px;line-height:1.5}
button{background:#ffd166;color:#3a2400;border:0;border-radius:12px;padding:14px 18px;
font-size:16px;font-weight:700;width:100%;margin:12px 0;cursor:pointer}
.card{background:#123f2a;border:1px solid #2c6e4c;border-radius:14px;padding:14px;margin:10px 0}
.top{display:flex;justify-content:space-between;gap:10px}.name{font-weight:700;font-size:17px}
.score{font-size:22px;font-weight:800;white-space:nowrap}.meta{opacity:.9;font-size:14px;margin-top:4px}
.reasons{font-size:13px;opacity:.85;margin:8px 0 0;padding-left:18px}
.GAS{color:#7CFC9B}.HATI-HATI{color:#ffd166}.SKIP,.LEWAT{color:#ff8f8f}
a{color:#9be7ff}footer{text-align:center;opacity:.7;font-size:12px;padding:18px}
#msg{white-space:pre-wrap;font-size:14px;background:#081f15;border-radius:12px;padding:12px;display:none}
</style></head><body>
<header><h1>🎄 Garapan Scout</h1>
<div class="sub">Agent pribadi di Fly Sprite (mirror demo di Vercel) · ingat deadline · nilai gratis/deposit · satu next step</div></header>
<div class="wrap">
<div class="today" id="today">Memuat…</div>
<button id="scoutBtn">🔭 Scout garapan baru (via Sprites connector)</button>
<div id="msg"></div><div id="list"></div>
<footer>Tanpa model berbayar · API key connector tidak pernah masuk Sprite · deposit = auto SKIP</footer>
</div><script>
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function load(){
 const d=await (await fetch('/api/today')).json();
 document.getElementById('today').textContent='⭐ '+d.answer;
 document.getElementById('list').innerHTML=d.ranked.map(g=>`
  <div class="card"><div class="top"><div class="name">${esc(g.name)}</div>
  <div class="score ${esc(g.label)}">${g.score}<small>/100 ${esc(g.label)}</small></div></div>
  <div class="meta">⏳ ${g.days_left} hari lagi (${esc(g.deadline)}) · 💰 $${Number(g.prize_usd).toLocaleString()} ·
  ${g.cost==='free'?'✅ gratis':g.cost==='deposit'?'⛔ deposit':'❓ biaya belum jelas'} · ${esc(g.status)} · via ${esc(g.source)}
  ${g.url?`· <a href="${esc(g.url)}" target="_blank" rel="noopener">link</a>`:''}</div>
  <ul class="reasons">${g.reasons.map(r=>`<li>${esc(r)}</li>`).join('')}</ul>
  ${g.next_step?`<div class="meta">➡️ ${esc(g.next_step)}</div>`:''}</div>`).join('');
}
document.getElementById('scoutBtn').onclick=async()=>{
 const m=document.getElementById('msg');m.style.display='block';m.textContent='Scouting via connector…';
 const d=await (await fetch('/api/scout',{method:'POST'})).json();
 m.textContent=d.provider?`Via connector ${d.provider}: ${d.added} kandidat baru disimpan.`
   :'Connector belum terhubung:\\n'+d.errors.join('\\n');
 load();
};
load();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/today":
            self._json(S.today_answer(S.load()))
        elif path == "/health":
            self._json({"ok": True, "agent": "garapan-scout"})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/scout":
            global _last_scout_at
            with _scout_lock:
                wait = SCOUT_COOLDOWN_SECONDS - (time.time() - _last_scout_at)
                if _last_scout_at and wait > 0:
                    self._json({"provider": None, "added": 0, "found": 0,
                                "errors": [f"Scout baru saja jalan. Coba lagi "
                                           f"dalam {int(wait // 60) + 1} menit "
                                           f"(hemat kredit gratis pemilik)."]})
                    return
                _last_scout_at = time.time()
            result = S.scout()
            added = 0
            if result["provider"]:
                items = S.load()
                known = {g.id for g in items}
                for c in result["candidates"]:
                    if c.id not in known:
                        items.append(c); added += 1
                S.save(items)
            self._json({"provider": result["provider"], "added": added,
                        "found": len(result["candidates"]), "errors": result["errors"]})
        elif path == "/api/add" and os.environ.get("GARAPAN_ALLOW_ADD") != "1":
            # Public demo: strangers must not write to the owner's list.
            self._json({"error": "add disabled on public demo"}, 403)
        elif path == "/api/add":
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length) or b"{}")
            g = S.Garapan(**{k: v for k, v in data.items()
                             if k in S.Garapan.__dataclass_fields__})
            items = S.load(); items.append(g); S.save(items)
            v = S.score(g)
            self._json({"added": g.name, "score": v.score, "label": v.label})
        else:
            self._json({"error": "not found"}, 404)

    def log_message(self, *args):
        pass


def serve(port=8080):
    print(f"Garapan Scout jalan di http://0.0.0.0:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    serve()
