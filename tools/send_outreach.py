#!/usr/bin/env python3
"""Send APPROVED outreach emails and due follow-ups from clients/<client>/outreach.csv.

DRY RUN by default: prints what it would send. Add --send to really send.

  python3 tools/send_outreach.py <client-domain>            # dry run
  python3 tools/send_outreach.py <client-domain> --send     # send (needs .env)
  python3 tools/send_outreach.py <client-domain> --replies  # only check inbox for replies

Safety rails (cannot be switched off by flags):
- only rows a human set to status APPROVED are sent; follow-ups only for rows already SENT
- never sends to an address in suppression.txt (all clients) or with email check 'invalid'
- one contact per site: a site already emailed for ANY client in the last 90 days is skipped
- daily cap from .env DAILY_CAP (hard max 25), 60-150 s random gap between emails
- before every follow-up the inbox is checked; any reply stops the sequence (status REPLIED)
- max 2 follow-ups, at least FOLLOWUP_DAYS (default 5) apart; plain text; opt-out line added
"""
import csv, email.utils, imaplib, json, os, random, smtplib, sys, time, email
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
FIELDS = ["id", "site", "page_url", "tactic", "client_page", "contact_name", "email", "email_verdict",
          "subject", "body", "followup1", "followup2", "status", "sent_at", "followups_sent",
          "last_sent_at", "message_id", "reply_at", "link_url", "link_status", "notes"]
HARD_CAP = 25
OPT_OUT = "\n\nP.S. If you'd rather not hear from me again, just reply \"no thanks\" and I won't follow up."


def load_env():
    env = {}
    f = HOME / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def read_rows(path):
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [dict({k: "" for k in FIELDS}, **r) for r in csv.DictReader(f)]


def write_rows(path, rows):
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def suppressed():
    s = set()
    for f in (HOME / "clients").glob("*/suppression.txt"):
        s |= {l.strip().lower() for l in f.read_text().splitlines() if l.strip() and not l.startswith("#")}
    return s


def sites_contacted_recently(skip_client):
    """Sites emailed for any OTHER client in the last 90 days."""
    cut = datetime.now() - timedelta(days=90)
    out = {}
    for f in (HOME / "clients").glob("*/outreach.csv"):
        if f.parent.name == skip_client:
            continue
        for r in read_rows(f):
            if r["sent_at"] and datetime.fromisoformat(r["sent_at"]) > cut:
                out[r["site"]] = f.parent.name
    return out


def replied(imap, addr, since):
    if imap is None:
        return False
    day = datetime.fromisoformat(since).strftime("%d-%b-%Y")
    typ, data = imap.search(None, f'(FROM "{addr}" SINCE {day})')
    return typ == "OK" and bool(data and data[0].split())


