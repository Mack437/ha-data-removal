#!/usr/bin/env python3
"""Import existing tracker.md state into the add-on SQLite DB.

Run LOCALLY against the add-on /data volume (or a copy). Identifiers and
tracker contents never enter the repo; only broker status/dates are imported.
Usage: import_tracker.py <tracker.md> <data_dir>
Markdown table columns expected: Broker | ... | Removal submitted |
Confirmation | Re-check date | Status  (extra columns tolerated)."""
import os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import engine

STATUS_MAP = [("gone|removed|confirmed|deleted|complete", "confirmed_gone"),
              ("waiting|confirm click|captcha|attest|decision", "waiting_on_you"),
              ("blocked|portal", "blocked"), ("refus|denied", "refused"),
              ("acknowledg|pending|processing", "acknowledged"),
              ("sent|submitted|emailed", "sent")]

def map_status(text):
    t = (text or "").lower()
    for pat, s in STATUS_MAP:
        if re.search(pat, t): return s
    return None

def parse_tracker(path):
    rows = []
    for line in open(path, encoding="utf-8"):
        if not line.startswith("|"): continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or cells[0].lower() in ("broker", "---") or set(cells[0]) <= {"-", " "}:
            continue
        rows.append(cells)
    return rows

def main():
    tracker, data_dir = sys.argv[1], sys.argv[2]
    store = engine.Store(data_dir)
    store.seed(engine.load_registry())
    brokers = {r["name"].lower(): r["domain"] for r in
               store.db.execute("SELECT name,domain FROM brokers")}
    brokers.update({r["domain"]: r["domain"] for r in
                    store.db.execute("SELECT domain FROM brokers")})
    imported = skipped = 0
    for cells in parse_tracker(tracker):
        name = re.sub(r"\[|\]|\(.*?\)", "", cells[0]).strip().lower()
        domain = brokers.get(name) or next(
            (d for n, d in brokers.items() if n and (n in name or name in n)), None)
        if not domain:
            skipped += 1; continue
        status = map_status(" ".join(cells)) or "sent"
        sent = next((m.group(0) for c in cells
                     for m in [re.search(r"20\d\d-\d\d-\d\d", c)] if m), None)
        store.db.execute("UPDATE brokers SET status=?, sent_on=COALESCE(?,sent_on) "
                         "WHERE domain=?", (status, sent, domain))
        imported += 1
    store.db.commit()
    store.log(f"tracker import: {imported} imported, {skipped} unmatched")
    print(f"imported={imported} unmatched={skipped}")

if __name__ == "__main__":
    main()
