#!/usr/bin/env python3
"""Check whether emails exist, without sending anything (Reacher CLI, port 25).

Usage: python3 tools/verify_emails.py <client-domain> email1 [email2 ...]
       python3 tools/verify_emails.py <client-domain> --contacts   (checks every 'best' in contacts.json)
Verdicts: safe = send; risky = catch-all/role/unclear, send only if no better address;
          invalid = never send; unknown = server refused to answer, treat as risky.
Results are cached in clients/<client>/email-checks.json for 60 days.
"""
import json, os, subprocess, sys, time
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
# Reacher CLI (https://github.com/reacherhq/check-if-email-exists/releases). Put it in tools/bin/
# or point REACHER_BIN at it.
BIN = Path(os.environ.get("REACHER_BIN", HOME / "tools" / "bin" / "check_if_email_exists"))
MAX_AGE = 60 * 86400


def check(email):
    try:
        out = subprocess.run([str(BIN), "--hello-name", "localhost", email],
                             capture_output=True, text=True, timeout=60).stdout
        d = json.loads(out)
    except Exception as e:
        return {"verdict": "unknown", "why": f"check failed: {type(e).__name__}"}
    s, m = d.get("smtp", {}), d.get("misc", {})
    why = []
    if s.get("is_catch_all"): why.append("catch-all domain")
    if m.get("is_role_account"): why.append("role address")
    if m.get("is_disposable"): why.append("disposable")
    if s.get("has_full_inbox"): why.append("inbox full")
    if s.get("is_disabled"): why.append("disabled")
    if not d.get("mx", {}).get("accepts_mail"): why.append("no MX")
    return {"verdict": d.get("is_reachable", "unknown"), "why": ", ".join(why), "checked": time.time()}


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    client = sys.argv[1]
    cdir = HOME / "clients" / client
    cache_f = cdir / "email-checks.json"
    cache = json.loads(cache_f.read_text()) if cache_f.exists() else {}
    if sys.argv[2] == "--contacts":
        contacts = json.loads((cdir / "contacts.json").read_text())
        emails = [c["best"] for c in contacts.values() if c.get("best")]
    else:
        emails = sys.argv[2:]
    for e in emails:
        e = e.strip().lower()
        hit = cache.get(e)
        if not hit or time.time() - hit.get("checked", 0) > MAX_AGE:
            hit = cache[e] = check(e)
            cache_f.write_text(json.dumps(cache, indent=1))
        print(f"{hit['verdict']:8} {e:45} {hit.get('why','')}")


if __name__ == "__main__":
    main()