def log(line):
    d = HOME / "logs"
    d.mkdir(exist_ok=True)
    with open(d / f"send-{datetime.now():%Y-%m-%d}.log", "a") as f:
        f.write(f"{datetime.now():%H:%M:%S} {line}\n")
    print(line)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    client = sys.argv[1]
    really = "--send" in sys.argv
    only_replies = "--replies" in sys.argv
    path = HOME / "clients" / client / "outreach.csv"
    rows = read_rows(path)
    if not rows:
        sys.exit(f"No {path}")
    env = load_env()
    need = ["SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "FROM_NAME"]
    if (really or only_replies) and any(not env.get(k) for k in need):
        sys.exit(f"Missing in .env: {[k for k in need if not env.get(k)]}. Copy .env.example to .env and fill it.")
    cap = min(int(env.get("DAILY_CAP", 10)), HARD_CAP)
    fu_days = int(env.get("FOLLOWUP_DAYS", 5))

    imap = None
    if env.get("IMAP_HOST") and (really or only_replies):
        imap = imaplib.IMAP4_SSL(env["IMAP_HOST"])
        imap.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
        imap.select("INBOX", readonly=True)

    # 1. reply sweep on everything in flight
    for r in rows:
        if r["status"] in ("SENT", "FOLLOWUP1", "FOLLOWUP2") and replied(imap, r["email"], r["sent_at"]):
            r["status"], r["reply_at"] = "REPLIED", datetime.now().isoformat(timespec="seconds")
            log(f"REPLY  {r['id']} {r['email']} -> status REPLIED (read it and answer by hand)")
    if only_replies:
        write_rows(path, rows)
        return

    supp, other = suppressed(), sites_contacted_recently(client)
    today_sent = sum(1 for r in rows if r["last_sent_at"].startswith(datetime.now().strftime("%Y-%m-%d")))
    queue = []
    for r in rows:
        e = r["email"].strip().lower()
        if r["status"] == "APPROVED":
            if e in supp:
                r["status"], r["notes"] = "SKIP", (r["notes"] + " suppressed").strip(); continue
            if r["email_verdict"] == "invalid" or not e:
                r["status"], r["notes"] = "SKIP", (r["notes"] + " no valid email").strip(); continue
            if r["site"] in other:
                r["status"], r["notes"] = "SKIP", (r["notes"] + f" site emailed for {other[r['site']]} <90d").strip(); continue
            if not r["subject"] or not r["body"]:
                r["notes"] = (r["notes"] + " missing subject/body").strip(); continue
            queue.append((r, 0))
        elif r["status"] in ("SENT", "FOLLOWUP1") and e not in supp:
            n = int(r["followups_sent"] or 0)
            body = r["followup1"] if n == 0 else r["followup2"]
            if body and datetime.now() - datetime.fromisoformat(r["last_sent_at"]) >= timedelta(days=fu_days):
                if imap is None and really:
                    r["notes"] = (r["notes"] + " follow-up held: set IMAP_HOST so replies can be checked").strip()
                    continue
                queue.append((r, n + 1))

    room = max(cap - today_sent, 0)
    print(f"{'SENDING' if really else 'DRY RUN'}: {len(queue)} due, {today_sent} sent today, cap {cap}, sending {min(room, len(queue))}")
    smtp = None
    if really and queue and room:
        smtp = smtplib.SMTP(env["SMTP_HOST"], int(env.get("SMTP_PORT", 587)), timeout=30)
        smtp.starttls()
        smtp.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
    for i, (r, step) in enumerate(queue[:room]):
        msg = EmailMessage()
        msg["From"] = email.utils.formataddr((env.get("FROM_NAME", ""), env.get("SMTP_USER", "")))
        msg["To"] = email.utils.formataddr((r["contact_name"], r["email"]))
        msg["Subject"] = r["subject"] if step == 0 else "Re: " + r["subject"]
        mid = email.utils.make_msgid(domain=(env.get("SMTP_USER", "x@local").split("@")[1]))
        msg["Message-ID"] = mid
        if step and r["message_id"]:
            msg["In-Reply-To"] = msg["References"] = r["message_id"]
        text = r["body"] if step == 0 else (r["followup1"] if step == 1 else r["followup2"])
        sig = env.get("SIGNATURE", "").replace("\\n", "\n")
        msg.set_content(text.strip() + ("\n\n" + sig if sig else "") + (OPT_OUT if step == 0 else ""))
        label = "FIRST " if step == 0 else f"FUP{step}  "
        if not really:
            print(f"would send {label}{r['id']} -> {r['email']} | {msg['Subject']}")
            continue
        try:
            smtp.send_message(msg)
        except Exception as ex:
            log(f"FAIL   {r['id']} {r['email']} {type(ex).__name__}: {ex}")
            r["notes"] = (r["notes"] + f" send failed {datetime.now():%m-%d}").strip()
            continue
        now = datetime.now().isoformat(timespec="seconds")
        if step == 0:
            r["sent_at"], r["message_id"], r["status"] = now, mid, "SENT"
        else:
            r["followups_sent"], r["status"] = str(step), f"FOLLOWUP{step}"
        r["last_sent_at"] = now
        write_rows(path, rows)
        log(f"SENT   {label}{r['id']} {r['email']} | {msg['Subject']}")
        if i < min(room, len(queue)) - 1:
            time.sleep(random.randint(60, 150))
    if smtp:
        smtp.quit()
    write_rows(path, rows)


if __name__ == "__main__":
    main()
