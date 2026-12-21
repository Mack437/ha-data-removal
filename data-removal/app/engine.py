"""Core engine: registry, SQLite state, MN-first legal letters, deadline
clocks, reply classifier, WAITING-ON-YOU queue, paced sender, IMAP poller.

Clean-room implementation inspired by f-ck_data_brokers (MIT),
remove-your-data (Apache-2.0) and auto-identity-remove (MIT).
No SSN anywhere. Date of birth is optional, local-only, and only included
when a broker requires it (requires_dob flag on the request)."""
import json, os, re, smtplib, sqlite3, ssl, imaplib, email
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
STATUSES = ["queued", "sent", "acknowledged", "confirmed_gone",
            "waiting_on_you", "blocked", "refused", "chased"]
MN_DEADLINE_DAYS = 45          # Minn. Stat. 325M.14 response window
RECHECK_DAYS = 90              # re-list watch

LAWS = {
    "MN": ("Minnesota Consumer Data Privacy Act, Minn. Stat. sections "
           "325M.10-325M.21 (right to delete, section 325M.14)", 45),
    "CA": ("California Consumer Privacy Act, Cal. Civ. Code section 1798.105", 45),
    "CO": ("Colorado Privacy Act, Colo. Rev. Stat. section 6-1-1306", 45),
    "VA": ("Virginia Consumer Data Protection Act, Va. Code section 59.1-577", 45),
    "GENERIC": ("applicable state consumer data privacy law", 45),
}

def load_registry(path=None):
    with open(path or os.path.join(HERE, "brokers.json")) as f:
        return json.load(f)

def dedupe(brokers):
    seen = {}
    for b in brokers:
        d = b["domain"].lower().strip()
        if d in seen:
            seen[d]["emails"] = sorted(set(seen[d]["emails"]) | set(b.get("emails", [])))
            if b.get("opt_out_url"):
                seen[d]["opt_out_url"] = b["opt_out_url"]; seen[d]["method"] = "form"
        else:
            seen[d] = dict(b, domain=d)
    return sorted(seen.values(), key=lambda x: x["domain"])

def deadline(sent_on, state="MN"):
    days = LAWS.get(state, LAWS["GENERIC"])[1]
    return sent_on + timedelta(days=days)

def clock_state(sent_on, today=None, state="MN"):
    today = today or date.today()
    dl = deadline(sent_on, state)
    if today > dl: return "overdue"
    if (dl - today).days <= 7: return "due_soon"
    return "within_window"

def build_letter(identity, broker, requires_dob=False):
    state = (identity.get("state") or "MN").upper()
    law, days = LAWS.get(state, LAWS["GENERIC"])
    name = identity["full_name"]
    lines = [
        f"To: {broker['name']} privacy team",
        f"Subject: Request to delete my personal data and opt out of sale/sharing - {name}",
        "",
        "Hello,",
        "",
        f"I am exercising my rights under the {law}. Please:",
        "1. Delete all personal data you hold about me;",
        "2. Opt me out of the sale and sharing of my personal data and of "
        "targeted advertising;",
        "3. Direct your processors and downstream recipients to do the same;",
        "4. Confirm completion in writing.",
        "",
        "Information to locate my records:",
        f"- Name: {name}",
    ]
    if identity.get("aliases"):
        lines.append(f"- Also known as: {', '.join(identity['aliases'])}")
    if identity.get("email"):
        lines.append(f"- Email: {identity['email']}")
    loc = ", ".join(x for x in [identity.get("city"), state, identity.get("zip")] if x)
    if loc: lines.append(f"- Location: {loc}")
    if identity.get("address"):
        lines.append(f"- Address: {identity['address']}")
    if identity.get("phone"):
        lines.append(f"- Phone: {identity['phone']}")
    # DOB: optional, local-only, only when this broker requires it.
    if requires_dob and identity.get("date_of_birth"):
        lines.append(f"- Date of birth (provided only because you require it "
                     f"to process this request): {identity['date_of_birth']}")
    lines += [
        "",
        f"Please respond within {days} days as required by law. If you deny "
        "this request in whole or part, state the specific exemption relied on.",
        "",
        "Thank you,",
        name,
    ]
    return "\n".join(lines)

# ---- reply classifier (10 classes) ----
CLASSES = [
    ("confirmed_gone", r"(deleted|removed|erased|purged).{0,40}(your|the) (data|information|record)|opt.?out (is )?complete|successfully (deleted|removed|opted)"),
    ("confirm_click", r"(click|tap).{0,60}(confirm|verify|complete)|confirm your (request|email|identity).{0,40}link"),
    ("captcha", r"captcha|are you a robot|verify you are human"),
    ("needs_id", r"(government|photo) id|identity document|upload.{0,30}(id|license|passport)|face (photo|scan)|selfie"),
    ("needs_dob", r"date of birth|birth ?(date|year)|your dob"),
    ("attestation", r"penalty of perjury|attest|swear|certify under"),
    ("refused", r"(cannot|can not|unable to|will not|won't) (delete|remove|process)|exempt|not subject to|no record|not found in our"),
    ("acknowledged", r"received your request|we (have )?received|case (number|#)|ticket|reference number|processing your request"),
    ("portal_only", r"(use|visit|submit).{0,40}(portal|privacy (center|portal)|web ?form|online form)|only.{0,30}through our"),
    ("bounce", r"undeliverable|delivery (has )?failed|mailbox (full|not found)|address rejected"),
]
def classify_reply(text):
    t = (text or "").lower()
    for cls, pat in CLASSES:
        if re.search(pat, t): return cls
    return "other"

SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "rb.gy", "cutt.ly"}
def verify_confirm_link(url, broker_domain):
    """Domain-verified confirm links only; never auto-clicked."""
    try: host = (urlparse(url).hostname or "").lower()
    except Exception: return False
    if not host or host in SHORTENERS: return False
    bd = broker_domain.lower()
    return host == bd or host.endswith("." + bd)

class Store:
    def __init__(self, data_dir):
        os.makedirs(data_dir, exist_ok=True)
        self.db = sqlite3.connect(os.path.join(data_dir, "state.db"),
                                  check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS brokers(domain TEXT PRIMARY KEY, name TEXT,
          emails TEXT, method TEXT, opt_out_url TEXT, status TEXT DEFAULT 'queued',
          sent_on TEXT, deadline TEXT, case_ref TEXT, notes TEXT);
        CREATE TABLE IF NOT EXISTS queue(id INTEGER PRIMARY KEY, domain TEXT,
          kind TEXT, detail TEXT, url TEXT, created TEXT, done INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY, ts TEXT, msg TEXT);
        """)
        self.db.commit()
    def seed(self, brokers):
        for b in brokers:
            self.db.execute("INSERT OR IGNORE INTO brokers VALUES (?,?,?,?,?,'queued',NULL,NULL,NULL,NULL)",
                            (b["domain"], b["name"], json.dumps(b.get("emails", [])),
                             b.get("method", "manual"), b.get("opt_out_url")))
        self.db.commit()
    def log(self, msg):
        self.db.execute("INSERT INTO activity(ts,msg) VALUES (?,?)",
                        (datetime.now(timezone.utc).isoformat(), msg)); self.db.commit()
    def counts(self):
        return {r["status"]: r["n"] for r in self.db.execute(
            "SELECT status, COUNT(*) n FROM brokers GROUP BY status")}
    def next_batch(self, limit):
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM brokers WHERE status='queued' AND method='email' "
            "ORDER BY domain LIMIT ?", (limit,))]
    def waiting(self):
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM queue WHERE done=0 ORDER BY id")]
    def add_waiting(self, domain, kind, detail, url=None):
        self.db.execute("INSERT INTO queue(domain,kind,detail,url,created) VALUES (?,?,?,?,?)",
                        (domain, kind, detail, url, datetime.now(timezone.utc).isoformat()))
        self.db.execute("UPDATE brokers SET status='waiting_on_you' WHERE domain=?", (domain,))
        self.db.commit()
    def mark_sent(self, domain, state="MN", today=None):
        today = today or date.today()
        self.db.execute("UPDATE brokers SET status='sent', sent_on=?, deadline=? WHERE domain=?",
                        (today.isoformat(), deadline(today, state).isoformat(), domain))
        self.db.commit()
    def overdue(self, today=None):
        today = (today or date.today()).isoformat()
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM brokers WHERE status IN ('sent','chased') AND deadline < ?", (today,))]

def send_letter(opts, identity, broker, requires_dob=False):
    """Returns 'dry-run' or 'sent'. Caller enforces pacing."""
    body = build_letter(identity, broker, requires_dob)
    if opts.get("dry_run", True):
        return "dry-run", body
    to = json.loads(broker["emails"])[0]
    msg = EmailMessage()
    msg["From"] = opts["smtp_from"]; msg["To"] = to
    msg["Subject"] = body.splitlines()[1].removeprefix("Subject: ")
    msg.set_content("\n".join(body.splitlines()[3:]))
    ctx = ssl.create_default_context()
    with smtplib.SMTP(opts["smtp_host"], int(opts.get("smtp_port", 587)), timeout=30) as s:
        s.starttls(context=ctx)
        s.login(opts["smtp_user"], opts["smtp_password"])
        s.send_message(msg)
    return "sent", body

def poll_replies(opts, store):
    """IMAP read-only poll; classify; queue human actions. Returns count."""
    if not opts.get("imap_host"): return 0
    n = 0
    with imaplib.IMAP4_SSL(opts["imap_host"]) as m:
        m.login(opts["imap_user"], opts["imap_password"])
        m.select("INBOX", readonly=True)
        _, ids = m.search(None, "UNSEEN")
        for i in (ids[0].split() if ids and ids[0] else [])[:50]:
            _, data = m.fetch(i, "(RFC822)")
            msg = email.message_from_bytes(data[0][1])
            body = ""
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    body += part.get_payload(decode=True).decode("utf-8", "ignore")
            cls = classify_reply(body)
            sender = (msg.get("From") or "").lower()
            dom = next((r["domain"] for r in store.db.execute("SELECT domain FROM brokers")
                        if r["domain"] in sender), None)
            if not dom: continue
            n += 1
            if cls == "confirmed_gone":
                store.db.execute("UPDATE brokers SET status='confirmed_gone' WHERE domain=?", (dom,))
            elif cls == "acknowledged":
                store.db.execute("UPDATE brokers SET status='acknowledged' WHERE domain=?", (dom,))
            elif cls in ("confirm_click", "captcha", "needs_id", "needs_dob",
                         "attestation", "portal_only"):
                links = re.findall(r"https?://[^\s\"'<>]+", body)
                ok = next((u for u in links if verify_confirm_link(u, dom)), None)
                store.add_waiting(dom, cls, f"Reply classified {cls}; human action required", ok)
            elif cls == "refused":
                store.db.execute("UPDATE brokers SET status='refused' WHERE domain=?", (dom,))
            store.log(f"reply {dom}: {cls}")
            store.db.commit()
    return n
