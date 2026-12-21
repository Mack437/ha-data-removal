"""Ingress web UI + scheduler. Stdlib only, no external requests."""
import html, json, os, subprocess, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import engine

DATA = os.environ.get("DATA_DIR", "/data")
OPTS_PATH = os.environ.get("OPTIONS_PATH", os.path.join(DATA, "options.json"))
store = engine.Store(DATA)
store.seed(engine.load_registry())

def options():
    try:
        with open(OPTS_PATH) as f: return json.load(f)
    except Exception:
        return {"dry_run": True, "sends_per_day": 15}

def identity(o):
    return {"full_name": o.get("full_name", ""), "aliases": o.get("aliases") or [],
            "email": o.get("email", ""), "city": o.get("city", ""),
            "state": o.get("state", "MN"), "zip": o.get("zip", ""),
            "address": o.get("address", ""), "phone": o.get("phone", ""),
            "date_of_birth": o.get("date_of_birth", "")}

def run_batch():
    o = options(); ident = identity(o)
    if not ident["full_name"] or not ident["email"]:
        store.log("batch skipped: identity not configured"); return []
    batch = store.next_batch(int(o.get("sends_per_day", 15)))
    done = []
    for b in batch:
        try:
            result, _ = engine.send_letter(o, ident, b)
            if result == "sent":
                store.mark_sent(b["domain"], ident["state"])
            store.log(f"{result}: {b['domain']}")
            done.append((b["domain"], result))
            if result == "sent": time.sleep(20)  # pacing jitter base
        except Exception as e:
            store.log(f"send failed {b['domain']}: {type(e).__name__}")
    # chase overdue
    for b in store.overdue():
        store.add_waiting(b["domain"], "deadline_overdue",
                          f"No confirmation by deadline {b['deadline']}; chase/complaint decision")
    # form automation (optional, gated)
    if o.get("form_automation"):
        jobs = [dict(r) for r in store.db.execute(
            "SELECT domain,name,opt_out_url FROM brokers WHERE status='queued' "
            "AND method='form' LIMIT 5")]
        if jobs:
            jf = os.path.join(DATA, "form_jobs.json")
            with open(jf, "w") as f:
                json.dump({"identity": ident, "jobs": jobs,
                           "dry_run": bool(o.get("dry_run", True)),
                           "capsolver_api_key": o.get("capsolver_api_key", "")}, f)
            try:
                subprocess.run(["node", "/app/form-runner/runner.js", jf,
                                os.path.join(DATA, "form_results.json")],
                               timeout=900, check=False)
                with open(os.path.join(DATA, "form_results.json")) as f:
                    for r in json.load(f):
                        if r["result"] == "submitted":
                            store.mark_sent(r["domain"], ident["state"])
                        elif r["result"] in ("captcha", "needs_dob", "attestation", "blocked"):
                            store.add_waiting(r["domain"], r["result"],
                                              r.get("detail", ""), r.get("url"))
                        store.log(f"form {r['domain']}: {r['result']}")
            except Exception as e:
                store.log(f"form runner error: {type(e).__name__}")
    try: engine.poll_replies(o, store)
    except Exception as e: store.log(f"imap poll error: {type(e).__name__}")
    return done

def scheduler():
    last = None
    while True:
        now = datetime.now()
        if last != now.date() and now.hour >= 9:
            last = now.date()
            try: run_batch()
            except Exception as e: store.log(f"batch error: {type(e).__name__}")
        time.sleep(300)

CSS = """body{font-family:-apple-system,system-ui,sans-serif;margin:0;color:#fff;
background:linear-gradient(160deg,#000308,#020814 48%,#00040c);min-height:100vh}
.wrap{max-width:980px;margin:auto;padding:20px}h1{font-size:26px}
.card{background:rgba(8,18,38,.46);backdrop-filter:blur(20px) saturate(180%);
border:1px solid rgba(255,255,255,.22);border-radius:22px;padding:16px;margin:12px 0;
box-shadow:inset 0 1px 0 rgba(255,255,255,.35)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px}
.num{font-size:30px;font-weight:700}.lbl{color:#9fd0ff;font-size:13px}
a{color:#64d2ff}pre{white-space:pre-wrap;font-size:13px;color:#dbeafe}
.badge{background:#0a84ff;border-radius:999px;padding:2px 10px;font-size:12px}"""

def page():
    o = options(); counts = store.counts(); waiting = store.waiting()
    batch = store.next_batch(int(o.get("sends_per_day", 15)))
    ident = identity(o)
    preview = ""
    if batch and ident["full_name"]:
        preview = html.escape(engine.build_letter(ident, batch[0]))
    cards = "".join(f"<div class='card'><div class='num'>{counts.get(s,0)}</div>"
                    f"<div class='lbl'>{s.replace('_',' ')}</div></div>"
                    for s in engine.STATUSES)
    wait = "".join(f"<li><b>{html.escape(w['domain'])}</b> — {html.escape(w['kind'])}: "
                   f"{html.escape(w['detail'] or '')} "
                   + (f"<a href='{html.escape(w['url'])}' target='_blank' rel='noopener'>open</a>"
                      if w["url"] else "") + "</li>" for w in waiting) or "<li>Nothing waiting on you.</li>"
    nxt = "".join(f"<li>{html.escape(b['name'])} ({html.escape(b['domain'])})</li>"
                  for b in batch) or "<li>Queue empty.</li>"
    act = "".join(f"<li>{html.escape(r['ts'][:16])} — {html.escape(r['msg'])}</li>"
                  for r in store.db.execute(
                      "SELECT * FROM activity ORDER BY id DESC LIMIT 20"))
    mode = "DRY RUN — nothing sends" if o.get("dry_run", True) else "LIVE"
    return f"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content='width=device-width,initial-scale=1'>
<title>Data Removal</title><style>{CSS}</style></head><body><div class=wrap>
<h1>Data Removal <span class=badge>{mode}</span></h1>
<div class=grid>{cards}</div>
<div class=card><h2>Waiting on you ({len(waiting)})</h2><ul>{wait}</ul></div>
<div class=card><h2>Next batch preview</h2><ul>{nxt}</ul><pre>{preview}</pre></div>
<div class=card><h2>Recent activity</h2><ul>{act}</ul></div>
</div></body></html>"""

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = page().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass

if __name__ == "__main__":
    threading.Thread(target=scheduler, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8099"))), H).serve_forever()
